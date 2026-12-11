"""The allocation engine (RULES 4).

    plan = allocate(snapshot, locations, now, config)

Pure and deterministic: the same inputs always give an equal SkuPlan, no
matter what order the snapshot's tuples are in.

Algorithm, per SKU:
  1. Build supply buckets per location: free on-hand (available today), then
     open receipts (available at max(local arrival date, today)). Buckets are
     sorted by (date, on-hand first, receipt_number, receipt id). Receipts past
     the horizon are dropped.
  2. Sort demand by rank: priority DESC, confirmed_at, order_number, line_no.
  3. For each line: the allowed locations are the preferred one if any
     (line > order > customer), else all active locations. Simulate
     earliest-first consumption at each one and pick a location (see
     _choose). Commit the consumption as pegs. Whatever is left uncovered is short.
  4. Promise and reason come from the pegs (RULES 4.6).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .clock import local_date, local_today, require_aware
from .types import (
    OPEN_RECEIPT_STATUSES,
    DemandLine,
    EngineConfig,
    LinePlan,
    Location,
    Peg,
    PromiseBasis,
    ReceiptSupply,
    SkuPlan,
    SkuSnapshot,
    SourceType,
)


@dataclass
class SupplyBucket:
    """One unit of supply at one location. `remaining` is mutated while allocating."""

    location_id: int
    available_date: date
    source_type: SourceType
    qty: int
    remaining: int
    receipt: ReceiptSupply | None = None
    receipt_local_date: date | None = None  # before clamping to today; used for "overdue" wording

    @property
    def receipt_id(self) -> int | None:
        return self.receipt.id if self.receipt else None

    @property
    def sort_key(self) -> tuple:
        if self.receipt is None:
            return (self.available_date, 0, "", 0)
        return (self.available_date, 1, self.receipt.receipt_number, self.receipt.id)


@dataclass(frozen=True)
class _Simulation:
    location_id: int
    takes: tuple[tuple[SupplyBucket, int], ...]
    covered: int
    cover_date: date | None  # date of the last bucket used; None if nothing covered
    on_hand_used: int


# --------------------------------------------------------------------------- public API


def allocate(
    snapshot: SkuSnapshot,
    locations: Mapping[int, Location],
    now: datetime,
    config: EngineConfig = EngineConfig(),
) -> SkuPlan:
    require_aware(now, "now")
    _validate(snapshot, locations)

    today = {loc_id: local_today(now, loc, config) for loc_id, loc in locations.items()}
    buckets = build_supply_buckets(snapshot, locations, now, config)

    line_plans: list[LinePlan] = []
    for demand in sorted(snapshot.demand, key=lambda d: d.rank_key):
        if demand.open_qty <= 0:
            continue  # EC-A14: nothing left to allocate; the diff clears any old pegs
        line_plans.append(
            _plan_line(demand, snapshot, locations, buckets, today, now, config)
        )
    return SkuPlan(sku_id=snapshot.sku_id, lines=tuple(line_plans))


def build_supply_buckets(
    snapshot: SkuSnapshot,
    locations: Mapping[int, Location],
    now: datetime,
    config: EngineConfig = EngineConfig(),
) -> dict[int, list[SupplyBucket]]:
    """Supply per location in consumption order, with full `remaining`."""
    out: dict[int, list[SupplyBucket]] = {loc_id: [] for loc_id in locations}

    for oh in snapshot.on_hand:
        if oh.free_qty <= 0:
            continue
        loc = locations[oh.location_id]
        out[oh.location_id].append(
            SupplyBucket(
                location_id=oh.location_id,
                available_date=local_today(now, loc, config),
                source_type=SourceType.ON_HAND,
                qty=oh.free_qty,
                remaining=oh.free_qty,
            )
        )

    for r in snapshot.receipts:
        if r.status not in OPEN_RECEIPT_STATUSES:
            continue
        loc = locations[r.location_id]
        today = local_today(now, loc, config)
        arrival = local_date(r.expected_arrival, loc, config)
        effective = max(arrival, today)  # RULES 2.6: overdue means "today", never the past
        if effective > today + timedelta(days=config.horizon_days):
            continue  # EC-A10
        out[r.location_id].append(
            SupplyBucket(
                location_id=r.location_id,
                available_date=effective,
                source_type=SourceType.RECEIPT,
                qty=r.qty,
                remaining=r.qty,
                receipt=r,
                receipt_local_date=arrival,
            )
        )

    for lst in out.values():
        lst.sort(key=lambda b: b.sort_key)
    return out


# --------------------------------------------------------------------------- internals


def _validate(snapshot: SkuSnapshot, locations: Mapping[int, Location]) -> None:
    def known(loc_id: int | None, what: str) -> None:
        if loc_id is not None and loc_id not in locations:
            raise ValueError(f"{what} references unknown location {loc_id}")

    codes: set[str] = set()
    for loc_id, loc in locations.items():
        if loc_id != loc.id:
            raise ValueError(f"locations key {loc_id} does not match Location.id {loc.id}")
        if loc.code in codes:
            raise ValueError(f"duplicate location code {loc.code}")  # code is the final tie-breaker
        codes.add(loc.code)

    seen_on_hand: set[int] = set()
    for oh in snapshot.on_hand:
        known(oh.location_id, "on_hand")
        if oh.free_qty < 0:
            raise ValueError(f"negative free on-hand at location {oh.location_id}")
        if oh.location_id in seen_on_hand:
            raise ValueError(f"duplicate on-hand entry for location {oh.location_id}")
        seen_on_hand.add(oh.location_id)

    seen_receipts: set[int] = set()
    for r in snapshot.receipts:
        known(r.location_id, f"receipt {r.receipt_number}")
        require_aware(r.expected_arrival, f"receipt {r.receipt_number}.expected_arrival")
        if r.qty <= 0:
            raise ValueError(f"receipt {r.receipt_number} has non-positive qty")
        if r.id in seen_receipts:
            raise ValueError(f"duplicate receipt id {r.id}")
        seen_receipts.add(r.id)

    seen_lines: set[int] = set()
    for d in snapshot.demand:
        if d.open_qty < 0:
            raise ValueError(f"line {d.line_id} has negative open qty")
        if d.line_id in seen_lines:
            raise ValueError(f"duplicate line id {d.line_id}")
        seen_lines.add(d.line_id)
        require_aware(d.confirmed_at, f"line {d.line_id}.confirmed_at")
        known(d.line_preferred_location_id, f"line {d.line_id}")
        known(d.order_preferred_location_id, f"line {d.line_id} (order preference)")
        known(d.customer_preferred_location_id, f"line {d.line_id} (customer preference)")


def _allowed_locations(demand: DemandLine, locations: Mapping[int, Location]) -> list[int]:
    preferred = demand.preferred_location_id
    if preferred is not None:
        # A preference is a hard constraint (RULES 4.5), even if the location is inactive.
        return [preferred]
    return [loc_id for loc_id, loc in locations.items() if loc.is_active]


def _simulate(location_id: int, need: int, buckets: list[SupplyBucket]) -> _Simulation:
    takes: list[tuple[SupplyBucket, int]] = []
    remaining_need = need
    on_hand_used = 0
    for b in buckets:
        if remaining_need == 0:
            break
        if b.remaining <= 0:
            continue
        take = min(b.remaining, remaining_need)
        takes.append((b, take))
        remaining_need -= take
        if b.source_type is SourceType.ON_HAND:
            on_hand_used += take
    return _Simulation(
        location_id=location_id,
        takes=tuple(takes),
        covered=need - remaining_need,
        cover_date=takes[-1][0].available_date if takes else None,
        on_hand_used=on_hand_used,
    )


def _choose(sims: list[_Simulation], need: int, locations: Mapping[int, Location]) -> _Simulation | None:
    """RULES 4.5 step 3."""
    if not sims:
        return None
    full = [s for s in sims if s.covered == need]
    if full:
        return min(full, key=lambda s: (s.cover_date, -s.on_hand_used, locations[s.location_id].code))
    return min(
        sims,
        key=lambda s: (
            -s.covered,
            s.cover_date or date.max,
            locations[s.location_id].code,
        ),
    )


def _plan_line(
    demand: DemandLine,
    snapshot: SkuSnapshot,
    locations: Mapping[int, Location],
    buckets: dict[int, list[SupplyBucket]],
    today: Mapping[int, date],
    now: datetime,
    config: EngineConfig,
) -> LinePlan:
    need = demand.open_qty
    sims = [_simulate(loc_id, need, buckets[loc_id]) for loc_id in _allowed_locations(demand, locations)]
    chosen = _choose(sims, need, locations)

    pegs: list[Peg] = []
    takes: tuple[tuple[SupplyBucket, int], ...] = chosen.takes if chosen else ()
    for bucket, qty in takes:
        bucket.remaining -= qty
        pegs.append(
            Peg(
                line_id=demand.line_id,
                location_id=bucket.location_id,
                source_type=bucket.source_type,
                receipt_id=bucket.receipt_id,
                qty=qty,
                available_date=bucket.available_date,
            )
        )

    allocated = sum(p.qty for p in pegs if p.source_type is SourceType.ON_HAND)
    pegged = sum(p.qty for p in pegs if p.source_type is SourceType.RECEIPT)
    short = need - allocated - pegged

    location = locations[chosen.location_id] if chosen else None
    loc_today = today[location.id] if location else now.astimezone(ZoneInfo(config.default_tz)).date()
    handling = location.handling_days if location else 0
    where = location.code if location else "no active location"

    promised, basis, reason = _promise(
        takes=takes,
        short=short,
        covered=allocated + pegged,
        lead_time_days=snapshot.lead_time_days,
        loc_today=loc_today,
        handling=handling,
        where=where,
    )
    return LinePlan(
        line_id=demand.line_id,
        order_id=demand.order_id,
        open_qty=need,
        planned_location_id=location.id if location else None,
        allocated_qty=allocated,
        pegged_qty=pegged,
        short_qty=short,
        promised_date=promised,
        promise_basis=basis,
        promise_reason=reason,
        pegs=tuple(pegs),
    )


def _promise(
    *,
    takes: tuple[tuple[SupplyBucket, int], ...],
    short: int,
    covered: int,
    lead_time_days: int | None,
    loc_today: date,
    handling: int,
    where: str,
) -> tuple[date | None, PromiseBasis, str]:
    """RULES 4.6."""
    handling_note = f"; +{handling} handling day{'s' if handling != 1 else ''}" if handling else ""
    latest = max((b.available_date for b, _ in takes), default=None)

    if short == 0:
        assert latest is not None  # open_qty > 0 and fully covered means there is at least one take
        receipt_buckets = [b for b, _ in takes if b.receipt is not None]
        if not receipt_buckets:
            return latest + timedelta(days=handling), PromiseBasis.ON_HAND, f"Ready from on-hand at {where}{handling_note}"
        # The bucket that sets the date: latest date, and the last one consumed on a tie.
        driver = max(enumerate(receipt_buckets), key=lambda ib: (ib[1].available_date, ib[0]))[1]
        return latest + timedelta(days=handling), PromiseBasis.INBOUND, _inbound_reason(driver, where) + handling_note

    if lead_time_days is not None:
        estimate = loc_today + timedelta(days=lead_time_days)
        base = max(estimate, latest) if latest else estimate
        covered_note = f" ({covered} covered at {where})" if covered else ""
        return (
            base + timedelta(days=handling),
            PromiseBasis.ESTIMATED_LEAD_TIME,
            f"{short} units have no supply; estimated from {lead_time_days}-day lead time{covered_note}{handling_note}",
        )

    return (
        None,
        PromiseBasis.UNPROMISABLE,
        f"{short} units have no supply and SKU has no lead time; cannot promise",
    )


def _inbound_reason(bucket: SupplyBucket, where: str) -> str:
    r = bucket.receipt
    assert r is not None and bucket.receipt_local_date is not None
    if bucket.receipt_local_date < bucket.available_date:
        return (
            f"Waiting for inbound {r.receipt_number} ({r.status}), overdue since "
            f"{bucket.receipt_local_date.isoformat()}, assumed available "
            f"{bucket.available_date.isoformat()} at {where}"
        )
    return f"Waiting for inbound {r.receipt_number} ({r.status}) arriving {bucket.available_date.isoformat()} at {where}"
