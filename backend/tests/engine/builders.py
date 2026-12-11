"""Short constructors for engine scenarios. Dates are relative to TODAY unless absolute."""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from app.engine import (
    DemandLine,
    EngineConfig,
    Location,
    OnHandSupply,
    Priority,
    ReceiptSupply,
    SkuPlan,
    SkuSnapshot,
    StoredLinePlan,
    StoredPeg,
    allocate,
)

# 15:00 UTC is 10:00 in New York: the same calendar day everywhere in the Americas and Europe.
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
TODAY = date(2026, 12, 10)
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)  # base confirmation time

NJ, TX, CA = 1, 2, 3
LOCS = {
    NJ: Location(NJ, "NJ-01", "America/New_York"),
    TX: Location(TX, "TX-01", "America/Chicago"),
    CA: Location(CA, "CA-01", "America/Los_Angeles"),
}


def day(n: int) -> date:
    return TODAY + timedelta(days=n)


def locs(*ids: int, **overrides: Location) -> dict[int, Location]:
    out = {i: LOCS[i] for i in ids}
    for loc in overrides.values():
        out[loc.id] = loc
    return out


def receipt(
    rid: int,
    location_id: int,
    qty: int,
    arrives: int | date | datetime,
    *,
    number: str | None = None,
    status: str = "IN_TRANSIT",
) -> ReceiptSupply:
    """`arrives` is a day offset from TODAY, a date (noon UTC) or an exact UTC datetime."""
    if isinstance(arrives, int):
        arrives = day(arrives)
    if not isinstance(arrives, datetime):
        arrives = datetime.combine(arrives, time(12, 0), tzinfo=UTC)
    return ReceiptSupply(
        id=rid,
        receipt_number=number or f"R-{rid:03d}",
        location_id=location_id,
        qty=qty,
        expected_arrival=arrives,
        status=status,
    )


def line(
    line_id: int,
    qty: int,
    *,
    priority: Priority = Priority.MED,
    confirmed_min: int = 0,
    order_number: str | None = None,
    order_id: int | None = None,
    line_no: int = 1,
    pref: int | None = None,
    order_pref: int | None = None,
    customer_pref: int | None = None,
) -> DemandLine:
    """By default each line is its own order. confirmed_min = minutes after T0."""
    oid = order_id if order_id is not None else line_id
    return DemandLine(
        line_id=line_id,
        order_id=oid,
        order_number=order_number or f"SO-{oid:04d}",
        line_no=line_no,
        priority=priority,
        confirmed_at=T0 + timedelta(minutes=confirmed_min),
        open_qty=qty,
        line_preferred_location_id=pref,
        order_preferred_location_id=order_pref,
        customer_preferred_location_id=customer_pref,
    )


def snap(
    on_hand: dict[int, int] | None = None,
    receipts: tuple[ReceiptSupply, ...] | list[ReceiptSupply] = (),
    demand: tuple[DemandLine, ...] | list[DemandLine] = (),
    *,
    lead_time: int | None = None,
) -> SkuSnapshot:
    return SkuSnapshot(
        sku_id=100,
        sku_code="SKU-100",
        lead_time_days=lead_time,
        on_hand=tuple(OnHandSupply(loc, qty) for loc, qty in (on_hand or {}).items()),
        receipts=tuple(receipts),
        demand=tuple(demand),
    )


def run(snapshot: SkuSnapshot, locations: dict[int, Location] | None = None, *, now: datetime = NOW,
        config: EngineConfig = EngineConfig()) -> SkuPlan:
    return allocate(snapshot, locations if locations is not None else locs(NJ, TX, CA), now, config)


def to_stored(plan: SkuPlan) -> tuple[list[StoredLinePlan], list[StoredPeg]]:
    """What the database would hold after persisting `plan`."""
    lines = [
        StoredLinePlan(
            line_id=lp.line_id,
            planned_location_id=lp.planned_location_id,
            allocated_qty=lp.allocated_qty,
            pegged_qty=lp.pegged_qty,
            short_qty=lp.short_qty,
            promised_date=lp.promised_date,
            promise_basis=lp.promise_basis,
            promise_reason=lp.promise_reason,
        )
        for lp in plan.lines
    ]
    pegs = [
        StoredPeg(
            id=1000 + i,
            line_id=p.line_id,
            location_id=p.location_id,
            source_type=p.source_type,
            receipt_id=p.receipt_id,
            qty=p.qty,
            available_date=p.available_date,
        )
        for i, p in enumerate(plan.pegs)
    ]
    return lines, pegs
