from app.engine import atp_on, compute_atp

from .builders import NJ, NOW, TODAY, TX, day, line, locs, receipt, run, snap


def _atp(s, locations):
    return compute_atp(s, run(s, locations), locations, NOW)


def test_time_phased_atp():
    # 10 on-hand today, 20 arriving day 5; a line of 15 takes all 10 on-hand plus 5 inbound.
    locations = locs(NJ)
    s = snap({NJ: 10}, [receipt(1, NJ, 20, 5)], [line(1, 15)])
    points = _atp(s, locations)[NJ]
    assert [(p.date, p.cumulative_supply, p.cumulative_allocated, p.atp) for p in points] == [
        (TODAY, 10, 10, 0),
        (day(5), 30, 15, 15),
    ]
    assert atp_on(points, day(-1)) == 0
    assert atp_on(points, TODAY) == 0
    assert atp_on(points, day(4)) == 0
    assert atp_on(points, day(5)) == 15
    assert atp_on(points, day(60)) == 15


def test_atp_with_no_demand_equals_supply():
    locations = locs(NJ, TX)
    s = snap({NJ: 4}, [receipt(1, TX, 6, 3)])
    atp = _atp(s, locations)
    assert atp_on(atp[NJ], TODAY) == 4
    assert atp_on(atp[TX], TODAY) == 0
    assert atp_on(atp[TX], day(3)) == 6


def test_atp_excludes_canceled_and_out_of_horizon_receipts():
    locations = locs(NJ)
    s = snap({}, [receipt(1, NJ, 5, 3, status="CANCELED"), receipt(2, NJ, 7, 120)])
    assert _atp(s, locations)[NJ] == ()


def test_atp_zero_when_fully_allocated_and_short():
    locations = locs(NJ)
    s = snap({NJ: 5}, demand=[line(1, 8)])
    points = _atp(s, locations)[NJ]
    assert atp_on(points, day(30)) == 0
