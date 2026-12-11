"""Replan-all picks up what only the passage of time changes (app/services/replan.py)."""
from __future__ import annotations

from datetime import timedelta

from app.services.replan import replan_all

from .conftest import NJ, SKU_A, SKU_B, TX, day


def test_replan_rolls_promises_forward_and_is_idempotent(world):
    world.set_on_hand(SKU_A, TX, 5)  # TX has 1 handling day
    with world.factory.begin() as s:
        from app.db.models import LocationRow
        s.get(LocationRow, TX).handling_days = 1
    oid = world.order("SO-1", [(SKU_A, 5)], preferred_location_id=TX)
    world.recompute(SKU_A)
    assert world.line(oid).promised_date == day(1)

    tomorrow = world.now + timedelta(days=1)
    report = replan_all(world.factory, now=tomorrow)
    assert report.skus == 3 and report.skus_changed == 1 and report.promise_changes == 1 and not report.failed
    assert world.line(oid).promised_date == day(2)  # still on hand, shipped a day later
    assert "PROMISE_SLIPPED" not in world.open_types(oid)  # time passing is not a slip (RULES 9)

    again = replan_all(world.factory, now=tomorrow)
    assert again.skus_changed == 0 and again.promise_changes == 0


def test_replan_with_nothing_to_do(world):
    world.set_on_hand(SKU_B, NJ, 3)
    world.order("SO-2", [(SKU_B, 2)])
    assert replan_all(world.factory, now=world.now).promise_changes == 0
