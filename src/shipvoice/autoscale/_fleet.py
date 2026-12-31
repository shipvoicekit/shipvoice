"""The scaling decision: how many workers to start and which empty ones to stop.

A pure function of what the workers report, so it is tested with a fake clock. The rule:

- keep at least ``min_spare`` empty workers (no call, not draining; booting ones count), and
- keep ``free seats >= arrival rate x boot time``, since a new worker takes no call until it
  registers, so the spare must hold every call that arrives during one boot.

A worker is stopped only when it has no call, has run ``min_uptime_s`` and has been empty
``idle_grace_s``, and only while the rule still holds without it.

A worker up ``max_uptime_s`` is retired, one at a time: its seats stop counting, so the rule
starts a replacement first; once the rule holds without it, counting registered workers
only, it is asked to drain (take no new
call, finish the live ones, exit). Hosts cap how long one run lasts (Modal: 24 hours).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Worker:
    """One worker as it last reported. ``booting``: started, not registered with LiveKit."""

    id: str
    seats: int
    active: int = 0
    booting: bool = False
    draining: bool = False
    started_at: float = 0.0
    idle_since: float | None = None

    @property
    def free(self) -> int:
        return 0 if self.draining else max(self.seats - self.active, 0)

    @property
    def empty(self) -> bool:
        return not self.draining and self.active == 0


@dataclass(frozen=True)
class Policy:
    """``seats``: calls one worker takes. ``boot_s``: start to registered, measured."""

    seats: int = 4
    min_spare: int = 2
    boot_s: float = 15.0
    max_workers: int = 20
    min_uptime_s: float = 120.0
    idle_grace_s: float = 60.0
    rate_window_s: float = 60.0
    max_uptime_s: float = 20 * 3600.0

    def __post_init__(self) -> None:
        if self.seats < 1:
            raise ValueError("seats must be at least 1")
        if self.min_spare < 1:
            raise ValueError("min_spare must be at least 1, or calls wait for a boot")
        if self.max_workers < self.min_spare:
            raise ValueError("max_workers must be at least min_spare")
        if self.max_uptime_s <= self.min_uptime_s:
            raise ValueError("max_uptime_s must be more than min_uptime_s")


@dataclass(frozen=True)
class Plan:
    spawn: int = 0
    stop: list[str] = field(default_factory=list)
    retire: list[str] = field(default_factory=list)
    need_seats: int = 0
    free_seats: int = 0
    reason: str = ""


def arrival_rate(arrivals: Iterable[float], now: float, window_s: float) -> float:
    """Calls per second over the last ``window_s`` seconds."""
    recent = sum(1 for t in arrivals if now - window_s < t <= now)
    return recent / window_s


def need_seats(rate: float, policy: Policy) -> int:
    """Free seats to keep: the calls one boot's worth of arrivals brings, at least the
    seats of ``min_spare`` empty workers."""
    return max(math.ceil(rate * policy.boot_s), policy.min_spare * policy.seats)


def decide(workers: Sequence[Worker], policy: Policy, rate: float, now: float) -> Plan:
    """What to do now, given every worker (booting ones included) and the arrival rate."""
    live = [w for w in workers if not w.draining]
    old = _to_retire(workers, live, policy, now)
    counted = [w for w in live if w is not old]
    free = sum(w.free for w in counted)
    empty = sum(1 for w in counted if w.empty)
    need = need_seats(rate, policy)

    # a worker being replaced does not use up room: the fleet may run one over for a while
    room = policy.max_workers - len(counted)
    short_seats = max(need - free, 0)
    spawn = max(
        math.ceil(short_seats / policy.seats),
        policy.min_spare - empty,
        0,
    )
    if spawn:
        spawn = min(spawn, max(room, 0))
        if short_seats:
            why = f"free {free} < need {need}"
        else:
            why = f"empty {empty} < {policy.min_spare}"
        if old is not None:
            why += f", replacing {old.id}"
        return Plan(spawn=spawn, need_seats=need, free_seats=free, reason=why)
    if old is not None and _holds_registered(counted, need, policy):
        return Plan(
            retire=[old.id],
            need_seats=need,
            free_seats=free,
            reason=f"{old.id} up {policy.max_uptime_s:.0f} s",
        )

    # stop the longest-empty workers while the rule holds without them
    stoppable = sorted(
        (
            w
            for w in live
            if w.empty
            and not w.booting
            and now - w.started_at >= policy.min_uptime_s
            and w.idle_since is not None
            and now - w.idle_since >= policy.idle_grace_s
        ),
        key=lambda w: (w.idle_since, w.id),
    )
    stop: list[str] = []
    for w in stoppable:
        if empty - 1 < policy.min_spare or free - w.seats < need:
            break
        stop.append(w.id)
        empty -= 1
        free -= w.seats
    reason = f"{len(stop)} extra empty" if stop else "steady"
    return Plan(stop=stop, need_seats=need, free_seats=free, reason=reason)


def _holds_registered(workers: Sequence[Worker], need: int, policy: Policy) -> bool:
    """The rule met by registered workers alone: a replacement still booting takes no call,
    so the old worker keeps taking calls until it is up."""
    ready = [w for w in workers if not w.booting]
    free = sum(w.free for w in ready)
    return free >= need and sum(1 for w in ready if w.empty) >= policy.min_spare


def _to_retire(
    workers: Sequence[Worker], live: Sequence[Worker], policy: Policy, now: float
) -> Worker | None:
    """The oldest registered worker past ``max_uptime_s``, unless one is already draining:
    retiring one at a time keeps the fleet from losing several workers' seats at once."""
    if any(w.draining and not w.booting for w in workers):
        return None
    old = [
        w for w in live if not w.booting and now - w.started_at >= policy.max_uptime_s
    ]
    return min(old, key=lambda w: (w.started_at, w.id), default=None)
