"""HTTP-level tests: receipt receiving, order edits, exception lifecycle (the assignment's required API tests),
plus auth, idempotency keys, dry-run, error envelopes, search and filters."""
from __future__ import annotations

from sqlalchemy import func, select

from app.db.models import AuditLog, Order, Receipt

from .conftest import NJ, SKU_A, SKU_B, SKU_LT, TX, at, day

API = "/api/v1"


def _iso(n: int) -> str:
    return at(n).isoformat()


def _receipt(client, number="R-1", sku=SKU_A, loc=NJ, qty=10, arrives=4, **headers):
    return client.post(f"{API}/receipts", json={
        "receipt_number": number, "sku_id": sku, "location_id": loc, "quantity": qty,
        "expected_arrival_time": _iso(arrives), "status": "IN_TRANSIT"}, headers=headers)


def _order(client, number="SO-1", lines=((SKU_A, 5),), confirm=True, **extra):
    body = {"order_number": number, "customer_name": "Acme Corp", "confirm": confirm,
            "lines": [{"sku_id": s, "qty": q} for s, q in lines], **extra}
    r = client.post(f"{API}/orders", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _error(r) -> str:
    return r.json()["error"]["code"]


# --------------------------------------------------------------------------- auth & errors


def test_auth_required(client):
    assert client.get(f"{API}/health", headers={"Authorization": ""}).status_code == 200
    r = client.get(f"{API}/orders", headers={"Authorization": ""})
    assert (r.status_code, _error(r)) == (401, "unauthorized")
    r = client.get(f"{API}/orders", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401


def test_validation_errors_use_the_envelope(client):
    naive = {"receipt_number": "R-1", "sku_id": SKU_A, "location_id": NJ, "quantity": 5,
             "expected_arrival_time": "2026-12-14T12:00:00"}
    r = client.post(f"{API}/receipts", json=naive)
    assert (r.status_code, _error(r)) == (422, "validation_failed")
    r = client.post(f"{API}/receipts", json={**naive, "expected_arrival_time": _iso(4), "surprise": 1})
    assert r.status_code == 422
    r = client.get(f"{API}/orders/999")
    assert (r.status_code, _error(r)) == (404, "not_found")


# --------------------------------------------------------------------------- receipt receiving


def test_receipt_receiving_flow(client, world):
    rec = _receipt(client).json()
    order = _order(client, lines=[(SKU_A, 5)])
    line = order["lines"][0]
    assert (line["pegged_qty"], line["promise_basis"], line["promised_date"]) == (5, "INBOUND", day(4).isoformat())
    assert line["pegs"][0]["receipt_number"] == "R-1"
    assert order["exception_types"] == ["BACKORDERED"]
    assert client.get(f"{API}/receipts/{rec['id']}").json()["dependent_lines"] == 1

    first = client.post(f"{API}/receipts/{rec['id']}/receive")
    second = client.post(f"{API}/receipts/{rec['id']}/receive")
    assert (first.status_code, first.json()["already_received"]) == (200, False)
    assert (second.status_code, second.json()["already_received"]) == (200, True)

    bal = client.get(f"{API}/inventory", params={"sku_id": SKU_A, "location_id": NJ}).json()
    assert bal[0]["on_hand"] == 10
    detail = client.get(f"{API}/orders/{order['id']}").json()
    assert (detail["lines"][0]["allocated_qty"], detail["promised_date"]) == (5, at(0).date().isoformat())
    assert detail["exception_types"] == []

    r = client.post(f"{API}/receipts/{rec['id']}/cancel", json={"reason": "too late"})
    assert (r.status_code, _error(r)) == (409, "invalid_state")
    hist = client.get(f"{API}/receipts/{rec['id']}").json()["history"]
    assert [h["change_type"] for h in hist] == ["CREATED", "STATUS_CHANGED"]
    world.assert_consistent()


def test_idempotency_key_replays_and_rejects_reuse(client, world):
    first = _receipt(client, **{"Idempotency-Key": "abc-1"})
    replay = _receipt(client, **{"Idempotency-Key": "abc-1"})
    assert first.status_code == replay.status_code == 201
    assert replay.headers.get("Idempotent-Replayed") == "true"
    assert replay.json() == first.json()
    assert world.count(Receipt) == 1

    reused = _receipt(client, number="R-2", **{"Idempotency-Key": "abc-1"})
    assert (reused.status_code, _error(reused)) == (422, "idempotency_key_reused")

    # A 4xx result is stored too: the retry gets the same answer, not a second attempt.
    dup1 = _receipt(client, **{"Idempotency-Key": "abc-2"})
    dup2 = _receipt(client, **{"Idempotency-Key": "abc-2"})
    assert dup1.status_code == dup2.status_code == 409
    assert dup2.headers.get("Idempotent-Replayed") == "true"


# --------------------------------------------------------------------------- order edits


def test_order_edits(client, world):
    world.set_on_hand(SKU_A, NJ, 10)
    world.set_on_hand(SKU_B, NJ, 10)
    o = _order(client, lines=[(SKU_A, 4)])
    oid, v, line_id = o["id"], o["version"], o["lines"][0]["id"]

    r = client.patch(f"{API}/orders/{oid}/lines/{line_id}", json={"expected_version": v, "qty": 7})
    assert r.status_code == 200 and r.json()["lines"][0]["allocated_qty"] == 7
    stale = client.patch(f"{API}/orders/{oid}/lines/{line_id}", json={"expected_version": v, "qty": 2})
    assert (stale.status_code, _error(stale)) == (409, "stale_version")
    assert stale.json()["error"]["details"]["current_version"] == v + 1

    r = client.post(f"{API}/orders/{oid}/lines", json={"expected_version": v + 1, "sku_id": SKU_B, "qty": 3})
    assert r.status_code == 201 and len(r.json()["lines"]) == 2
    v = r.json()["version"]
    dup = client.post(f"{API}/orders/{oid}/lines", json={"expected_version": v, "sku_id": SKU_B, "qty": 1})
    assert dup.status_code == 422

    b_id = r.json()["lines"][1]["id"]
    r = client.delete(f"{API}/orders/{oid}/lines/{b_id}", params={"expected_version": v})
    assert r.status_code == 200 and r.json()["lines"][1]["deleted"] is True
    v = r.json()["version"]

    r = client.patch(f"{API}/orders/{oid}", json={"expected_version": v, "priority": None})
    assert r.status_code == 422  # priority can't be null
    r = client.patch(f"{API}/orders/{oid}", json={"expected_version": v, "requested_ship_date": None,
                                                    "priority": "HIGH"})
    assert r.status_code == 200 and r.json()["priority"] == "HIGH"

    draft = _order(client, number="SO-DRAFT", confirm=False)
    assert client.delete(f"{API}/orders/{draft['id']}", params={"expected_version": 1}).status_code == 204
    assert client.delete(f"{API}/orders/{oid}", params={"expected_version": r.json()["version"]}).status_code == 409
    world.assert_consistent()


def test_split_shipment_and_ship(client, world):
    world.set_on_hand(SKU_A, NJ, 3)
    _receipt(client, qty=10, arrives=5)
    o = _order(client, lines=[(SKU_A, 8)])
    line_id = o["lines"][0]["id"]
    too_many = client.post(f"{API}/orders/{o['id']}/lines/{line_id}/release", json={"qty": 4})
    assert (too_many.status_code, too_many.json()["error"]["details"]) == (422, {"allocated_qty": 3})
    sh = client.post(f"{API}/orders/{o['id']}/lines/{line_id}/release",
                     json={"qty": 3, "reason": "customer wants partial now"})
    assert sh.status_code == 201
    shipped = client.post(f"{API}/shipments/{sh.json()['id']}/ship").json()
    again = client.post(f"{API}/shipments/{sh.json()['id']}/ship").json()
    assert (shipped["status"], shipped["already_shipped"], again["already_shipped"]) == ("SHIPPED", False, True)
    detail = client.get(f"{API}/orders/{o['id']}").json()
    assert detail["status"] == "FULFILLING"
    assert (detail["lines"][0]["shipped_qty"], detail["lines"][0]["pegged_qty"]) == (3, 5)
    world.assert_consistent()


# --------------------------------------------------------------------------- exception lifecycle


def test_exception_lifecycle(client, world):
    world.set_on_hand(SKU_LT, NJ, 0)
    o = _order(client, lines=[(SKU_LT, 2)], requested_ship_date=day(3).isoformat())
    queue = client.get(f"{API}/exceptions", params={"order_id": o["id"]}).json()
    assert {e["type"] for e in queue["items"]} == {"BACKORDERED", "LATE_VS_REQUESTED"}
    late = next(e for e in queue["items"] if e["type"] == "LATE_VS_REQUESTED")
    assert late["details"]["days_late"] == 11 and late["order_number"] == "SO-1"

    ack = client.post(f"{API}/exceptions/{late['id']}/acknowledge", json={"note": "called customer"})
    assert (ack.status_code, ack.json()["status"]) == (200, "ACKNOWLEDGED")
    r = client.post(f"{API}/exceptions/{late['id']}/resolve")
    assert (r.status_code, _error(r)) == (422, "auto_resolving_exception")

    # The customer agrees to a later date, so the condition clears and the exception resolves itself.
    r = client.patch(f"{API}/orders/{o['id']}", json={"expected_version": o["version"],
                                                       "requested_ship_date": day(20).isoformat()})
    assert "LATE_VS_REQUESTED" not in r.json()["exception_types"]
    resolved = client.get(f"{API}/exceptions", params={"order_id": o["id"], "status": "RESOLVED"}).json()["items"]
    assert [(e["type"], e["resolution"], e["resolved_by"]) for e in resolved] == [
        ("LATE_VS_REQUESTED", "CONDITION_CLEARED", "SYSTEM")]

    # Event exception: a supply slip, resolved by hand.
    world.set_on_hand(SKU_A, NJ, 0)
    rec = _receipt(client, arrives=2).json()
    o2 = _order(client, number="SO-2", lines=[(SKU_A, 4)])
    client.patch(f"{API}/receipts/{rec['id']}", json={"expected_version": rec["version"],
                                                      "expected_arrival_time": _iso(8), "reason": "vendor slip"})
    slip = client.get(f"{API}/exceptions", params={"order_id": o2["id"], "type": "PROMISE_SLIPPED"}).json()["items"]
    assert slip[0]["details"] == {"previous_promise": day(2).isoformat(), "new_promise": day(8).isoformat(),
                                  "baseline": day(2).isoformat()}
    done = client.post(f"{API}/exceptions/{slip[0]['id']}/resolve", json={"note": "customer informed"}).json()
    assert (done["status"], done["resolution"], done["resolved_by"]) == ("RESOLVED", "MANUAL", "USER")
    actions = {a["action"] for a in client.get(f"{API}/audit", params={"order_id": o2["id"]}).json()["items"]}
    assert {"EXCEPTION_OPENED", "EXCEPTION_RESOLVED", "PLAN_CHANGED", "ORDER_CONFIRMED"} <= actions


# --------------------------------------------------------------------------- planner actions


def test_dry_run_previews_without_persisting(client, world):
    rec = _receipt(client, arrives=3).json()
    o = _order(client, lines=[(SKU_A, 5)])
    audit_before = world.count(AuditLog)
    r = client.patch(f"{API}/receipts/{rec['id']}", params={"dry_run": "true"},
                     json={"expected_version": rec["version"], "expected_arrival_time": _iso(9)})
    body = r.json()
    assert body["dry_run"] is True and body["result"]["expected_arrival_time"].startswith(day(9).isoformat())
    (change,) = body["plan_changes"]
    assert change["order_number"] == "SO-1"
    assert (change["before"]["promised_date"], change["after"]["promised_date"]) == (day(3).isoformat(),
                                                                                      day(9).isoformat())
    assert client.get(f"{API}/receipts/{rec['id']}").json()["version"] == rec["version"]
    assert client.get(f"{API}/orders/{o['id']}").json()["lines"][0]["promised_date"] == day(3).isoformat()
    assert world.count(AuditLog) == audit_before


def test_reassign_and_override(client, world):
    world.set_on_hand(SKU_A, TX, 10)
    o = _order(client, lines=[(SKU_A, 4)], preferred_location_id=NJ)
    line = o["lines"][0]
    exc = next(e for e in o["exceptions"] if e["type"] == "BACKORDERED")
    assert exc["details"]["alternatives"] == [{"location_id": TX, "code": "TX-01", "atp_today": 10}]

    r = client.post(f"{API}/orders/{o['id']}/lines/{line['id']}/reassign",
                    json={"location_id": TX, "reason": "NJ is out", "expected_version": o["version"]})
    assert r.status_code == 200
    assert (r.json()["line"]["planned_location_id"], r.json()["new_promised_date"]) == (TX, at(0).date().isoformat())
    v = client.get(f"{API}/orders/{o['id']}").json()["version"]

    back = client.post(f"{API}/orders/{o['id']}/lines/{line['id']}/reassign",
                       json={"location_id": NJ, "reason": "try NJ", "expected_version": v})
    assert (back.status_code, _error(back)) == (422, "reassign_later")
    assert client.get(f"{API}/orders/{o['id']}").json()["lines"][0]["planned_location_id"] == TX  # rolled back

    r = client.put(f"{API}/orders/{o['id']}/lines/{line['id']}/override",
                   json={"override_date": day(-1).isoformat(), "reason": "promised by sales", "expected_version": v})
    assert "OVERRIDE_UNSUPPORTED" in r.json()["exception_types"]
    assert r.json()["lines"][0]["effective_promised_date"] == day(-1).isoformat()
    r = client.delete(f"{API}/orders/{o['id']}/lines/{line['id']}/override",
                      params={"expected_version": r.json()["version"]})
    assert "OVERRIDE_UNSUPPORTED" not in r.json()["exception_types"]


# --------------------------------------------------------------------------- search, filters, bulk, views


def test_search_filter_sort(client, world):
    world.set_on_hand(SKU_A, NJ, 6)
    _order(client, number="A-100", lines=[(SKU_A, 3)], priority="LOW")
    _order(client, number="A-101", lines=[(SKU_A, 3)], priority="MED")
    _order(client, number="B-200", lines=[(SKU_A, 5)], priority="HIGH")
    _order(client, number="B-201", lines=[(SKU_B, 1)], confirm=False, customer_name="Zed Ltd")

    def numbers(**params):
        return [o["order_number"] for o in client.get(f"{API}/orders", params=params).json()["items"]]

    assert numbers(q="A-10", sort="order_number") == ["A-100", "A-101"]
    assert numbers(q="Zed") == ["B-201"]
    assert numbers(status="DRAFT") == ["B-201"]
    assert set(numbers(status=["CONFIRMED"], priority=["LOW", "MED"])) == {"A-100", "A-101"}
    # 6 on hand: HIGH takes 5, MED gets 1 of 3, LOW gets none. Both are short and unpromisable.
    assert set(numbers(exception_type="UNPROMISABLE")) == {"A-100", "A-101"}
    assert numbers(sort="-risk")[:2] == ["A-101", "A-100"]  # same severity; MED outweighs LOW
    # Planned location: the confirmed orders plan at NJ (the only stock); the draft has no plan yet.
    assert numbers(location_id=NJ, sort="order_number") == ["A-100", "A-101", "B-200"]
    assert numbers(location_id=TX) == []
    page = client.get(f"{API}/orders", params={"limit": 2, "offset": 2, "sort": "order_number"}).json()
    assert (page["total"], [o["order_number"] for o in page["items"]]) == (4, ["B-200", "B-201"])


def test_bulk_orders_all_or_nothing(client, world):
    good = {"order_number": "SO-1", "customer_name": "Acme", "lines": [{"sku_id": SKU_A, "qty": 1}], "confirm": True}
    bad = {"order_number": "SO-2", "customer_name": "Acme", "lines": [{"sku_id": 999, "qty": 1}]}
    r = client.post(f"{API}/orders/bulk", json={"orders": [good, bad]})
    assert r.status_code == 422 and list(r.json()["error"]["details"]["rows"]) == ["1"]
    assert world.read(lambda s: s.scalar(select(func.count()).select_from(Order))) == 0
    ok = client.post(f"{API}/orders/bulk", json={"orders": [good, {**good, "order_number": "SO-3"}]})
    assert ok.status_code == 201 and [o["status"] for o in ok.json()] == ["CONFIRMED", "CONFIRMED"]


def test_timeline_and_atp(client, world):
    world.set_on_hand(SKU_A, NJ, 2)
    rec = _receipt(client, qty=10, arrives=4).json()
    o = _order(client, lines=[(SKU_A, 5)])
    _order(client, number="SO-2", lines=[(SKU_A, 3)])
    client.patch(f"{API}/receipts/{rec['id']}", json={"expected_version": 1, "expected_arrival_time": _iso(6),
                                                      "reason": "vendor slip"})
    (section,) = client.get(f"{API}/orders/{o['id']}/timeline").json()
    kinds = [e["kind"] for e in section["events"]]
    assert {"ON_HAND", "RECEIPT", "DEMAND", "HISTORY", "LEDGER"} <= set(kinds)
    mine = [e for e in section["events"] if e["kind"] == "DEMAND" and e["this_order"]]
    assert sum(e["qty"] for e in mine) == 5
    receipt_event = next(e for e in section["events"] if e["kind"] == "RECEIPT")
    assert "originally" in receipt_event["detail"]

    atp = client.get(f"{API}/skus/{SKU_A}/atp").json()["locations"][str(NJ)]
    assert atp[-1]["atp"] == 12 - 8
