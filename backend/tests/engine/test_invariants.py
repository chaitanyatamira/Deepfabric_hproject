"""Seeded random scenarios checked against invariants that must hold for any input.

This is a property test without a Hypothesis dependency. Every seed is
reproducible: a failing case reports its seed.
"""
import random
from collections import defaultdict
from dataclasses import replace

import pytest

from app.engine import (
    EngineConfig,
    Priority,
    SourceType,
    compute_atp,
    diff_plan,
)

from .builders import CA, NJ, NOW, TX, line, locs, receipt, run, snap, to_stored

SEEDS = range(300)


def _scenario(seed: int):
    rng = random.Random(seed)
    loc_ids = rng.sample([NJ, TX, CA], rng.randint(1, 3))
    on_hand = {loc: rng.randint(0, 30) for loc in loc_ids if rng.random() < 0.8}
    statuses = ["PLANNED", "IN_TRANSIT", "IN_TRANSIT", "RECEIVED", "CANCELED"]
    receipts = [
        receipt(i, rng.choice(loc_ids), rng.randint(1, 25), rng.randint(-5, 100), status=rng.choice(statuses))
        for i in range(1, rng.randint(1, 6))
    ]
    demand = [
        line(
            i,
            rng.randint(0, 40),
            priority=rng.choice(list(Priority)),
            confirmed_min=rng.randint(0, 5),  # frequent ties, to exercise tie-breakers
            pref=rng.choice(loc_ids) if rng.random() < 0.25 else None,
        )
        for i in range(1, rng.randint(1, 10))
    ]
    lead_time = rng.choice([None, 7, 21])
    return snap(on_hand, receipts, demand, lead_time=lead_time), locs(*loc_ids)


@pytest.mark.parametrize("seed", SEEDS)
def test_invariants(seed):
    s, locations = _scenario(seed)
    plan = run(s, locations)
    config = EngineConfig()

    open_receipts = {r.id: r for r in s.receipts if r.status in ("PLANNED", "IN_TRANSIT")}
    free = {oh.location_id: oh.free_qty for oh in s.on_hand}

    # Every line with open qty is planned exactly once; quantities add up; one location per line.
    assert sorted(lp.line_id for lp in plan.lines) == sorted(d.line_id for d in s.demand if d.open_qty > 0)
    for lp in plan.lines:
        assert lp.allocated_qty + lp.pegged_qty + lp.short_qty == lp.open_qty, seed
        assert min(lp.allocated_qty, lp.pegged_qty, lp.short_qty) >= 0
        assert {p.location_id for p in lp.pegs} <= {lp.planned_location_id}
        assert len({p.source_key for p in lp.pegs}) == len(lp.pegs)  # matches uq_alloc_line_source
        if lp.short_qty == 0:
            assert lp.promised_date is not None

    # Supply is never over-consumed, and only open receipts at their own location are used.
    used_on_hand: dict[int, int] = defaultdict(int)
    used_receipt: dict[int, int] = defaultdict(int)
    for p in plan.pegs:
        assert p.qty > 0
        if p.source_type is SourceType.ON_HAND:
            used_on_hand[p.location_id] += p.qty
        else:
            assert p.receipt_id in open_receipts
            assert open_receipts[p.receipt_id].location_id == p.location_id
            used_receipt[p.receipt_id] += p.qty
    for loc, qty in used_on_hand.items():
        assert qty <= free.get(loc, 0)
    for rid, qty in used_receipt.items():
        assert qty <= open_receipts[rid].qty

    # Deterministic, independent of input order, and a fixed point under persist + rerun.
    assert run(s, locations) == plan
    shuffled = replace(
        s,
        demand=tuple(reversed(s.demand)),
        receipts=tuple(reversed(s.receipts)),
        on_hand=tuple(reversed(s.on_hand)),
    )
    assert run(shuffled, locations) == plan
    stored_lines, stored_pegs = to_stored(plan)
    assert diff_plan(stored_lines, stored_pegs, plan).is_empty

    # ATP is never negative and never decreases over time.
    for points in compute_atp(s, plan, locations, NOW, config).values():
        atps = [p.atp for p in points]
        assert all(a >= 0 for a in atps)
        assert atps == sorted(atps)


@pytest.mark.parametrize("seed", range(100))
def test_higher_rank_never_worse_off_from_lower_rank_demand(seed):
    """Removing the lowest-ranked line never changes anyone else's plan."""
    s, locations = _scenario(seed)
    plan = run(s, locations)
    if len(plan.lines) < 2:
        return
    last = plan.lines[-1].line_id
    without_last = replace(s, demand=tuple(d for d in s.demand if d.line_id != last))
    assert run(without_last, locations).lines == plan.lines[:-1]

