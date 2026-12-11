"""Receipts against MySQL: idempotent receive, edits, cancels, and their effect on plans and exceptions."""
from datetime import timedelta
import threading

import pytest
from sqlalchemy import select

from app.db.models import AuditLog, InventoryLedger, Receipt, ReceiptHistory
from app.services import receipts as svc
from app.services.errors import Conflict, StaleVersion, ValidationFailed

from .conftest import NJ, NOW, SKU_A, TODAY, TX, at, day


def _rcpt(world, rid) -> Receipt:
    return world.read(lambda s: s.get(Receipt, rid))


@pytest.fixture
def waiting(world):
    """One confirmed order of 5 x SKU-A at NJ with no stock, covered by inbound R-1 on day 4."""
    rid = world.receipt("R-1", SKU_A, NJ, 10, at(4))
    oid = world.order("SO-1", [(SKU_A, 5)])
    return world, rid, oid


def test_order_is_pegged_to_inbound(waiting):
    world, rid, oid = waiting
    ln = world.line(oid)
    assert (ln.allocated_qty, ln.pegged_qty, ln.short_qty) == (0, 5, 0)
    assert ln.promised_date == day(4)
    assert ln.promise_reason == "Waiting for inbound R-1 (IN_TRANSIT) arriving 2026-12-14 at NJ-01"
    assert world.open_types(oid) == {"BACKORDERED"}


def test_ec_r01_receive_twice_counts_once(waiting):
    world, rid, oid = waiting
    first = world.tx(lambda s: svc.receive_receipt(s, world.ctx(), rid))
    second = world.tx(lambda s: svc.receive_receipt(s, world.ctx(), rid))
    assert (first.already_received, second.already_received) == (False, True)
    assert world.balance(SKU_A, NJ).on_hand == 10
    assert world.count(InventoryLedger, InventoryLedger.source_type == "RECEIPT") == 1
    ln = world.line(oid)
    assert (ln.allocated_qty, ln.pegged_qty, ln.promised_date) == (5, 0, TODAY)  # promise moved earlier
    assert world.open_types(oid) == set()  # BACKORDERED cleared
    (exc,) = world.exceptions(oid, "BACKORDERED")
    assert exc.resolution == "CONDITION_CLEARED"
    world.assert_consistent()


def test_ec_r02_concurrent_receives_count_once(waiting):
    world, rid, _ = waiting
    barrier = threading.Barrier(4)
    results, errors = [], []

    def worker():
        barrier.wait()
        try:
            results.append(world.tx(lambda s: svc.receive_receipt(s, world.ctx(), rid)).already_received)
        except Exception as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(results) == [False, True, True, True]
    assert world.balance(SKU_A, NJ).on_hand == 10
    world.assert_consistent()


def test_ec_r03_r04_r05_receive_and_cancel_terminal_states(world):
    a = world.receipt("R-A", SKU_A, NJ, 5, at(3))
    b = world.receipt("R-B", SKU_A, NJ, 5, at(3))
    world.tx(lambda s: svc.cancel_receipt(s, world.ctx(), a, reason="vendor canceled"))
    with pytest.raises(Conflict):
        world.tx(lambda s: svc.receive_receipt(s, world.ctx(), a))  # EC-R03
    again = world.tx(lambda s: svc.cancel_receipt(s, world.ctx(), a, reason="dup"))
    assert again.already_canceled  # EC-R05
    world.tx(lambda s: svc.receive_receipt(s, world.ctx(), b))
    with pytest.raises(Conflict):
        world.tx(lambda s: svc.cancel_receipt(s, world.ctx(), b, reason="oops"))  # EC-R04


def test_ec_r06_over_receipt_and_ec_r07_zero(world):
    rid = world.receipt("R-1", SKU_A, NJ, 100, at(2))
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.receive_receipt(s, world.ctx(), rid, received_qty=0))
    world.tx(lambda s: svc.receive_receipt(s, world.ctx(), rid, received_qty=120))
    assert world.balance(SKU_A, NJ).on_hand == 120
    audit = world.read(lambda s: s.scalars(select(AuditLog).where(AuditLog.action == "RECEIPT_RECEIVED")).one())
    assert audit.after_json["variance"] == 20


def test_ec_r08_edit_after_received(world):
    rid = world.receipt("R-1", SKU_A, NJ, 5, at(2))
    world.tx(lambda s: svc.receive_receipt(s, world.ctx(), rid))
    with pytest.raises(Conflict):
        world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=2, quantity=9))


def test_ec_r09_r10_delay_then_expedite_back(waiting):
    world, rid, oid = waiting
    world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=1, expected_arrival=at(9),
                                          reason="vendor slip"))
    ln = world.line(oid)
    assert ln.promised_date == day(9)
    assert world.open_types(oid) == {"BACKORDERED", "INBOUND_DELAYED", "PROMISE_SLIPPED"}
    slip = world.open_exceptions(oid)[(ln.id, "PROMISE_SLIPPED")]
    assert slip.details == {"previous_promise": "2026-12-14", "new_promise": "2026-12-19", "baseline": "2026-12-14"}

    world.tx(lambda s: svc.expedite_receipt(s, world.ctx(), rid, new_arrival=at(4), reason="vendor recovered",
                                            expected_version=2))
    assert world.line(oid).promised_date == day(4)
    assert world.open_types(oid) == {"BACKORDERED"}  # delay and slip both auto-resolved
    history = world.read(lambda s: [h.change_type for h in s.scalars(
        select(ReceiptHistory).where(ReceiptHistory.receipt_id == rid).order_by(ReceiptHistory.id))])
    assert history == ["CREATED", "EDITED", "EXPEDITED"]


def test_ec_x04_second_slip_supersedes_first(waiting):
    world, rid, oid = waiting
    world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=1, expected_arrival=at(6)))
    world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=2, expected_arrival=at(9)))
    slips = world.exceptions(oid, "PROMISE_SLIPPED")
    assert [(e.status, e.resolution) for e in slips] == [("RESOLVED", "SUPERSEDED"), ("OPEN", None)]
    assert slips[1].details["baseline"] == "2026-12-14"  # baseline carried over from the first slip


def test_ec_r11_expedite_rules(waiting):
    world, rid, _ = waiting
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.expedite_receipt(s, world.ctx(), rid, new_arrival=at(-1), reason="x",
                                                expected_version=1))
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.expedite_receipt(s, world.ctx(), rid, new_arrival=at(8), reason="x",
                                                expected_version=1))
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.expedite_receipt(s, world.ctx(), rid, new_arrival=at(2), reason=" ",
                                                expected_version=1))


def test_ec_r12_overdue_receipt(world):
    rid = world.receipt("R-OLD", SKU_A, NJ, 5, at(-3))
    oid = world.order("SO-1", [(SKU_A, 5)])
    ln = world.line(oid)
    assert ln.promised_date == TODAY
    assert "overdue since 2026-12-07" in ln.promise_reason
    assert {"RECEIPT_OVERDUE", "INBOUND_DELAYED"} <= world.open_types(oid)
    assert world.open_exceptions(oid)[(ln.id, "RECEIPT_OVERDUE")].receipt_id == rid


def test_ec_r13_quantity_cut_shorts_lowest_rank(world):
    rid = world.receipt("R-1", SKU_A, NJ, 10, at(3))
    high = world.order("SO-H", [(SKU_A, 5)], priority="HIGH")
    low = world.order("SO-L", [(SKU_A, 5)], priority="LOW")
    world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=1, quantity=6))
    assert world.line(high).pegged_qty == 5
    assert (world.line(low).pegged_qty, world.line(low).short_qty) == (1, 4)
    assert "UNPROMISABLE" in world.open_types(low)


def test_ec_r14_cancel_receipt_flags_dependent_lines(world):
    rid = world.receipt("R-1", SKU_A, NJ, 10, at(3))
    o1 = world.order("SO-1", [(SKU_A, 4)])
    o2 = world.order("SO-2", [(SKU_A, 6)])
    world.tx(lambda s: svc.cancel_receipt(s, world.ctx(), rid, reason="vendor canceled PO"))
    for oid in (o1, o2):
        assert {"INBOUND_CANCELED", "UNPROMISABLE"} <= world.open_types(oid)
        (exc,) = world.exceptions(oid, "INBOUND_CANCELED")
        assert (exc.receipt_id, exc.details) == (rid, {"receipt_ids": [rid]})
        assert world.line(oid).short_qty == world.line(oid).qty


def test_ec_r15_stale_version_changes_nothing(waiting):
    world, rid, _ = waiting
    world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=1, quantity=12))
    with pytest.raises(StaleVersion):
        world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=1, quantity=3))
    assert (_rcpt(world, rid).quantity, _rcpt(world, rid).version) == (12, 2)


def test_ec_r16_external_eta_ignores_older_messages(waiting):
    world, rid, oid = waiting
    newer = world.tx(lambda s: svc.apply_external_eta(s, world.ctx(), rid, expected_arrival=at(6),
                                                      source_updated_at=at(0, 12)))
    older = world.tx(lambda s: svc.apply_external_eta(s, world.ctx(), rid, expected_arrival=at(2),
                                                      source_updated_at=at(0, 11)))
    assert (newer.ignored_stale, older.ignored_stale) == (False, True)
    assert world.line(oid).promised_date == day(6)


def test_ec_r17_bulk_create_is_all_or_nothing(world):
    good = svc.NewReceipt("R-1", SKU_A, NJ, 5, at(3))
    bad = svc.NewReceipt("R-2", SKU_A, 99, 0, at(3))
    with pytest.raises(ValidationFailed) as err:
        world.tx(lambda s: svc.bulk_create_receipts(s, world.ctx(), [good, bad]))
    assert set(err.value.details["rows"]) == {1}
    assert world.count(Receipt) == 0

    items = [svc.NewReceipt(f"R-{i}", SKU_A if i % 2 else 2, NJ if i < 3 else TX, 5, at(i)) for i in range(1, 6)]
    created = world.tx(lambda s: svc.bulk_create_receipts(s, world.ctx(), items))
    assert len(created) == 5


def test_duplicate_receipt_number_is_409(world):
    world.receipt("R-1", SKU_A, NJ, 5, at(3))
    with pytest.raises(Conflict):
        world.receipt("R-1", SKU_A, NJ, 5, at(3))


def test_ec_r19_no_going_back_to_planned(world):
    rid = world.receipt("R-1", SKU_A, NJ, 5, at(3), status="PLANNED")
    world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=1, status="IN_TRANSIT"))
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.update_receipt(s, world.ctx(), rid, expected_version=2, status="PLANNED"))


def test_ec_a11_rerun_writes_nothing(waiting):
    world, _, _ = waiting
    audit_before = world.count(AuditLog)
    first = world.recompute(SKU_A)
    second = world.recompute(SKU_A)
    assert first.diff.is_empty and second.diff.is_empty
    assert first.plan_version == second.plan_version
    assert world.count(AuditLog) == audit_before


def test_overdue_receipt_promise_rolling_forward_is_not_a_slip(world):
    world.receipt("R-LATE", SKU_A, NJ, 5, at(1))
    oid = world.order("SO-WAIT", [(SKU_A, 5)])
    assert world.line(oid).promised_date == day(1)

    world.now = NOW + timedelta(days=3)  # the receipt is now two days overdue: planned as arriving today
    world.recompute(SKU_A)

    assert world.line(oid).promised_date == day(3)
    types = world.open_types(oid)
    assert "RECEIPT_OVERDUE" in types
    assert "PROMISE_SLIPPED" not in types
