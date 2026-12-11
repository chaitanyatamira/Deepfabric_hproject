"""Allocation engine unit tests. EC-xx ids refer to RULES.md section 12."""
from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from app.engine import EngineConfig, Location, OnHandSupply, Priority, PromiseBasis, SourceType

from .builders import CA, NJ, NOW, TODAY, TX, day, line, locs, receipt, run, snap


# --------------------------------------------------------------------------- ranking


class TestRanking:
    def test_ec_a01_earlier_confirmation_wins_last_units(self):
        plan = run(snap({NJ: 5}, demand=[line(1, 5, confirmed_min=0), line(2, 5, confirmed_min=1)]), locs(NJ))
        assert plan.line(1).allocated_qty == 5
        assert plan.line(2).allocated_qty == 0
        assert plan.line(2).short_qty == 5
        assert plan.line(2).promise_basis is PromiseBasis.UNPROMISABLE

    def test_ec_a02_identical_confirmation_broken_by_order_number(self):
        plan = run(
            snap({NJ: 5}, demand=[line(1, 5, order_number="A-200"), line(2, 5, order_number="A-100")]),
            locs(NJ),
        )
        assert plan.line(2).allocated_qty == 5  # A-100 sorts first
        assert plan.line(1).short_qty == 5

    def test_line_no_breaks_tie_within_one_order(self):
        demand = [line(11, 5, order_id=7, line_no=2), line(10, 5, order_id=7, line_no=1)]
        plan = run(snap({NJ: 5}, demand=demand), locs(NJ))
        assert plan.line(10).allocated_qty == 5
        assert plan.line(11).allocated_qty == 0

    def test_ec_a04_priority_beats_earlier_confirmation(self):
        demand = [
            line(1, 5, priority=Priority.MED, confirmed_min=0),
            line(2, 5, priority=Priority.HIGH, confirmed_min=60),
        ]
        plan = run(snap({NJ: 5}, [receipt(1, NJ, 5, 7)], demand), locs(NJ))
        assert plan.line(2).allocated_qty == 5
        assert plan.line(2).promised_date == TODAY
        assert plan.line(1).pegged_qty == 5
        assert plan.line(1).promised_date == day(7)

    def test_priority_order_low_med_high(self):
        demand = [
            line(1, 1, priority=Priority.LOW),
            line(2, 1, priority=Priority.MED),
            line(3, 1, priority=Priority.HIGH),
        ]
        plan = run(snap({NJ: 3}, demand=demand), locs(NJ))
        assert [lp.line_id for lp in plan.lines] == [3, 2, 1]

    def test_ec_a03_result_independent_of_input_order(self):
        """Commit order cannot matter: the engine only sees the final snapshot."""
        demand = [
            line(1, 4, priority=Priority.LOW),
            line(2, 6, priority=Priority.HIGH, confirmed_min=30),
            line(3, 3, confirmed_min=10),
            line(4, 5, confirmed_min=10, order_number="SO-0000"),
        ]
        receipts = [receipt(1, NJ, 4, 3), receipt(2, TX, 6, 2), receipt(3, NJ, 2, 3, number="R-000")]
        base = run(snap({NJ: 5, TX: 2}, receipts, demand), locs(NJ, TX))
        reversed_on_hand = (OnHandSupply(TX, 2), OnHandSupply(NJ, 5))
        for d_perm in itertools.permutations(demand):
            for r_perm in itertools.permutations(receipts):
                s = replace(snap(None, r_perm, d_perm), on_hand=reversed_on_hand)
                assert run(s, locs(NJ, TX)) == base


# --------------------------------------------------------------------------- supply ordering


class TestSupplyOrdering:
    def test_ec_a08_on_hand_before_receipt_on_same_day(self):
        plan = run(snap({NJ: 3}, [receipt(1, NJ, 3, 0)], [line(1, 3)]), locs(NJ))
        lp = plan.line(1)
        assert lp.allocated_qty == 3 and lp.pegged_qty == 0
        assert lp.promise_basis is PromiseBasis.ON_HAND

    def test_ec_a09_same_day_receipts_by_receipt_number(self):
        receipts = [receipt(1, NJ, 5, 4, number="R-2"), receipt(2, NJ, 5, 4, number="R-1")]
        plan = run(snap({}, receipts, [line(1, 5)]), locs(NJ))
        assert [p.receipt_id for p in plan.line(1).pegs] == [2]

    def test_earlier_receipt_consumed_first_regardless_of_number(self):
        receipts = [receipt(1, NJ, 5, 9, number="R-1"), receipt(2, NJ, 5, 2, number="R-9")]
        plan = run(snap({}, receipts, [line(1, 5)]), locs(NJ))
        assert plan.line(1).pegs[0].receipt_id == 2
        assert plan.line(1).promised_date == day(2)

    def test_line_spans_on_hand_and_several_receipts(self):
        receipts = [receipt(1, NJ, 4, 2), receipt(2, NJ, 4, 6)]
        plan = run(snap({NJ: 3}, receipts, [line(1, 10)]), locs(NJ))
        lp = plan.line(1)
        assert [(p.source_type, p.receipt_id, p.qty) for p in lp.pegs] == [
            (SourceType.ON_HAND, None, 3),
            (SourceType.RECEIPT, 1, 4),
            (SourceType.RECEIPT, 2, 3),
        ]
        assert (lp.allocated_qty, lp.pegged_qty, lp.short_qty) == (3, 7, 0)
        assert lp.backordered_qty == 7
        assert lp.promised_date == day(6)

    @pytest.mark.parametrize("offset,included", [(90, True), (91, False)])
    def test_ec_a10_horizon_boundary(self, offset, included):
        plan = run(snap({}, [receipt(1, NJ, 5, offset)], [line(1, 5)]), locs(NJ))
        assert (plan.line(1).pegged_qty == 5) is included

    def test_horizon_is_configurable(self):
        plan = run(snap({}, [receipt(1, NJ, 5, 10)], [line(1, 5)]), locs(NJ), config=EngineConfig(horizon_days=7))
        assert plan.line(1).short_qty == 5

    @pytest.mark.parametrize("status,counts", [
        ("PLANNED", True), ("IN_TRANSIT", True), ("RECEIVED", False), ("CANCELED", False),
    ])
    def test_only_open_receipts_are_supply(self, status, counts):
        plan = run(snap({}, [receipt(1, NJ, 5, 3, status=status)], [line(1, 5)]), locs(NJ))
        assert (plan.line(1).pegged_qty == 5) is counts

    def test_ec_a05_engine_only_sees_free_on_hand(self):
        """free_qty is on_hand - hard_reserved; released units are invisible to the engine."""
        plan = run(snap({NJ: 0}, [receipt(1, NJ, 5, 4)], [line(1, 5, priority=Priority.HIGH)]), locs(NJ))
        assert plan.line(1).allocated_qty == 0
        assert plan.line(1).pegged_qty == 5

    def test_supply_never_double_used_across_lines(self):
        plan = run(snap({NJ: 4}, [receipt(1, NJ, 4, 3)], [line(1, 3), line(2, 3, confirmed_min=1), line(3, 3, confirmed_min=2)]),
                   locs(NJ))
        assert sum(p.qty for p in plan.pegs if p.source_type is SourceType.ON_HAND) == 4
        assert sum(p.qty for p in plan.pegs if p.receipt_id == 1) == 4
        assert plan.line(3).short_qty == 1


# --------------------------------------------------------------------------- location choice


class TestLocationChoice:
    def test_earliest_full_cover_wins(self):
        plan = run(snap({TX: 10}, [receipt(1, NJ, 10, 5)], [line(1, 10)]), locs(NJ, TX))
        assert plan.line(1).planned_location_id == TX

    def test_date_tie_prefers_more_on_hand(self):
        # Both cover today. NJ uses 10 on-hand; CA uses 5 on-hand + a receipt arriving today.
        # CA has the lower code, so this only passes if on-hand outranks code.
        plan = run(snap({NJ: 10, CA: 5}, [receipt(1, CA, 5, 0)], [line(1, 10)]), locs(NJ, CA))
        assert plan.line(1).planned_location_id == NJ

    def test_full_tie_broken_by_location_code(self):
        plan = run(snap({NJ: 10, CA: 10}, demand=[line(1, 10)]), locs(NJ, CA))
        assert plan.line(1).planned_location_id == CA  # "CA-01" < "NJ-01"

    def test_ec_a06_never_split_across_locations(self):
        plan = run(snap({NJ: 30, TX: 30}, demand=[line(1, 50)]), locs(NJ, TX))
        lp = plan.line(1)
        assert lp.planned_location_id == NJ  # equal cover and date, "NJ-01" < "TX-01"
        assert (lp.allocated_qty, lp.short_qty) == (30, 20)
        assert {p.location_id for p in lp.pegs} == {NJ}

    def test_partial_cover_prefers_greatest_coverage(self):
        plan = run(snap({NJ: 10, TX: 30}, demand=[line(1, 50)]), locs(NJ, TX))
        assert plan.line(1).planned_location_id == TX
        assert plan.line(1).allocated_qty == 30

    def test_partial_cover_tie_prefers_earlier_date(self):
        # Equal coverage; NJ covers today, CA (lower code) only on day 5.
        plan = run(snap({NJ: 10}, [receipt(1, CA, 10, 5)], [line(1, 50)]), locs(NJ, CA))
        assert plan.line(1).planned_location_id == NJ

    def test_ec_a07_preferred_location_is_hard_even_when_empty(self):
        plan = run(snap({TX: 100}, [receipt(1, NJ, 5, 8)], [line(1, 10, pref=NJ)]), locs(NJ, TX))
        lp = plan.line(1)
        assert lp.planned_location_id == NJ
        assert (lp.allocated_qty, lp.pegged_qty, lp.short_qty) == (0, 5, 5)

    @pytest.mark.parametrize("kwargs,expected", [
        (dict(pref=TX, order_pref=NJ, customer_pref=NJ), TX),
        (dict(order_pref=TX, customer_pref=NJ), TX),
        (dict(customer_pref=TX), TX),
        ({}, NJ),
    ])
    def test_preference_precedence_line_order_customer(self, kwargs, expected):
        plan = run(snap({NJ: 10, TX: 10}, demand=[line(1, 5, **kwargs)]), locs(NJ, TX))
        assert plan.line(1).planned_location_id == expected

    def test_inactive_location_skipped_unless_preferred(self):
        inactive_nj = Location(NJ, "NJ-01", "America/New_York", is_active=False)
        locations = locs(TX, nj=inactive_nj)
        plan = run(snap({NJ: 10, TX: 1}, demand=[line(1, 5), line(2, 5, pref=NJ, confirmed_min=1)]), locations)
        assert plan.line(1).planned_location_id == TX
        assert plan.line(2).planned_location_id == NJ
        assert plan.line(2).allocated_qty == 5

    def test_no_supply_anywhere_picks_lowest_code(self):
        plan = run(snap({}, demand=[line(1, 5)], lead_time=10), locs(NJ, TX))
        assert plan.line(1).planned_location_id == NJ
        assert plan.line(1).short_qty == 5

    def test_no_active_locations_at_all(self):
        locations = {NJ: Location(NJ, "NJ-01", is_active=False)}
        plan = run(snap({NJ: 5}, demand=[line(1, 5)]), locations)
        lp = plan.line(1)
        assert lp.planned_location_id is None
        assert lp.short_qty == 5
        assert lp.promise_basis is PromiseBasis.UNPROMISABLE


# --------------------------------------------------------------------------- promise & reason


class TestPromise:
    def test_on_hand_promise_today(self):
        lp = run(snap({NJ: 5}, demand=[line(1, 5)]), locs(NJ)).line(1)
        assert lp.promised_date == TODAY
        assert lp.promise_reason == "Ready from on-hand at NJ-01"

    def test_handling_days_added(self):
        nj = Location(NJ, "NJ-01", "America/New_York", handling_days=2)
        lp = run(snap({NJ: 5}, demand=[line(1, 5)]), {NJ: nj}).line(1)
        assert lp.promised_date == day(2)
        assert lp.promise_reason == "Ready from on-hand at NJ-01; +2 handling days"

    def test_inbound_reason_names_the_receipt(self):
        lp = run(snap({}, [receipt(4, NJ, 5, 4, number="R-104")], [line(1, 5)]), locs(NJ)).line(1)
        assert lp.promise_basis is PromiseBasis.INBOUND
        assert lp.promise_reason == "Waiting for inbound R-104 (IN_TRANSIT) arriving 2026-12-14 at NJ-01"

    def test_reason_names_the_latest_receipt(self):
        receipts = [receipt(1, NJ, 3, 3, number="R-1"), receipt(2, NJ, 3, 8, number="R-2", status="PLANNED")]
        lp = run(snap({}, receipts, [line(1, 6)]), locs(NJ)).line(1)
        assert lp.promised_date == day(8)
        assert "R-2 (PLANNED)" in lp.promise_reason

    def test_overdue_receipt_treated_as_today(self):
        lp = run(snap({}, [receipt(1, NJ, 5, -3, number="R-9")], [line(1, 5)]), locs(NJ)).line(1)
        assert lp.promised_date == TODAY
        assert lp.pegs[0].available_date == TODAY
        assert lp.promise_reason == (
            "Waiting for inbound R-9 (IN_TRANSIT), overdue since 2026-12-07, assumed available 2026-12-10 at NJ-01"
        )

    def test_short_with_lead_time_is_estimated(self):
        lp = run(snap({NJ: 2}, demand=[line(1, 20)], lead_time=14), locs(NJ)).line(1)
        assert lp.promise_basis is PromiseBasis.ESTIMATED_LEAD_TIME
        assert lp.promised_date == day(14)
        assert lp.promise_reason == "18 units have no supply; estimated from 14-day lead time (2 covered at NJ-01)"

    def test_estimate_never_earlier_than_covered_pegs(self):
        lp = run(snap({}, [receipt(1, NJ, 5, 30)], [line(1, 10)], lead_time=14), locs(NJ)).line(1)
        assert lp.promised_date == day(30)

    def test_short_without_lead_time_is_unpromisable(self):
        lp = run(snap({NJ: 2}, demand=[line(1, 20)]), locs(NJ)).line(1)
        assert lp.promised_date is None
        assert lp.promise_basis is PromiseBasis.UNPROMISABLE
        assert lp.promise_reason == "18 units have no supply and SKU has no lead time; cannot promise"


# --------------------------------------------------------------------------- time zones


class TestTimeZones:
    LATE_UTC = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)  # still Dec 9 in New York

    def test_today_is_per_location(self):
        locations = {NJ: Location(NJ, "NJ-01", "America/New_York"), TX: Location(TX, "TX-01", "UTC")}
        plan = run(snap({NJ: 1, TX: 1}, demand=[line(1, 1, pref=NJ), line(2, 1, pref=TX)]), locations, now=self.LATE_UTC)
        assert plan.line(1).promised_date == date(2026, 12, 9)
        assert plan.line(2).promised_date == date(2026, 12, 10)

    @pytest.mark.parametrize("default_tz,expected", [("UTC", date(2026, 12, 10)), ("America/New_York", date(2026, 12, 9))])
    def test_ec_a15_missing_timezone_uses_default(self, default_tz, expected):
        plan = run(snap({NJ: 1}, demand=[line(1, 1)]), {NJ: Location(NJ, "NJ-01", None)},
                   now=self.LATE_UTC, config=EngineConfig(default_tz=default_tz))
        assert plan.line(1).promised_date == expected

    @pytest.mark.parametrize("tz,expected", [("America/New_York", date(2026, 12, 14)), ("Asia/Tokyo", date(2026, 12, 15))])
    def test_ec_a16_receipt_date_is_local(self, tz, expected):
        arrives = datetime(2026, 12, 14, 23, 30, tzinfo=UTC)
        plan = run(snap({}, [receipt(1, NJ, 5, arrives)], [line(1, 5)]), {NJ: Location(NJ, "NJ-01", tz)})
        assert plan.line(1).pegs[0].available_date == expected


# --------------------------------------------------------------------------- misc behavior


class TestMisc:
    def test_ec_a14_zero_open_qty_is_skipped(self):
        plan = run(snap({NJ: 5}, demand=[line(1, 0), line(2, 5, confirmed_min=1)]), locs(NJ))
        assert [lp.line_id for lp in plan.lines] == [2]
        assert plan.line(2).allocated_qty == 5

    def test_ec_a11_rerun_is_identical(self):
        s = snap({NJ: 5, TX: 3}, [receipt(1, NJ, 4, 3), receipt(2, TX, 9, 6)],
                 [line(1, 6), line(2, 4, priority=Priority.HIGH), line(3, 9, confirmed_min=5)], lead_time=21)
        assert run(s) == run(s)

    def test_empty_snapshot(self):
        assert run(snap()).lines == ()

    def test_input_snapshot_not_mutated(self):
        s = snap({NJ: 5}, [receipt(1, NJ, 5, 2)], [line(1, 8)])
        before = repr(s)
        run(s)
        assert repr(s) == before


class TestValidation:
    @pytest.mark.parametrize("bad", [
        snap({NJ: -1}),
        snap({99: 5}),
        snap(demand=[line(1, -1)]),
        snap(demand=[line(1, 1), line(1, 2)]),
        snap(demand=[line(1, 1, pref=99)]),
        snap(receipts=[receipt(1, NJ, 0, 2)]),
        snap(receipts=[receipt(1, NJ, 5, 2), receipt(1, NJ, 5, 3)]),
        snap(receipts=[receipt(1, NJ, 5, datetime(2026, 12, 12, 12, 0))]),  # naive datetime
    ])
    def test_rejects_invalid_snapshot(self, bad):
        with pytest.raises(ValueError):
            run(bad, locs(NJ))

    def test_rejects_naive_now(self):
        with pytest.raises(ValueError):
            run(snap(), now=datetime(2026, 12, 10, 12, 0))

    def test_rejects_duplicate_location_codes(self):
        with pytest.raises(ValueError):
            run(snap(), {NJ: Location(NJ, "X"), TX: Location(TX, "X")})
