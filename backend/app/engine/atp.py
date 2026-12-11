"""Time-phased Available-to-Promise (RULES 4.7).

ATP(location, d) = supply available on or before d - pegs dated on or before d.

Pegs only ever consume existing buckets, so ATP is never negative and never
decreases over time. It is the quantity a new, lowest-ranked demand could get.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from .allocate import build_supply_buckets
from .types import EngineConfig, Location, SkuPlan, SkuSnapshot


@dataclass(frozen=True)
class AtpPoint:
    date: date
    cumulative_supply: int
    cumulative_allocated: int

    @property
    def atp(self) -> int:
        return self.cumulative_supply - self.cumulative_allocated


def compute_atp(
    snapshot: SkuSnapshot,
    plan: SkuPlan,
    locations: Mapping[int, Location],
    now: datetime,
    config: EngineConfig = EngineConfig(),
) -> dict[int, tuple[AtpPoint, ...]]:
    """One point per date at which supply or allocation changes, per location."""
    buckets = build_supply_buckets(snapshot, locations, now, config)

    supply_by: dict[int, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for loc_id, lst in buckets.items():
        for b in lst:
            supply_by[loc_id][b.available_date] += b.qty

    pegged_by: dict[int, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for p in plan.pegs:
        pegged_by[p.location_id][p.available_date] += p.qty

    out: dict[int, tuple[AtpPoint, ...]] = {}
    for loc_id in sorted(locations):
        dates = sorted(set(supply_by[loc_id]) | set(pegged_by[loc_id]))
        supply = allocated = 0
        points = []
        for d in dates:
            supply += supply_by[loc_id].get(d, 0)
            allocated += pegged_by[loc_id].get(d, 0)
            points.append(AtpPoint(d, supply, allocated))
        out[loc_id] = tuple(points)
    return out


def atp_on(points: tuple[AtpPoint, ...], on: date) -> int:
    """ATP at the end of `on`: the last point dated on or before it."""
    value = 0
    for p in points:
        if p.date > on:
            break
        value = p.atp
    return value
