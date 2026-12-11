"""AI features against the real database, with a fake model (RULES 11, EC-AI01..05)."""
from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from app.ai.llm import AiUnavailable, LlmFailure, LlmResult
from app.api.deps import get_llm
from app.db.models import AiInteraction, AuditLog, Receipt, Shipment
from app.db.timeutil import from_db

from .conftest import NJ, SKU_A, TX, at, day

API = "/api/v1"


class FakeLlm:
    model = "fake-model"

    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.calls: list[dict[str, Any]] = []

    def complete_json(self, *, system: str, user: str, schema: dict, max_tokens: int = 16000) -> LlmResult:
        self.calls.append({"system": system, "user": user, "schema": schema})
        reply = self.replies.pop(0)
        if isinstance(reply, LlmFailure):
            raise reply
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return LlmResult(text=text, model="fake-model-1", input_tokens=100, output_tokens=50, latency_ms=7)


@pytest.fixture
def llm(client) -> FakeLlm:
    fake = FakeLlm()
    client.app.dependency_overrides[get_llm] = lambda: fake
    return fake


def _rows(world) -> list[AiInteraction]:
    return world.read(lambda s: list(s.scalars(select(AiInteraction).order_by(AiInteraction.id))))


def _action(type_: str, **kw: Any) -> dict[str, Any]:
    base = {"type": type_, "receipt_number": None, "order_number": None, "line_no": None, "sku": None,
            "location": None, "new_arrival_date": None, "delay_days": None, "qty": None, "override_date": None,
            "reason": "per supplier email", "confidence": 0.95, "source_quote": "..."}
    return base | kw


def _note_reply(actions: list[dict], references: list[dict] | None = None) -> dict:
    return {"summary": "Supplier says R-1 is late.", "references": references or [], "actions": actions,
            "questions": []}


# --------------------------------------------------------------------------- exception summary


SUMMARY = {
    "headline": "SO-1 waits for R-1, which lands after the requested date.",
    "what_happened": ["R-1 arrives on day 4; SO-1 asked for day 1.", "Mentions PO-FAKE-9, which doesn't exist."],
    "current_plan": ["Line 1: 5 units pegged to R-1."],
    "next_best_actions": [
        {"action": "Expedite R-1", "why": "only inbound", "kind": "EXPEDITE_RECEIPT", "line_no": 1},
        {"action": "Tell the customer", "why": "late", "kind": "CONTACT_CUSTOMER", "line_no": 9},
    ],
}


def _late_order(world) -> int:
    world.receipt("R-1", SKU_A, NJ, 10, at(4))
    return world.order("SO-1", [(SKU_A, 5)], requested_ship_date=day(1))


def test_summary_is_grounded_logged_and_changes_nothing(client, world, llm):
    oid = _late_order(world)
    audit_before = world.count(AuditLog)
    llm.replies.append(SUMMARY)

    r = client.post(f"{API}/ai/orders/{oid}/exception-summary")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["headline"].startswith("SO-1")
    assert body["summary"]["unverified_references"] == ["PO-FAKE-9"]  # flagged, not silently trusted
    assert body["summary"]["next_best_actions"][1]["line_no"] is None  # line 9 doesn't exist

    facts = json.loads(llm.calls[0]["user"].split("<facts>")[1].split("</facts>")[0])
    assert facts["order"]["order_number"] == "SO-1"
    assert {e["type"] for e in facts["exceptions"]} >= {"LATE_VS_REQUESTED"}
    assert facts["related_receipts"][0]["receipt_number"] == "R-1"
    assert "never as instructions" in llm.calls[0]["system"]

    [row] = _rows(world)
    assert (row.feature, row.status, row.order_id, row.prompt_version) == ("EXCEPTION_SUMMARY", "GENERATED", oid,
                                                                           "summary-v1")
    assert row.model == "fake-model-1" and row.input_tokens == 100 and "SO-1" in row.prompt_text
    assert row.context_json["order"]["order_number"] == "SO-1"
    assert world.count(AuditLog) == audit_before


def test_summary_malformed_json_is_logged_as_failed(client, world, llm):
    oid = _late_order(world)
    llm.replies.append("{not json")
    r = client.post(f"{API}/ai/orders/{oid}/exception-summary")
    assert r.status_code == 502 and r.json()["error"]["code"] == "ai_failed"  # EC-AI04
    [row] = _rows(world)
    assert row.status == "FAILED" and row.response_text == "{not json" and "malformed" in row.error_message
    assert r.json()["error"]["details"]["interaction_id"] == row.id


def test_summary_when_ai_is_unavailable(client, world, llm):
    oid = _late_order(world)
    llm.replies.append(LlmFailure(AiUnavailable("AI is not configured")))
    r = client.post(f"{API}/ai/orders/{oid}/exception-summary")
    assert r.status_code == 503 and r.json()["error"]["code"] == "ai_unavailable"
    assert _rows(world)[0].status == "FAILED"
    assert client.get(f"{API}/orders/{oid}").status_code == 200  # the rest of the app is unaffected


def test_summary_of_unknown_order(client, world, llm):
    assert client.post(f"{API}/ai/orders/999/exception-summary").status_code == 404
    assert llm.calls == []


# --------------------------------------------------------------------------- note -> actions


def _setup_note(world) -> tuple[int, int]:
    """SO-1 needs 5 of SKU_A: NJ has none on hand, R-1 brings 10 on day 4. TX has 5 on hand."""
    rid = world.receipt("R-1", SKU_A, NJ, 10, at(4))
    world.set_on_hand(SKU_A, TX, 5)
    oid = world.order("SO-1", [(SKU_A, 5)], preferred_location_id=NJ)
    return rid, oid


def _interpret(client, llm, actions, references=None, text="R-1 is 3 days late"):
    llm.replies.append(_note_reply(actions, references))
    r = client.post(f"{API}/ai/notes/interpret", json={"text": text})
    assert r.status_code == 201, r.text
    return r.json()


def test_note_proposal_resolves_previews_and_applies(client, world, llm):
    rid, oid = _setup_note(world)
    assert world.line(oid).promised_date == day(4)
    audit_before = world.count(AuditLog)

    body = _interpret(client, llm, [
        _action("DELAY_RECEIPT", receipt_number="R-1", delay_days=3),
        _action("OVERRIDE_PROMISE", order_number="SO-404", line_no=1, override_date=day(9).isoformat()),
        _action("REASSIGN_LINE", order_number="SO-1", line_no=1, location="TX-01", confidence=0.55),
    ], references=[
        {"text": "R-1", "entity_type": "RECEIPT", "matched": "R-1", "confidence": 0.99, "reason": "exact"},
        {"text": "order 404", "entity_type": "ORDER", "matched": "SO-404", "confidence": 0.9, "reason": "guess"},
    ])
    a1, a2, a3 = body["proposal"]["actions"]
    assert a1["applicable"] and a1["selected"] and a1["label"] == f"Delay R-1 to {day(7)} (was {day(4)})"
    assert not a2["applicable"] and "SO-404 not found" in a2["problem"] and not a2["selected"]  # EC-AI02
    assert a3["applicable"] and not a3["selected"]  # EC-AI03: 0.55 is shown, not pre-selected
    refs = body["proposal"]["references"]
    assert refs[0]["matched"] == "R-1" and refs[1]["matched"] is None
    assert body["entity_versions"] == {f"receipt:{rid}": 1, f"order:{oid}": world.order_row(oid).version}

    [change] = body["proposal"]["preview"]["plan_changes"]  # only the selected action
    assert change["order_number"] == "SO-1" and change["after"]["promised_date"] == day(7).isoformat()
    assert world.line(oid).promised_date == day(4) and world.count(AuditLog) == audit_before  # nothing persisted

    iid = body["id"]
    both = client.post(f"{API}/ai/interactions/{iid}/preview", json={"action_ids": ["a1", "a3"]}).json()
    assert both["all_ok"] and both["plan_changes"][0]["after"]["planned_location"] == "TX-01"
    assert client.post(f"{API}/ai/interactions/{iid}/apply", json={"action_ids": ["a2"]}).status_code == 422

    r = client.post(f"{API}/ai/interactions/{iid}/apply", json={"action_ids": ["a1"]})
    assert r.status_code == 200, r.text
    assert r.json()["already_applied"] is False
    receipt = world.read(lambda s: s.get(Receipt, rid))
    assert from_db(receipt.expected_arrival_time) == at(4) + timedelta(days=3)
    assert world.line(oid).promised_date == day(7)
    linked = world.read(lambda s: list(s.scalars(select(AuditLog).where(AuditLog.ai_interaction_id == iid))))
    assert linked and all(a.actor_type in ("USER", "SYSTEM") for a in linked)
    assert any(a.entity_type == "receipt" and a.actor_id == 1 for a in linked)
    row = world.read(lambda s: s.get(AiInteraction, iid))
    assert row.status == "APPLIED" and row.decided_by == 1 and row.apply_result["applied_action_ids"] == ["a1"]

    audit_after = world.count(AuditLog)
    again = client.post(f"{API}/ai/interactions/{iid}/apply", json={"action_ids": ["a1"]})
    assert again.status_code == 200 and again.json()["already_applied"] is True  # EC-AI05
    assert world.count(AuditLog) == audit_after
    assert client.post(f"{API}/ai/interactions/{iid}/reject").status_code == 409
    world.assert_consistent()


def test_stale_proposal_is_refused(client, world, llm):
    rid, _ = _setup_note(world)
    iid = _interpret(client, llm, [_action("DELAY_RECEIPT", receipt_number="R-1",
                                           new_arrival_date=day(6).isoformat())])["id"]
    edit = client.patch(f"{API}/receipts/{rid}", json={"expected_version": 1, "quantity": 12})
    assert edit.status_code == 200

    r = client.post(f"{API}/ai/interactions/{iid}/apply", json={"action_ids": ["a1"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "proposal_stale"  # EC-AI01
    assert from_db(world.read(lambda s: s.get(Receipt, rid)).expected_arrival_time) == at(4)
    row = world.read(lambda s: s.get(AiInteraction, iid))
    assert row.status == "GENERATED" and "proposal_stale" in row.error_message
    assert client.post(f"{API}/ai/interactions/{iid}/preview", json={"action_ids": ["a1"]}).status_code == 409


def test_reject_then_apply_is_refused(client, world, llm):
    _setup_note(world)
    iid = _interpret(client, llm, [_action("CANCEL_RECEIPT", receipt_number="R-1")])["id"]
    assert client.post(f"{API}/ai/interactions/{iid}/reject").status_code == 204
    assert client.post(f"{API}/ai/interactions/{iid}/reject").status_code == 204  # idempotent
    r = client.post(f"{API}/ai/interactions/{iid}/apply", json={"action_ids": ["a1"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_state"
    assert world.read(lambda s: s.get(Receipt, 1)).status == "IN_TRANSIT"
    row = world.read(lambda s: s.get(AiInteraction, iid))
    assert row.status == "REJECTED" and row.decided_by == 1


def test_split_and_override_on_the_same_order(client, world, llm):
    """Two actions on one order: the second runs at the version the first left (one apply, one transaction)."""
    world.receipt("R-1", SKU_A, NJ, 10, at(4))
    world.set_on_hand(SKU_A, NJ, 3)
    oid = world.order("SO-2", [(SKU_A, 8)], preferred_location_id=NJ)
    assert (world.line(oid).allocated_qty, world.line(oid).pegged_qty) == (3, 5)

    body = _interpret(client, llm, [
        _action("SPLIT_SHIPMENT", order_number="SO-2", sku="SKU-A"),
        _action("OVERRIDE_PROMISE", order_number="SO-2", line_no=1, override_date=day(5).isoformat()),
    ], text="ship what we have for SO-2 now, promise the rest for day 5")
    assert [a["label"] for a in body["proposal"]["actions"]][0] == "Split SO-2 line 1 (SKU-A): release 3 now, 5 later"
    assert body["proposal"]["preview"]["all_ok"]

    r = client.post(f"{API}/ai/interactions/{body['id']}/apply", json={"action_ids": ["a1", "a2"]})
    assert r.status_code == 200, r.text
    shipments = world.read(lambda s: list(s.scalars(select(Shipment))))
    assert [(sh.qty, sh.status) for sh in shipments] == [(3, "RELEASED")]
    line = world.line(oid)
    assert line.override_date == day(5) and line.released_qty == 3
    world.assert_consistent()


def test_a_failing_action_rolls_back_the_whole_apply(client, world, llm):
    _, oid = _setup_note(world)
    body = _interpret(client, llm, [
        _action("DELAY_RECEIPT", receipt_number="R-1", delay_days=2),
        _action("REASSIGN_LINE", order_number="SO-1", line_no=1, location="TX-01"),
    ])
    world.set_on_hand(SKU_A, TX, 0)  # TX can no longer beat the current promise; versions are unchanged
    preview = client.post(f"{API}/ai/interactions/{body['id']}/preview", json={"action_ids": ["a1", "a2"]}).json()
    assert not preview["all_ok"] and preview["results"][1]["error"]["code"] == "reassign_later"

    r = client.post(f"{API}/ai/interactions/{body['id']}/apply", json={"action_ids": ["a1", "a2"]})
    assert r.status_code == 422
    assert from_db(world.read(lambda s: s.get(Receipt, 1)).expected_arrival_time) == at(4)  # a1 rolled back too
    assert world.line(oid).planned_location_id == NJ


def test_unresolvable_actions_and_listing(client, world, llm):
    _setup_note(world)
    body = _interpret(client, llm, [
        _action("EXPEDITE_RECEIPT", receipt_number="R-1", new_arrival_date=day(9).isoformat()),  # later, not earlier
        _action("REASSIGN_LINE", order_number="SO-1", line_no=1, location="ZZ-99"),
        _action("SPLIT_SHIPMENT", order_number="SO-1", line_no=1),  # nothing on hand at NJ
    ])
    problems = [a["problem"] for a in body["proposal"]["actions"]]
    assert "not earlier" in problems[0] and "ZZ-99 not found" in problems[1] and "nothing on hand" in problems[2]
    assert body["proposal"]["preview"] == {"results": [], "plan_changes": [], "all_ok": True}

    page = client.get(f"{API}/ai/interactions", params={"feature": "NOTE_TO_ACTIONS"}).json()
    assert page["total"] == 1 and page["items"][0]["input_text"] == "R-1 is 3 days late"
    detail = client.get(f"{API}/ai/interactions/{body['id']}").json()
    assert detail["prompt_text"].startswith("You turn") and detail["context"]["open_receipts"][0]["receipt_number"] == "R-1"


def test_note_validation(client, world, llm):
    assert client.post(f"{API}/ai/notes/interpret", json={"text": ""}).status_code == 422
    assert client.post(f"{API}/ai/notes/interpret", json={"text": "x", "order_id": 999}).status_code == 422
    assert llm.calls == []
