"""Orders against MySQL: state machine, edits, release/ship, cancel, competing demand."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db.models import AuditLog, InventoryLedger, Shipment
from app.services import orders as svc
from app.services.errors import Conflict, StaleVersion, ValidationFailed

from app.services import receipts as rsvc

from .conftest import NJ, NOW, SKU_A, SKU_B, SKU_LT, TODAY, TX, at, day


def _ver(world, oid) -> int:
    return world.order_row(oid).version


# --------------------------------------------------------------------------- creation & confirmation


def test_draft_is_not_planned_until_confirmed(world):
    world.set_on_hand(SKU_A, NJ, 10)
    oid = world.order("SO-1", [(SKU_A, 4)], confirm=False)
    assert world.line(oid).plan_version is None
    world.tx(lambda s: svc.confirm_order(s, world.ctx(), oid, expected_version=1))
    ln = world.line(oid)
    assert (ln.allocated_qty, ln.planned_location_id, ln.promised_date) == (4, NJ, TODAY)
    assert world.order_row(oid).promised_date == TODAY


def test_ec_o01_duplicate_order_number(world):
    world.order("SO-1", [(SKU_A, 1)], confirm=False)
    with pytest.raises(Conflict):
        world.order("SO-1", [(SKU_A, 1)], confirm=False)


def test_ec_o02_confirm_without_lines(world):
    oid = world.order("SO-1", [], confirm=False)
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.confirm_order(s, world.ctx(), oid))


def test_ec_o03_confirm_twice_keeps_rank(world):
    oid = world.order("SO-1", [(SKU_A, 1)])
    first = world.order_row(oid).confirmed_at
    world.tx(lambda s: svc.confirm_order(s, world.ctx(now=NOW + timedelta(hours=1)), oid))
    assert world.order_row(oid).confirmed_at == first


def test_ec_o10_duplicate_sku_rejected(world):
    with pytest.raises(ValidationFailed):
        world.order("SO-1", [(SKU_A, 1), (SKU_A, 2)], confirm=False)
    oid = world.order("SO-2", [(SKU_A, 1)], confirm=False)
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.add_line(s, world.ctx(), oid, expected_version=1, line=svc.NewLine(SKU_A, 3)))


# --------------------------------------------------------------------------- competing demand


def test_ec_a01_last_units_go_to_earlier_confirmation(world):
    world.set_on_hand(SKU_A, NJ, 5)
    first = world.order("SO-1", [(SKU_A, 5)], confirm_at=NOW)
    second = world.order("SO-2", [(SKU_A, 5)], confirm_at=NOW + timedelta(minutes=1))
    assert world.line(first).allocated_qty == 5
    assert world.line(second).short_qty == 5
    assert world.open_types(second) == {"BACKORDERED", "UNPROMISABLE"}


def test_ec_o17_priority_upgrade_takes_supply_and_reports_slip(world):
    world.set_on_hand(SKU_A, NJ, 5)
    world.receipt("R-1", SKU_A, NJ, 5, at(7))
    med = world.order("SO-MED", [(SKU_A, 5)])
    other = world.order("SO-OTHER", [(SKU_A, 5)], confirm_at=NOW + timedelta(minutes=5))
    assert world.line(med).promised_date == TODAY
    world.tx(lambda s: svc.update_order(s, world.ctx(), other, expected_version=_ver(world, other), priority="HIGH"))
    assert world.line(other).promised_date == TODAY
    assert world.line(med).promised_date == day(7)
    assert "PROMISE_SLIPPED" in world.open_types(med)
    assert world.order_row(med).risk_score > 0


def test_ec_o04_qty_decrease_frees_supply(world):
    world.set_on_hand(SKU_A, NJ, 10)
    big = world.order("SO-BIG", [(SKU_A, 8)])
    small = world.order("SO-SMALL", [(SKU_A, 5)], confirm_at=NOW + timedelta(minutes=1))
    assert world.line(small).short_qty == 3
    world.tx(lambda s: svc.update_line(s, world.ctx(), big, world.line(big).id,
                                       expected_version=_ver(world, big), qty=5))
    assert (world.line(small).allocated_qty, world.line(small).short_qty) == (5, 0)
    assert world.open_types(small) == set()
    changes = world.count(AuditLog, AuditLog.action == "PLAN_CHANGED", AuditLog.order_id == small)
    assert changes == 2  # first plan + improvement


def test_ec_o05_qty_increase_keeps_rank(world):
    world.set_on_hand(SKU_A, NJ, 10)
    first = world.order("SO-1", [(SKU_A, 4)])
    second = world.order("SO-2", [(SKU_A, 4)], confirm_at=NOW + timedelta(minutes=1))
    world.tx(lambda s: svc.update_line(s, world.ctx(), first, world.line(first).id,
                                       expected_version=_ver(world, first), qty=8))
    assert world.line(first).allocated_qty == 8
    assert (world.line(second).allocated_qty, world.line(second).short_qty) == (2, 2)


def test_ec_o06_o07_quantity_floors(world):
    world.set_on_hand(SKU_A, NJ, 10)
    oid = world.order("SO-1", [(SKU_A, 6)])
    lid = world.line(oid).id
    world.tx(lambda s: svc.release_line(s, world.ctx(), oid, lid, qty=4))
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.update_line(s, world.ctx(), oid, lid, expected_version=_ver(world, oid), qty=3))
    with pytest.raises(ValidationFailed):
        world.tx(lambda s: svc.update_line(s, world.ctx(), oid, lid, expected_version=_ver(world, oid), qty=0))


def test_ec_o08_o09_line_delete_rules_and_soft_delete(world):
    world.set_on_hand(SKU_A, NJ, 10)
    world.set_on_hand(SKU_B, NJ, 10)
    oid = world.order("SO-1", [(SKU_A, 2), (SKU_B, 3)])
    a, b = world.lines(oid)
    world.tx(lambda s: svc.release_line(s, world.ctx(), oid, a.id, qty=1))
    with pytest.raises(ValidationFailed):  # EC-O09
        world.tx(lambda s: svc.delete_line(s, world.ctx(), oid, a.id, expected_version=_ver(world, oid)))
    world.tx(lambda s: svc.delete_line(s, world.ctx(), oid, b.id, expected_version=_ver(world, oid)))
    b_after = world.lines(oid)[1]
    assert b_after.deleted_at is not None and b_after.canceled_qty == 3 and b_after.plan_version is None
    with pytest.raises(ValidationFailed):  # EC-O08: a is now the last active line
        world.tx(lambda s: svc.delete_line(s, world.ctx(), oid, a.id, expected_version=_ver(world, oid)))
    # The SKU can be added back after a soft delete.
    new = world.tx(lambda s: svc.add_line(s, world.ctx(), oid, expected_version=_ver(world, oid),
                                          line=svc.NewLine(SKU_B, 1)))
    assert new.line_no == 3
    world.assert_consistent()


def test_draft_line_delete_is_hard(world):
    oid = world.order("SO-1", [(SKU_A, 1), (SKU_B, 1)], confirm=False)
    lid = world.lines(oid)[1].id
    world.tx(lambda s: svc.delete_line(s, world.ctx(), oid, lid, expected_version=1))
    assert len(world.lines(oid)) == 1


# --------------------------------------------------------------------------- fulfillment


def test_full_lifecycle_with_split_shipment(world):
    world.set_on_hand(SKU_A, NJ, 4)
    rid = world.receipt("R-1", SKU_A, NJ, 10, at(3))
    oid = world.order("SO-1", [(SKU_A, 10)])
    lid = world.line(oid).id
    assert (world.line(oid).allocated_qty, world.line(oid).pegged_qty) == (4, 6)

    sh1 = world.tx(lambda s: svc.release_line(s, world.ctx(), oid, lid, qty=4, reason="customer wants partial ASAP"))
    assert world.order_row(oid).status == "FULFILLING"
    assert world.balance(SKU_A, NJ).hard_reserved == 4
    ln = world.line(oid)
    assert (ln.released_qty, ln.open_qty, ln.pegged_qty) == (4, 6, 6)

    world.tx(lambda s: svc.ship_shipment(s, world.ctx(), sh1.id))
    assert (world.balance(SKU_A, NJ).on_hand, world.balance(SKU_A, NJ).hard_reserved) == (0, 0)

    world.tx(lambda s: rsvc.receive_receipt(s, world.ctx(), rid))
    assert world.line(oid).allocated_qty == 6
    sh2 = world.tx(lambda s: svc.release_line(s, world.ctx(), oid, lid, qty=6))
    world.tx(lambda s: svc.ship_shipment(s, world.ctx(), sh2.id))

    o = world.order_row(oid)
    assert (o.status, o.closed_at is not None, o.open_exception_count) == ("SHIPPED", True, 0)
    assert world.line(oid).shipped_qty == 10
    assert world.balance(SKU_A, NJ).on_hand == 4  # 4 + 10 received - 10 shipped
    world.assert_consistent()


def test_ec_o14_ship_twice_is_noop(world):
    world.set_on_hand(SKU_A, NJ, 5)
    oid = world.order("SO-1", [(SKU_A, 5)])
    sh = world.tx(lambda s: svc.release_line(s, world.ctx(), oid, world.line(oid).id, qty=5))
    first = world.tx(lambda s: svc.ship_shipment(s, world.ctx(), sh.id))
    second = world.tx(lambda s: svc.ship_shipment(s, world.ctx(), sh.id))
    assert (first.already_shipped, second.already_shipped) == (False, True)
    assert world.count(InventoryLedger, InventoryLedger.source_type == "SHIPMENT") == 1
    assert world.balance(SKU_A, NJ).on_hand == 0


def test_ec_o15_cannot_release_more_than_on_hand_allocation(world):
    world.set_on_hand(SKU_A, NJ, 3)
    world.receipt("R-1", SKU_A, NJ, 5, at(2))
    oid = world.order("SO-1", [(SKU_A, 8)])
    with pytest.raises(ValidationFailed) as err:
        world.tx(lambda s: svc.release_line(s, world.ctx(), oid, world.line(oid).id, qty=4))
    assert err.value.details == {"allocated_qty": 3}


def test_ec_a05_released_units_are_never_reassigned(world):
    world.set_on_hand(SKU_A, NJ, 5)
    low = world.order("SO-LOW", [(SKU_A, 5)], priority="LOW")
    world.tx(lambda s: svc.release_line(s, world.ctx(), low, world.line(low).id, qty=5))
    high = world.order("SO-HIGH", [(SKU_A, 5)], priority="HIGH")
    assert world.line(high).allocated_qty == 0
    assert "HIGH_PRI_NOT_ON_HAND" in world.open_types(high)


# --------------------------------------------------------------------------- cancel


def test_ec_o11_cancel_releases_supply_and_closes_exceptions(world):
    world.set_on_hand(SKU_A, NJ, 5)
    first = world.order("SO-1", [(SKU_A, 5)])
    second = world.order("SO-2", [(SKU_A, 5)], confirm_at=NOW + timedelta(minutes=1))
    third = world.order("SO-3", [(SKU_A, 5)], confirm_at=NOW + timedelta(minutes=2))
    assert world.open_types(second) == world.open_types(third) == {"BACKORDERED", "UNPROMISABLE"}

    # Canceling a backordered order closes its exceptions as ORDER_CLOSED (EC-X05).
    world.tx(lambda s: svc.cancel_order(s, world.ctx(), second, reason="customer canceled"))
    assert world.order_row(second).status == "CANCELED"
    assert {e.resolution for e in world.exceptions(second, "BACKORDERED")} == {"ORDER_CLOSED"}
    assert world.line(second).plan_version is None

    # Canceling the order holding stock hands it to the next in line, whose exceptions clear.
    world.tx(lambda s: svc.cancel_order(s, world.ctx(), first, reason="customer canceled"))
    assert world.line(third).allocated_qty == 5
    assert world.open_types(third) == set()
    assert {e.resolution for e in world.exceptions(third, "BACKORDERED")} == {"CONDITION_CLEARED"}
    assert world.order_row(third).risk_score == 0
    world.assert_consistent()


def test_ec_o12_cancel_returns_released_units(world):
    world.set_on_hand(SKU_A, NJ, 5)
    oid = world.order("SO-1", [(SKU_A, 5)])
    world.tx(lambda s: svc.release_line(s, world.ctx(), oid, world.line(oid).id, qty=5))
    world.tx(lambda s: svc.cancel_order(s, world.ctx(), oid, reason="fraud"))
    assert world.order_row(oid).status == "CANCELED"
    assert world.balance(SKU_A, NJ).hard_reserved == 0
    assert world.read(lambda s: s.scalars(select(Shipment.status)).all()) == ["CANCELED"]
    world.assert_consistent()


def test_ec_o13_cancel_after_partial_ship_closes_as_shipped(world):
    world.set_on_hand(SKU_A, NJ, 3)
    oid = world.order("SO-1", [(SKU_A, 10)])
    sh = world.tx(lambda s: svc.release_line(s, world.ctx(), oid, world.line(oid).id, qty=3))
    world.tx(lambda s: svc.ship_shipment(s, world.ctx(), sh.id))
    world.tx(lambda s: svc.cancel_order(s, world.ctx(), oid, reason="customer accepts partial"))
    o, ln = world.order_row(oid), world.line(oid)
    assert (o.status, ln.shipped_qty, ln.canceled_qty) == ("SHIPPED", 3, 7)


def test_ec_o18_closed_orders_are_immutable(world):
    world.set_on_hand(SKU_A, NJ, 1)
    oid = world.order("SO-1", [(SKU_A, 1)])
    world.tx(lambda s: svc.cancel_order(s, world.ctx(), oid, reason="x"))
    with pytest.raises(Conflict):
        world.tx(lambda s: svc.update_order(s, world.ctx(), oid, expected_version=_ver(world, oid), priority="HIGH"))
    again = world.tx(lambda s: svc.cancel_order(s, world.ctx(), oid, reason="again"))
    assert again.status == "CANCELED"


def test_ec_o16_stale_order_version(world):
    oid = world.order("SO-1", [(SKU_A, 1)])
    v = _ver(world, oid)
    world.tx(lambda s: svc.update_order(s, world.ctx(), oid, expected_version=v, priority="HIGH"))
    with pytest.raises(StaleVersion):
        world.tx(lambda s: svc.update_order(s, world.ctx(), oid, expected_version=v, priority="LOW"))
    assert world.order_row(oid).priority == "HIGH"


# --------------------------------------------------------------------------- locations & lead time


def test_preferred_location_from_order_and_line(world):
    world.set_on_hand(SKU_A, NJ, 10)
    world.set_on_hand(SKU_A, TX, 10)
    oid = world.order("SO-1", [svc.NewLine(SKU_A, 2, preferred_location_id=TX)], preferred_location_id=NJ)
    assert world.line(oid).planned_location_id == TX


def test_ec_a07_backorder_lists_alternative_location(world):
    world.set_on_hand(SKU_A, TX, 10)
    oid = world.order("SO-1", [svc.NewLine(SKU_A, 4, preferred_location_id=NJ)])
    exc = world.open_exceptions(oid)[(world.line(oid).id, "BACKORDERED")]
    assert exc.details["alternatives"] == [{"location_id": TX, "code": "TX-01", "atp_today": 10}]


def test_lead_time_estimate(world):
    oid = world.order("SO-1", [(SKU_LT, 3)], requested_ship_date=day(5))
    ln = world.line(oid)
    assert (ln.promise_basis, ln.promised_date) == ("ESTIMATED_LEAD_TIME", day(14))
    assert world.open_types(oid) == {"BACKORDERED", "LATE_VS_REQUESTED"}
    o = world.order_row(oid)
    assert o.risk_score == 4 * 10 + 2 + 9  # max severity 4, MED, 9 days late


# --------------------------------------------------------------------------- slips vs the calendar


def test_on_hand_promise_rolling_forward_with_time_is_not_a_slip(world):
    world.set_on_hand(SKU_A, NJ, 10)
    oid = world.order("SO-ROLL", [(SKU_A, 5)])
    assert world.line(oid).promised_date == TODAY

    world.now = NOW + timedelta(days=2)  # two days pass and nothing ships
    world.recompute(SKU_A)

    assert world.line(oid).promised_date == day(2)
    assert "PROMISE_SLIPPED" not in world.open_types(oid)


def test_slip_after_time_passed_is_still_a_slip(world):
    world.set_on_hand(SKU_A, NJ, 5)
    world.receipt("R-ROLL", SKU_A, NJ, 5, at(7))
    med = world.order("SO-MED", [(SKU_A, 5)])
    assert world.line(med).promised_date == TODAY

    world.now = NOW + timedelta(days=1)
    world.order("SO-HIGH", [(SKU_A, 5)], priority="HIGH")  # takes the on-hand stock tomorrow

    assert world.line(med).promised_date == day(7)
    slip = world.exceptions(med, "PROMISE_SLIPPED")
    assert len(slip) == 1 and slip[0].details["previous_promise"] == TODAY.isoformat()


def test_lead_time_estimate_rolling_forward_is_not_a_slip(world):
    oid = world.order("SO-LT", [(SKU_LT, 3)])
    assert world.line(oid).promised_date == day(14)

    world.now = NOW + timedelta(days=3)
    world.recompute(SKU_LT)

    assert world.line(oid).promised_date == day(17)
    assert "PROMISE_SLIPPED" not in world.open_types(oid)


def test_inbound_promise_falling_back_to_lead_time_is_a_slip(world):
    world.receipt("R-LT", SKU_LT, NJ, 5, at(3))
    low = world.order("SO-LOW", [(SKU_LT, 5)], priority="LOW")
    assert world.line(low).promised_date == day(3)

    world.order("SO-HIGH", [(SKU_LT, 5)], priority="HIGH")  # takes the receipt; LOW falls back to lead time

    assert world.line(low).promised_date == day(14)
    assert "PROMISE_SLIPPED" in world.open_types(low)
