"""The demo seed must keep producing every scenario it documents (docs/SEED.md).

It runs the whole story through the services against the test database, at a fixed "now", then checks the
outcome of each scenario and the cross-table invariants.
"""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import seed
from app.config import get_settings
from app.db.models import (ExceptionRow, InventoryBalance, InventoryLedger, Order, OrderLine, Receipt, Shipment, Sku,
                           User)
from app.db.session import make_session_factory
from app.services.context import RequestContext
from app.services.locking import lock_skus
from app.services.planning import recompute_skus
from app.services.tx import run_in_transaction

from .conftest import TEST_URL

AS_OF = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)

EXPECTED = {
    # order: (status, promise basis per line, open exception types; "*" = acknowledged)
    "SO-1001": ("SHIPPED", [None], set()),
    "SO-1002": ("FULFILLING", ["ON_HAND", None], set()),
    "SO-1003": ("CONFIRMED", ["ON_HAND"], set()),
    "SO-1004": ("CONFIRMED", ["INBOUND"], {"LATE_VS_REQUESTED", "BACKORDERED"}),  # its slip was resolved
    "SO-1005": ("CONFIRMED", ["ESTIMATED_LEAD_TIME"], {"LATE_VS_REQUESTED", "PROMISE_SLIPPED", "BACKORDERED"}),
    "SO-1006": ("CONFIRMED", ["INBOUND"], {"LATE_VS_REQUESTED", "INBOUND_DELAYED", "PROMISE_SLIPPED", "BACKORDERED"}),
    "SO-1007": ("CONFIRMED", ["INBOUND"], {"HIGH_PRI_NOT_ON_HAND", "LATE_VS_REQUESTED", "INBOUND_DELAYED",
                                            "PROMISE_SLIPPED", "BACKORDERED"}),
    "SO-1008": ("CONFIRMED", ["INBOUND"], {"HIGH_PRI_NOT_ON_HAND", "INBOUND_DELAYED", "RECEIPT_OVERDUE*",
                                            "BACKORDERED"}),
    "SO-1009": ("CONFIRMED", ["ESTIMATED_LEAD_TIME"], {"LATE_VS_REQUESTED", "BACKORDERED"}),
    "SO-1010": ("CONFIRMED", ["UNPROMISABLE"], {"UNPROMISABLE", "HIGH_PRI_NOT_ON_HAND", "BACKORDERED"}),
    "SO-1011": ("CONFIRMED", ["INBOUND"], {"INBOUND_CANCELED", "LATE_VS_REQUESTED", "PROMISE_SLIPPED", "BACKORDERED"}),
    "SO-1012": ("CONFIRMED", ["ESTIMATED_LEAD_TIME"], {"INBOUND_CANCELED", "PROMISE_SLIPPED", "BACKORDERED"}),
    "SO-1013": ("CONFIRMED", ["INBOUND"], {"LATE_VS_REQUESTED", "BACKORDERED"}),
    "SO-1014": ("CONFIRMED", ["INBOUND"], {"LATE_VS_REQUESTED", "BACKORDERED", "OVERRIDE_UNSUPPORTED"}),
    "SO-1015": ("CONFIRMED", ["INBOUND"], {"BACKORDERED"}),
    "SO-1016": ("CONFIRMED", ["ON_HAND", "ESTIMATED_LEAD_TIME", "ESTIMATED_LEAD_TIME"],
                {"LATE_VS_REQUESTED", "PROMISE_SLIPPED", "BACKORDERED"}),
    "SO-1017": ("CANCELED", [None], set()),
    "SO-1018": ("CONFIRMED", ["INBOUND"], {"LATE_VS_REQUESTED", "INBOUND_DELAYED", "RECEIPT_OVERDUE", "BACKORDERED"}),
    "SO-1040": ("CONFIRMED", ["INBOUND"], {"HIGH_PRI_NOT_ON_HAND", "LATE_VS_REQUESTED", "BACKORDERED"}),
    "SO-1050": ("DRAFT", [None, None], set()),
    "SO-1051": ("DRAFT", [None], set()),
}


@pytest.fixture(scope="module")
def seeded(engine):
    seed.main(["--reset", "--database-url", TEST_URL, "--as-of", AS_OF.isoformat()])
    return make_session_factory(engine)


def _types(s: Session, order_id: int) -> set[str]:
    rows = s.scalars(select(ExceptionRow).where(ExceptionRow.order_id == order_id, ExceptionRow.status != "RESOLVED"))
    return {r.type + ("*" if r.status == "ACKNOWLEDGED" else "") for r in rows}


def test_every_documented_scenario(seeded):
    with seeded() as s:
        orders = {o.order_number: o for o in s.scalars(select(Order))}
        assert len(orders) == len(EXPECTED) + 24  # plus the filler orders
        for number, (status, bases, types) in EXPECTED.items():
            o = orders[number]
            lines = s.scalars(select(OrderLine).where(OrderLine.order_id == o.id).order_by(OrderLine.line_no)).all()
            got_bases = [ln.promise_basis if ln.open_qty > 0 and o.status not in ("DRAFT", "CANCELED") else None
                         for ln in lines]
            assert (o.status, got_bases, _types(s, o.id)) == (status, bases, types), number


def test_filler_orders_are_clean_and_partly_shipped(seeded):
    with seeded() as s:
        filler = s.scalars(select(Order).where(Order.order_number >= "SO-1100")).all()
        assert {o.status for o in filler} == {"CONFIRMED", "SHIPPED"}
        assert sum(o.status == "SHIPPED" for o in filler) == 4
        assert all(not _types(s, o.id) for o in filler), "filler orders should not raise exceptions"


def test_supply_side_scenarios(seeded):
    with seeded() as s:
        r = {x.receipt_number: x for x in s.scalars(select(Receipt))}
        assert r["PO-WID-1001"].status == "RECEIVED" and r["PO-WID-1001"].received_qty == 200
        assert r["PO-WID-1003"].received_qty == 90  # short receipt; the duplicate receive was a no-op
        ledger = s.scalars(select(InventoryLedger).where(InventoryLedger.source_type == "RECEIPT")).all()
        assert sorted(e.delta for e in ledger) == [90, 200]
        assert r["PO-PMP-7001"].status == "CANCELED"
        assert r["PO-SNS-3001"].expected_arrival_time > r["PO-SNS-3001"].original_expected_arrival  # delayed
        assert r["PO-GAD-2002"].expected_arrival_time < r["PO-GAD-2002"].original_expected_arrival  # expedited

        bracket = s.scalar(select(ExceptionRow).join(Order).where(
            Order.order_number == "SO-1013", ExceptionRow.type == "BACKORDERED"))
        assert [a["code"] for a in bracket.details["alternatives"]] == ["TX-01"]

        assert s.scalar(select(Sku.is_active).where(Sku.sku_code == "GSK-010")) is False
        released = s.scalars(select(Shipment).where(Shipment.status == "RELEASED")).all()
        assert [sh.qty for sh in released] == [25]
        assert s.scalar(select(User.username)) == "planner"


def test_invariants_hold_and_a_replan_changes_nothing(seeded):
    with seeded() as s:
        for bal in s.scalars(select(InventoryBalance)):
            ledger = s.scalar(select(func.coalesce(func.sum(InventoryLedger.delta), 0)).where(
                InventoryLedger.sku_id == bal.sku_id, InventoryLedger.location_id == bal.location_id))
            assert bal.on_hand == ledger
        for ln in s.scalars(select(OrderLine).where(OrderLine.plan_version.is_not(None))):
            assert ln.allocated_qty + ln.pegged_qty + ln.short_qty == ln.open_qty
        sku_ids = s.scalars(select(Sku.id)).all()

    ctx = RequestContext(actor_id=None, now=AS_OF, settings=get_settings())

    def replan(s: Session):
        lock_skus(s, sku_ids)
        return recompute_skus(s, ctx, sku_ids)
    results = run_in_transaction(seeded, replan)
    assert all(r.diff.is_empty for r in results.values())
