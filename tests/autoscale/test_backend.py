"""The backend: its store (SQLite always, Postgres when SHIPVOICE_TEST_POSTGRES is set),
its loop and its routes."""

from __future__ import annotations

import itertools
import os
import secrets
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shipvoice.autoscale import Autoscale, Policy, _server
from shipvoice.autoscale._store import STALE_S, PostgresStore, SQLiteStore, Store

POSTGRES = os.environ.get("SHIPVOICE_TEST_POSTGRES", "")
P = Policy(seats=4, min_spare=2, boot_s=15, min_uptime_s=0, idle_grace_s=0)
AUTH = {"Authorization": "Bearer tok"}


class Spawns:
    name = "fake"

    def __init__(self, fail: bool = False) -> None:
        self.ids: list[str] = []
        self.fail = fail

    async def spawn(self, worker_id: str) -> None:
        if self.fail:
            raise RuntimeError("no capacity")
        self.ids.append(worker_id)


def ids() -> Any:
    n = itertools.count()
    return lambda: f"w{next(n)}"


class Clock:
    """Moves the store's clock by hand."""

    def __init__(self, store: Store) -> None:
        self.at = 1000.0
        original = store.tx

        def tx() -> Any:
            ctx = original()

            class Wrapped:
                async def __aenter__(_self) -> Any:
                    t = await ctx.__aenter__()
                    t.now = self.at
                    return t

                async def __aexit__(_self, *exc: Any) -> Any:
                    return await ctx.__aexit__(*exc)

            return Wrapped()

        store.tx = tx  # type: ignore[method-assign]


@pytest.fixture(params=["sqlite", "postgres"])
async def store(request: Any, tmp_path: Path) -> Any:
    if request.param == "postgres":
        if not POSTGRES:
            pytest.skip("SHIPVOICE_TEST_POSTGRES is not set")
        s: Store = PostgresStore(f"t{secrets.token_hex(4)}", POSTGRES)
    else:
        s = SQLiteStore("front-desk", tmp_path / "a.db")
    await s.open()
    yield s
    await s.aclose()


async def test_an_empty_fleet_starts_the_minimum_once(store: Store) -> None:
    Clock(store)
    first = await store.step(P, ids())
    assert first.start == ["w0", "w1"]
    again = await store.step(P, ids())
    assert again.start == []  # the booting rows count


async def test_a_call_starts_another_and_counts_an_arrival(store: Store) -> None:
    clock = Clock(store)
    new = ids()
    await store.step(P, new)
    await store.beat("w0", seats=4, active=0, draining=False)
    await store.beat("w1", seats=4, active=1, draining=False, jobs=["job1"])
    step = await store.step(P, new)
    assert step.start == ["w2"]
    assert step.rate == pytest.approx(1 / 60)
    clock.at += 1
    await store.beat("w1", seats=4, active=1, draining=False, jobs=[])
    assert (await store.step(P, new)).start == []


async def test_a_front_door_counts_callers_but_is_no_worker(store: Store) -> None:
    Clock(store)
    new = ids()
    await store.step(P, new)
    jobs = [f"j{n}" for n in range(60)]
    order = await store.beat("door", seats=0, active=0, draining=False, jobs=jobs)
    assert order == ""
    assert [w.id for w in await store.workers()] == ["w0", "w1"]
    # one a second for the last minute: 15 seats for one boot, 8 are on their way
    assert len((await store.step(P, new)).start) == 2


async def test_silent_workers_and_dead_boots_are_dropped(store: Store) -> None:
    clock = Clock(store)
    await store.step(P, ids())
    await store.beat("w0", seats=4, active=0, draining=False)
    clock.at += STALE_S + 1
    left = {w.id for w in await store.workers()}
    assert left == {"w0", "w1"}
    step = await store.step(P, ids())
    # w0 went silent; w1 is still within its boot time: one new worker
    assert {w.id for w in step.workers} == {"w1"}
    assert len(step.start) == 1
    clock.at += 200
    assert all(w.id != "w1" for w in (await store.step(P, ids())).workers)


async def test_stop_is_asked_and_answered_only_without_a_call(store: Store) -> None:
    clock = Clock(store)
    for w in ("a", "b", "c"):
        await store.beat(w, seats=4, active=0, draining=False)
    clock.at += 1
    step = await store.step(P, ids())
    assert step.plan.stop == ["a"]  # three empty, the minimum is two
    assert await store.beat("a", seats=4, active=0, draining=False)
    # c asked too? No: only a. And a worker with a call is never told to stop.
    assert not await store.beat("b", seats=4, active=0, draining=False)


async def test_a_busy_worker_is_not_told_to_stop(store: Store) -> None:
    Clock(store)
    for w in ("a", "b", "c"):
        await store.beat(w, seats=4, active=0, draining=False)
    await store.step(P, ids())
    assert not await store.beat("a", seats=4, active=1, draining=False)


async def test_a_call_after_the_stop_cancels_it(store: Store) -> None:
    clock = Clock(store)
    for w in ("a", "b", "c"):
        await store.beat(w, seats=4, active=0, draining=False)
    clock.at += 1
    assert (await store.step(P, ids())).plan.stop == ["a"]
    # a took a call before its next report: it keeps going after that call too
    assert not await store.beat("a", seats=4, active=1, draining=False)
    clock.at += 1
    assert not await store.beat("a", seats=4, active=0, draining=False)


async def test_an_old_worker_is_retired_with_its_calls(store: Store) -> None:
    clock = Clock(store)
    old = Policy(seats=4, min_spare=2, boot_s=15, min_uptime_s=120, max_uptime_s=1000)
    await store.beat("a", seats=4, active=2, draining=False)
    clock.at += 500
    for w in ("b", "c"):
        await store.beat(w, seats=4, active=0, draining=False)
    clock.at += 501
    for w, calls in (("a", 2), ("b", 0), ("c", 0)):
        await store.beat(w, seats=4, active=calls, draining=False)
    step = await store.step(old, ids())
    assert step.plan.retire == ["a"]
    assert await store.beat("a", seats=4, active=2, draining=False) == "retire"
    again = await store.step(old, ids())
    assert again.plan.retire == [] and again.start == []  # one at a time, a is draining


async def test_a_lost_database_keeps_the_workers_age(tmp_path: Path) -> None:
    old = Policy(
        seats=4, min_spare=2, boot_s=15, min_uptime_s=120, max_uptime_s=20 * 3600
    )
    h = 3600.0
    # the database is lost at 19 h: a fresh one, and the workers report their own age
    fresh = SQLiteStore("front-desk", tmp_path / "new.db")
    await fresh.open()
    clock = Clock(fresh)
    beats = (("a", 2, 19 * h), ("b", 0, 1 * h), ("c", 0, 1 * h))
    for w, calls, age in beats:
        await fresh.beat(w, seats=4, active=calls, draining=False, uptime=age)
    assert (await fresh.step(old, ids())).plan.retire == []
    clock.at += h
    for w, calls, age in beats:
        await fresh.beat(w, seats=4, active=calls, draining=False, uptime=age + h)
    assert (await fresh.step(old, ids())).plan.retire == ["a"]
    await fresh.aclose()


def client(tmp_path: Path, spawns: Spawns) -> tuple[TestClient, Autoscale]:
    scaler = Autoscale(
        "front-desk", policy=P, provider=spawns, db=f"sqlite:///{tmp_path / 'b.db'}"
    )
    app = FastAPI()
    app.include_router(scaler.router(token="tok"), prefix="/autoscale")
    return TestClient(app, base_url="http://localhost"), scaler


def test_routes_need_the_token(tmp_path: Path) -> None:
    c, _ = client(tmp_path, Spawns())
    with c:
        assert c.get("/autoscale/fleet").status_code == 401
        body = {"seats": 4, "active": 0}
        assert c.post("/autoscale/workers/x/beat", json=body).status_code == 401


def test_a_router_needs_a_token_set(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.delenv("SHIPVOICE_AUTOSCALE_TOKEN", raising=False)
    scaler = Autoscale(
        "x", policy=P, provider=Spawns(), db=f"sqlite:///{tmp_path / 'c.db'}"
    )
    with pytest.raises(ValueError):
        scaler.router()


def test_the_loop_starts_workers_and_the_routes_report(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(_server, "STEP_S", 0.02)
    monkeypatch.setattr(_server, "WARMUP_S", 0.0)
    spawns = Spawns()
    c, _ = client(tmp_path, spawns)
    with c:
        import time

        for _ in range(100):
            if len(spawns.ids) == 2:
                break
            time.sleep(0.02)
        assert len(spawns.ids) == 2
        r = c.post(
            f"/autoscale/workers/{spawns.ids[0]}/beat",
            json={"seats": 4, "active": 1, "jobs": ["j1"]},
            headers=AUTH,
        )
        assert r.json() == {"stop": False, "retire": False}
        fleet = c.get("/autoscale/fleet", headers=AUTH).json()
        assert {w["id"] for w in fleet["workers"]} >= set(spawns.ids)
        assert c.post(
            f"/autoscale/workers/{spawns.ids[0]}/gone", headers=AUTH
        ).json() == {"ok": True}


async def test_a_failed_start_forgets_the_worker(tmp_path: Path) -> None:
    scaler = Autoscale(
        "front-desk",
        policy=P,
        provider=Spawns(fail=True),
        db=f"sqlite:///{tmp_path / 'd.db'}",
    )
    plan = await scaler.run_once()
    assert plan.spawn == 2
    await scaler.store.open()
    assert await scaler.store.workers() == []
    await scaler.store.aclose()


def test_a_restarted_backend_waits_for_reports_first(
    tmp_path: Path, monkeypatch: Any
) -> None:
    # two live workers, a backend that just started with no rows: it must not start two more
    monkeypatch.setattr(_server, "STEP_S", 0.02)
    monkeypatch.setattr(_server, "WARMUP_S", 0.3)
    spawns = Spawns()
    c, _ = client(tmp_path, spawns)
    with c:
        import time

        for _ in range(10):
            for w in ("live-1", "live-2"):
                c.post(
                    f"/autoscale/workers/{w}/beat",
                    json={"seats": 4, "active": 0},
                    headers=AUTH,
                )
            time.sleep(0.05)
        assert spawns.ids == []


def test_gone_keeps_how_a_worker_ended(tmp_path: Path) -> None:
    c, _ = client(tmp_path, Spawns())
    with c:
        c.post("/autoscale/workers/a/gone", headers=AUTH)  # no body: still fine
        c.post(
            "/autoscale/workers/b/gone",
            json={"code": 1, "ran_s": 12.5, "reason": "out of memory"},
            headers=AUTH,
        )
        exits = c.get("/autoscale/fleet", headers=AUTH).json()["exits"]
    assert [(e["id"], e["code"], e["reason"]) for e in exits] == [
        ("b", 1, "out of memory")
    ]
