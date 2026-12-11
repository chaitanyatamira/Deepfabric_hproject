"""Plan diff: idempotent persistence (RULES 4.8) and the signals exceptions are built from."""
from dataclasses import replace

from app.engine import Priority, PromiseBasis, StoredLinePlan, diff_plan

from .builders import NJ, TODAY, day, line, locs, receipt, run, snap, to_stored


def _cycle(before, after, locations=None):
    """Persist the plan for `before`, then diff the plan for `after` against it."""
    locations = locations or locs(NJ)
    stored_lines, stored_pegs = to_stored(run(before, locations))
    return diff_plan(stored_lines, stored_pegs, run(after, locations))


def test_ec_a11_unchanged_snapshot_gives_empty_diff():
    s = snap({NJ: 5}, [receipt(1, NJ, 10, 4)], [line(1, 8), line(2, 4, confirmed_min=1)], lead_time=10)
    diff = _cycle(s, s)
    assert diff.is_empty
    assert diff.promise_changes == ()


def test_empty_diff_after_applying_any_diff():
    """Run -> persist -> run again is a fixed point, even after a change."""
    before = snap({NJ: 5}, [receipt(1, NJ, 10, 4)], [line(1, 8)])
    after = snap({NJ: 2}, [receipt(1, NJ, 10, 4)], [line(1, 8)])
    assert not _cycle(before, after).is_empty
    assert _cycle(after, after).is_empty


def test_qty_change_updates_in_place():
    before = snap({NJ: 10}, demand=[line(1, 4)])
    after = snap({NJ: 10}, demand=[line(1, 6)])
    diff = _cycle(before, after)
    assert [lp.line_id for lp in diff.line_updates] == [1]
    assert diff.pegs_to_insert == () and diff.pegs_to_delete == ()
    assert [(pid, p.qty) for pid, p in diff.pegs_to_update] == [(1000, 6)]
    assert diff.promise_changes == ()


def test_ec_a04_bumped_line_reports_slip():
    med = line(1, 5, priority=Priority.MED)
    high = line(2, 5, priority=Priority.HIGH, confirmed_min=60)
    r = receipt(1, NJ, 5, 7)
    diff = _cycle(snap({NJ: 5}, [r], [med]), snap({NJ: 5}, [r], [med, high]))
    (change,) = diff.promise_changes
    assert (change.line_id, change.old, change.new, change.slipped) == (1, TODAY, day(7), True)
    assert [p.line_id for p in diff.pegs_to_insert] == [2, 1]  # HIGH's on-hand peg, then MED's receipt peg
    assert len(diff.pegs_to_delete) == 1  # line 1's old on-hand peg


def test_earlier_promise_is_a_change_but_not_a_slip():
    before = snap({}, [receipt(1, NJ, 5, 9)], [line(1, 5)])
    after = snap({NJ: 5}, [receipt(1, NJ, 5, 9)], [line(1, 5)])
    (change,) = _cycle(before, after).promise_changes
    assert change.new == TODAY and not change.slipped


def test_becoming_unpromisable_is_a_slip():
    before = snap({}, [receipt(1, NJ, 5, 3)], [line(1, 5)])
    after = snap({}, [], [line(1, 5)])
    (change,) = _cycle(before, after).promise_changes
    assert change.new is None and change.slipped


def test_ec_r14_canceled_receipt_reported_as_dropped_dependency():
    r1, r2 = receipt(1, NJ, 5, 3), receipt(2, NJ, 5, 6)
    demand = [line(1, 5), line(2, 5, confirmed_min=1)]
    canceled = replace(r1, status="CANCELED")
    diff = _cycle(snap({}, [r1, r2], demand), snap({}, [canceled, r2], demand))
    # Line 1 loses R-001 and moves to R-002; line 2 loses R-002 and goes short.
    assert diff.dropped_receipt_pegs == ((1, 1), (2, 2))


def test_ec_a14_line_leaving_demand_is_cleared():
    before = snap({NJ: 5}, demand=[line(1, 3), line(2, 2, confirmed_min=1)])
    after = snap({NJ: 5}, demand=[line(1, 3), line(2, 0, confirmed_min=1)])  # line 2 fully released
    diff = _cycle(before, after)
    assert diff.lines_cleared == (2,)
    assert diff.pegs_to_delete == (1001,)


def test_blank_stored_line_is_not_cleared_again():
    diff = diff_plan([StoredLinePlan(line_id=9)], [], run(snap(), locs(NJ)))
    assert diff.is_empty


def test_new_line_inserts_without_promise_change():
    before = snap({NJ: 10}, demand=[line(1, 3)])
    after = snap({NJ: 10}, demand=[line(1, 3), line(2, 3, confirmed_min=1)])
    diff = _cycle(before, after)
    assert [lp.line_id for lp in diff.line_updates] == [2]
    assert [p.line_id for p in diff.pegs_to_insert] == [2]
    assert diff.promise_changes == ()


def test_stored_values_as_plain_strings_compare_equal():
    """Rows loaded from MySQL hold the basis as a str; that must not cause spurious updates."""
    s = snap({NJ: 5}, demand=[line(1, 5)])
    plan = run(s, locs(NJ))
    stored_lines, stored_pegs = to_stored(plan)
    as_str = [replace(sl, promise_basis=PromiseBasis(sl.promise_basis).value) for sl in stored_lines]
    assert diff_plan(as_str, stored_pegs, plan).is_empty
