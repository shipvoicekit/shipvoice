"""The dispatcher and the autoscaler together: one owner of the number of workers (the
backend), one count of the calls (each worker's ``Capacity``), and the dispatcher only
routes. Real workers, a real Redis and a real backend over HTTP; the provider "starts a
container" by starting a worker in this process."""

import asyncio
import contextlib
import secrets
import socket
import time
from dataclasses import replace

import pytest

pytest.importorskip("redis")
pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

import uvicorn
from fastapi import FastAPI

from shipvoice.autoscale import Autoscale, Policy, _server, _worker
from tests.anysfu.test_cloudflare_server import FakeSFU
from tests.anysfu.test_dispatch import (  # noqa: F401  (fixtures)
    Fleet,
    browser_call,
    quick,
    redis_url,
)
from tests.anysfu.test_many_boxes import wait_for

TOKEN = "tok"


class Local:
    """A provider: ``spawn`` starts a worker here."""

    name = "local"

    def __init__(self, fleet: Fleet, sfu, api: str, monkeypatch) -> None:
        self.fleet, self.sfu, self.api, self.env = fleet, sfu, api, monkeypatch
        self.started: list[str] = []
        self.one = asyncio.Lock()

    async def spawn(self, worker_id: str) -> None:
        self.started.append(worker_id)
        async with self.one:  # the id is in the environment, which they share
            self.env.setenv("SHIPVOICE_AUTOSCALE_ID", worker_id)
            await self.fleet.add(
                worker_id,
                self.sfu,
                phone=False,
                autoscale={"seats": 4, "api": self.api, "token": TOKEN},
            )


@pytest.fixture
async def scaled(redis_url, quick, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_server, "STEP_S", 0.1)
    monkeypatch.setattr(_server, "WARMUP_S", 0.1)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    sfu = FakeSFU()
    f = Fleet(redis_url, secrets.token_hex(4))
    await f.start(sfu, phone=False, names=())
    api = f"http://127.0.0.1:{port}/autoscale"
    local = Local(f, sfu, api, monkeypatch)
    policy = Policy(seats=4, min_spare=1, boot_s=1, max_workers=3)
    scaler = Autoscale(
        "sfu", policy=policy, provider=local, db=f"sqlite:///{tmp_path / 'a.db'}"
    )
    app = FastAPI()
    app.include_router(scaler.router(token=TOKEN), prefix="/autoscale")
    web = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    web.capture_signals = contextlib.nullcontext
    serving = asyncio.create_task(web.serve())
    yield f, scaler, local
    web.should_exit = True
    await serving
    await f.stop()
    await sfu.http.close()


async def workers(scaler: Autoscale) -> list[dict]:
    return (await scaler.snapshot())["workers"]


async def test_workers_report_so_none_is_started_twice(scaled):
    f, scaler, local = scaled
    await wait_for(lambda: len(f.apps) == 1)
    for _ in range(40):
        await asyncio.sleep(0.05)
        if not any(w["booting"] for w in await workers(scaler)):
            break
    (w,) = await workers(scaler)
    assert (w["id"], w["seats"], w["booting"]) == (local.started[0], 4, False)
    await asyncio.sleep(1)  # ten more decisions
    assert len(local.started) == 1


async def test_a_full_worker_starts_the_next_and_the_dispatcher_finds_it(scaled):
    f, scaler, local = scaled
    await wait_for(lambda: len(f.apps) == 1)
    got = await asyncio.gather(*(browser_call(f) for _ in range(7)))
    assert len([c for c in got if c]) == 4  # not one over its seats
    # no spare left: the backend starts one, and calls find it with no change to the balancer
    await wait_for(lambda: len(f.apps) >= 2, 10)
    first = local.started[0]
    f.balancer.boxes = {first: f.balancer.boxes[first]}
    assert await browser_call(f)
    await wait_for(lambda: sum(f.running()) == 5)
    assert f.capacity(first).running == 4
    await asyncio.sleep(1.5)
    seen = {w["id"]: w["active"] for w in await workers(scaler)}
    assert sum(seen.values()) == 5 and seen[first] == 4  # both sides read one count
    # four took seats, three were turned away, one came later
    assert scaler.last and round(scaler.last.rate * 60) == 8
    assert len(local.started) <= 3


async def test_a_worker_with_calls_is_never_told_to_stop(scaled, monkeypatch):
    f, scaler, local = scaled
    killed: list[int] = []
    monkeypatch.setattr(_worker.os, "kill", lambda pid, sig: killed.append(sig))
    await wait_for(lambda: len(f.apps) == 1)
    first = local.started[0]
    assert await browser_call(f) and await browser_call(f)
    scaler.policy = replace(scaler.policy, min_uptime_s=0, idle_grace_s=0)
    await asyncio.sleep(2.5)  # two reports and twenty decisions
    row = next(w for w in await workers(scaler) if w["id"] == first)
    assert row["active"] == 2 and not row["draining"] and killed == []


async def test_retiring_drains_the_calls_and_the_dispatcher_skips_it(
    scaled, monkeypatch
):
    f, scaler, local = scaled
    await wait_for(lambda: len(f.apps) == 1)
    first = local.started[0]
    call = await browser_call(f)
    drains: list[asyncio.Task] = []
    monkeypatch.setattr(  # what ``serve`` does on SIGTERM
        _worker.os,
        "kill",
        lambda *_: drains.append(asyncio.create_task(f.capacity(first).drain())),
    )
    f.st(first).runner._reporter.born = time.time() - 21 * 3600
    await wait_for(lambda: bool(drains), 15)  # once its replacement is up
    r = await f.lb.session.get(f"{f.balancer.boxes[first]}/readyz")
    assert r.status == 503 and "draining" in await r.text()
    for _ in range(3):
        assert await browser_call(f)
    assert f.capacity(first).running == 1 and not drains[0].done()
    r = await f.lb.post("/api/hangup", json={"callId": call})
    assert r.status == 200
    assert await asyncio.wait_for(drains[0], 5) is True and len(drains) == 1


async def test_a_front_door_takes_no_call_and_is_no_worker(scaled, monkeypatch):
    f, scaler, local = scaled
    await wait_for(lambda: len(f.apps) == 1)
    monkeypatch.setenv("MAX_CALLS", "0")
    monkeypatch.setenv("SHIPVOICE_AUTOSCALE_ID", "door")
    await f.add(
        "door",
        local.sfu,
        phone=False,
        autoscale={"seats": 4, "api": local.api, "token": TOKEN},
    )
    monkeypatch.delenv("MAX_CALLS")
    f.balancer.boxes = {"door": f.balancer.boxes["door"]}  # the only public address
    await asyncio.sleep(0.3)
    got = await asyncio.gather(*(browser_call(f) for _ in range(4)))
    assert all(got)
    await wait_for(lambda: sum(f.running()) == 4)
    assert f.capacity("door").running == 0
    await asyncio.sleep(1.2)
    assert "door" not in {w["id"] for w in await workers(scaler)}
