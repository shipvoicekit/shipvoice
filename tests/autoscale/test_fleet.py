"""The scaling decision, on a fake clock."""

from __future__ import annotations

import pytest

from shipvoice.autoscale import Policy, Worker, arrival_rate, decide, need_seats

P = Policy(seats=4, min_spare=2, boot_s=15, min_uptime_s=120, idle_grace_s=60)


def up(
    wid: str, active: int = 0, *, started: float = 0, idle: float | None = 0
) -> Worker:
    return Worker(id=wid, seats=4, active=active, started_at=started, idle_since=idle)


def test_an_empty_fleet_starts_the_minimum() -> None:
    plan = decide([], P, rate=0, now=0)
    assert plan.spawn == 2
    assert plan.stop == []


def test_two_empty_workers_are_steady() -> None:
    plan = decide([up("a"), up("b")], P, rate=0, now=10)
    assert (plan.spawn, plan.stop) == (0, [])


def test_a_call_on_one_of_two_starts_another() -> None:
    # one of the two spares took a call: one empty left, the minimum is two
    plan = decide([up("a", 1, idle=None), up("b")], P, rate=0, now=10)
    assert plan.spawn == 1


def test_booting_workers_count_so_nothing_starts_twice() -> None:
    booting = Worker(id="c", seats=4, booting=True, started_at=9)
    plan = decide([up("a", 1, idle=None), up("b"), booting], P, rate=0, now=10)
    assert plan.spawn == 0


def test_arrivals_during_one_boot_need_more_than_the_minimum() -> None:
    # one call every 3 s for 15 s of boot = 5 seats; two empty workers hold 8, so steady,
    # but at one call a second it is 15 seats: 4 workers' worth
    assert need_seats(1 / 3, P) == 8
    assert need_seats(1.0, P) == 15
    plan = decide([up("a"), up("b")], P, rate=1.0, now=10)
    assert plan.spawn == 2  # 8 free + 8 = 16 >= 15


def test_full_workers_hold_no_free_seat() -> None:
    plan = decide([up("a", 4, idle=None), up("b", 4, idle=None)], P, rate=0, now=10)
    assert plan.spawn == 2


def test_draining_workers_do_not_count() -> None:
    gone = Worker(id="a", seats=4, draining=True)
    plan = decide([gone, up("b")], P, rate=0, now=10)
    assert plan.spawn == 1


def test_max_workers_caps_the_start() -> None:
    small = Policy(seats=4, min_spare=2, max_workers=3)
    full = [up(w, 4, idle=None) for w in "abc"]
    assert decide(full, small, rate=0, now=0).spawn == 0
    assert decide(full[:2], small, rate=0, now=0).spawn == 1


def test_an_extra_empty_worker_stops_after_uptime_and_grace() -> None:
    three = [
        up("a", started=0, idle=100),
        up("b", started=0, idle=50),
        up("c", 2, idle=None),
    ]
    # c has calls; a and b are empty, which is the minimum: nothing to stop
    assert decide(three, P, rate=0, now=500).stop == []
    four = [*three, up("d", started=0, idle=10)]
    plan = decide(four, P, rate=0, now=500)
    assert plan.stop == ["d"]  # empty the longest


def test_never_stops_a_worker_with_a_call() -> None:
    busy = [up(w, 1, idle=None) for w in "abcdef"]
    assert decide([*busy, up("x"), up("y")], P, rate=0, now=1000).stop == []


def test_waits_out_the_grace_and_the_uptime() -> None:
    four = [up("a"), up("b"), up("c"), up("d", started=900, idle=900)]
    assert decide(four, P, rate=0, now=950).stop == ["a", "b"]  # d is too young
    fresh_idle = [up("a", idle=990), up("b", idle=990), up("c", idle=990)]
    assert decide(fresh_idle, P, rate=0, now=1000).stop == []


def test_keeps_seats_for_the_arrival_rate_when_stopping() -> None:
    four = [up(w) for w in "abcd"]
    # 1 call/s x 15 s boot = 15 seats: all four empty workers (16 seats) stay
    assert decide(four, P, rate=1.0, now=1000).stop == []
    assert decide(four, P, rate=0.0, now=1000).stop == ["a", "b"]


def test_arrival_rate_counts_the_window() -> None:
    assert arrival_rate([1, 2, 3, 59, 61], now=61, window_s=60) == pytest.approx(4 / 60)


def test_policy_refuses_zero_spares() -> None:
    with pytest.raises(ValueError):
        Policy(min_spare=0)


# retiring a worker before the host's run limit (Modal: 24 h)
H = 3600.0
OLD = Policy(
    seats=4,
    min_spare=2,
    boot_s=15,
    min_uptime_s=120,
    idle_grace_s=60,
    max_uptime_s=20 * H,
)


def test_an_old_worker_gets_a_replacement_first() -> None:
    # a is past 20 h with a call; without its seats only one empty worker is left
    fleet = [
        up("a", 2, started=0, idle=None),
        up("b", started=10 * H),
        up("c", started=10 * H),
    ]
    plan = decide(fleet, OLD, rate=0, now=20 * H + 1)
    assert plan.spawn == 0  # b and c are still two empty workers
    assert plan.retire == ["a"]


def test_the_replacement_starts_before_the_old_worker_drains() -> None:
    fleet = [
        up("a", started=0),
        up("b", 1, started=10 * H, idle=None),
        up("c", started=10 * H),
    ]
    now = 20 * H + 1
    plan = decide(fleet, OLD, rate=0, now=now)
    assert (plan.spawn, plan.retire) == (1, [])  # a's seats no longer count
    assert "replacing a" in plan.reason
    booting = Worker(id="d", seats=4, booting=True, started_at=now)
    assert (
        decide([*fleet, booting], OLD, rate=0, now=now + 1).retire == []
    )  # d not ready
    ready = up("d", started=now)
    assert decide([*fleet, ready], OLD, rate=0, now=now + 20).retire == ["a"]


def test_old_workers_retire_one_at_a_time() -> None:
    now = 20 * H + 1
    draining = Worker(id="a", seats=4, active=1, draining=True, started_at=0)
    fleet = [
        draining,
        up("b", started=1),
        up("c", started=10 * H),
        up("d", started=10 * H),
    ]
    assert decide(fleet, OLD, rate=0, now=now).retire == []  # a is still draining
    plan = decide(fleet[1:], OLD, rate=0, now=now)
    assert plan.retire == ["b"]


def test_a_replacement_may_run_one_over_max_workers() -> None:
    small = Policy(
        seats=4, min_spare=2, max_workers=2, min_uptime_s=120, max_uptime_s=20 * H
    )
    fleet = [up("a", started=0), up("b", started=10 * H)]
    plan = decide(fleet, small, rate=0, now=20 * H + 1)
    assert plan.spawn == 1


def test_max_uptime_must_exceed_min_uptime() -> None:
    with pytest.raises(ValueError):
        Policy(min_uptime_s=120, max_uptime_s=60)
