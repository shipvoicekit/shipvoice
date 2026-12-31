"""The worker side: seats, the Redis store, the lease and the scaler loop.

The Redis half runs when SHIPVOICE_TEST_REDIS is set, as in CI."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from typing import Any

import pytest

from shipvoice.autoscale import Policy, SeatLoad, threshold
from shipvoice.autoscale._store import STALE_S, Store
from shipvoice.autoscale._worker import Autoscaler, policy_from_env

REDIS = os.environ.get("SHIPVOICE_TEST_REDIS", "")
needs_redis = pytest.mark.skipif(not REDIS, reason="SHIPVOICE_TEST_REDIS is not set")


@dataclass
class _Job:
    id: str


@dataclass
class _Running:
    job: _Job


@dataclass
class FakeServer:
    """What the scaler reads off an AgentServer."""

    id: str = "AW_test"
    draining: bool = False
    active_jobs: list[_Running] = field(default_factory=list)

    def take(self, job_id: str) -> None:
        self.active_jobs.append(_Running(_Job(job_id)))


class Spawns:
    name = "fake"

    def __init__(self) -> None:
        self.ids: list[str] = []

    async def spawn(self, worker_id: str) -> None:
        self.ids.append(worker_id)


def test_seat_load_and_threshold() -> None:
    server: Any = FakeServer()
    load = SeatLoad(4)
    t = threshold(4)
    for n in range(3):
        server.take(f"j{n}")
    assert load(server) < t  # 3 of 4: a fourth call is accepted
    server.take("j3")
    assert load(server) >= t  # 4 of 4: the fifth is refused


def test_policy_from_env_and_arguments() -> None:
    env = {"SHIPVOICE_AUTOSCALE_SEATS": "3", "SHIPVOICE_AUTOSCALE_MIN_SPARE": "1"}
    p = policy_from_env(environ=env)
    assert (p.seats, p.min_spare, p.boot_s) == (3, 1, 15.0)
    assert policy_from_env(5, environ=env, min_spare=2).seats == 5


@pytest.fixture
async def store() -> Any:
    s = Store(REDIS, secrets.token_hex(4))
    yield s
    keys = await s.r.keys(s.p + "*")
    if keys:
        await s.r.delete(*keys)
    await s.close()


@needs_redis
async def test_the_lease_has_one_holder(store: Store) -> None:
    assert await store.lease("a", ttl_s=5)
    assert await store.lease("a", ttl_s=5)  # renewed
    assert not await store.lease("b", ttl_s=5)
    await store.release("a")
    assert await store.lease("b", ttl_s=5)


@needs_redis
async def test_fleet_drops_silent_workers_and_dead_boots(store: Store) -> None:
    p = Policy()
    a = Autoscaler(FakeServer(), p, store, Spawns(), "a")  # type: ignore[arg-type]
    await store.beat(a.me(100), now=100)
    await store.booting("b", now=100)
    assert {w.id for w in await store.fleet(4, 60, now=101)} == {"a", "b"}
    assert {w.id for w in await store.fleet(4, 60, now=100 + STALE_S + 1)} == {"b"}
    assert await store.fleet(4, 60, now=200) == []


@needs_redis
async def test_scaler_starts_the_minimum_then_holds(store: Store) -> None:
    spawns = Spawns()
    server = FakeServer()
    a = Autoscaler(server, Policy(), store, spawns, "a")  # type: ignore[arg-type]
    await a.tick(now=1000)
    assert a.leader
    assert len(spawns.ids) == 1  # a is one empty worker; the minimum is two
    await a.tick(now=1001)
    assert len(spawns.ids) == 1  # the booting one counts
    server.take("job1")
    await a.tick(now=1002)
    assert len(spawns.ids) == 2  # a took a call: one empty left, start another
    assert len(await store.arrivals(60, now=1002)) == 1


@needs_redis
async def test_only_the_lease_holder_scales(store: Store) -> None:
    spawns = Spawns()
    a = Autoscaler(FakeServer(), Policy(), store, spawns, "a")  # type: ignore[arg-type]
    b = Autoscaler(FakeServer(), Policy(), store, spawns, "b")  # type: ignore[arg-type]
    await a.tick(now=1000)
    await b.tick(now=1000)
    assert a.leader and not b.leader


@needs_redis
async def test_unregistered_worker_does_not_report(store: Store) -> None:
    a = Autoscaler(FakeServer(id="unregistered"), Policy(), store, Spawns(), "a")  # type: ignore[arg-type]
    await a.tick(now=1000)
    assert await store.fleet(4, 60, now=1000) == []


@needs_redis
async def test_asked_to_stop_only_when_empty(store: Store, monkeypatch: Any) -> None:
    stopped: list[str] = []
    server = FakeServer()
    server.take("job1")
    a = Autoscaler(server, Policy(), store, Spawns(), "a")  # type: ignore[arg-type]

    async def stop() -> None:
        stopped.append("a")
        a.stopping = True

    monkeypatch.setattr(a, "stop", stop)
    await store.ask_stop("a")
    await a.tick(now=1000)
    assert stopped == []  # a call is live
    server.active_jobs.clear()
    await a.tick(now=1001)
    assert stopped == ["a"]
