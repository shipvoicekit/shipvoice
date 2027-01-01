"""The call cap, readiness, metrics and drain (``Capacity``), and the stop signals."""

import asyncio
import math
import os

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from livekit.agents import AgentServer

from shipvoice.anysfu._core import capacity as cap_mod
from shipvoice.anysfu._core.capacity import Capacity, Full
from shipvoice.anysfu._core.serve import on_stop_signals
from shipvoice.autoscale import enable
from shipvoice.autoscale._worker import enabled


def make(**kw) -> Capacity:
    return Capacity(AgentServer(), **kw)


def test_from_env_reads_settings_and_keeps_a_single_box_unlimited():
    c = Capacity.from_env(AgentServer(), {})
    assert (
        c.max_calls is None and math.isinf(c.load_threshold) and c.drain_timeout == 3600
    )
    c = Capacity.from_env(
        AgentServer(),
        {"MAX_CALLS": "3", "LOAD_THRESHOLD": "0.7", "DRAIN_TIMEOUT": "60"},
    )
    assert (c.max_calls, c.load_threshold, c.drain_timeout) == (3, 0.7, 60)
    # LiveKit's own settings on the AgentServer count when you set them
    c = Capacity.from_env(AgentServer(load_threshold=0.5, drain_timeout=120), {})
    assert (c.load_threshold, c.drain_timeout) == (0.5, 120)


async def test_max_calls_counts_live_calls_and_reservations():
    c = make(max_calls=2)
    a = await c.reserve()
    c.call_started()
    assert c.active == 2
    with pytest.raises(Full) as e:
        await c.reserve()
    assert e.value.reason == "max_calls" and c.refused["max_calls"] == 1
    a.release()
    assert c.active == 1
    await c.reserve()
    c.call_ended()
    assert c.running == 0 and c.started == 1


async def test_a_reservation_that_never_starts_lapses(monkeypatch):
    monkeypatch.setattr(cap_mod, "RESERVE_TTL_S", 0.0)
    c = make(max_calls=1)
    await c.reserve()
    await asyncio.sleep(0.01)
    assert c.active == 0
    await c.reserve()


async def test_load_above_threshold_refuses():
    server = AgentServer(load_fnc=lambda s: 0.9, load_threshold=0.7)
    c = Capacity.from_env(server, {})
    with pytest.raises(Full) as e:
        await c.reserve()
    assert e.value.reason == "load" and await c.load() == 0.9
    # a load_fnc without arguments works too, as in LiveKit
    c = make(load_threshold=0.7)
    c.server.load_fnc = lambda: 0.1
    await c.reserve()


async def test_drain_waits_for_live_calls():
    c = make()
    c.call_started()
    drained = asyncio.create_task(c.drain())
    await asyncio.sleep(0.05)
    assert not drained.done() and c.draining
    with pytest.raises(Full):
        await c.reserve()
    assert c.refused["draining"] == 1
    c.call_ended()
    assert await asyncio.wait_for(drained, 1) is True


async def test_drain_gives_up_after_its_timeout():
    c = make(drain_timeout=0.05)
    c.call_started()
    assert await c.drain() is False


async def test_drain_with_no_calls_is_immediate():
    assert await make().drain() is True


async def test_health_ready_and_metrics():
    c = make(max_calls=1)
    app = web.Application()
    app.add_routes(c.routes())
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        assert (await client.get("/healthz")).status == 200
        assert (await client.get("/readyz")).status == 200
        c.call_started()
        r = await client.get("/readyz")
        assert r.status == 503 and (await r.text()).strip() == "max_calls"
        assert r.headers["Retry-After"] == "10"
        with pytest.raises(Full):
            await c.reserve()
        text = await (await client.get("/metrics")).text()
        assert "shipvoice_calls_active 1.0" in text
        assert "shipvoice_calls_started_total 1.0" in text
        assert 'shipvoice_calls_refused_total{reason="max_calls"} 1.0' in text
        assert "shipvoice_max_calls 1.0" in text and "shipvoice_draining 0.0" in text
        c.call_ended()
        await c.drain()
        r = await client.get("/readyz")
        assert r.status == 503 and (await r.text()).strip() == "draining"
        assert (await client.get("/healthz")).status == 200  # alive while draining
    finally:
        await client.close()


async def test_first_signal_drains_then_stops_and_a_second_stops_at_once():
    c = make()
    c.call_started()
    stopped = asyncio.Event()
    with on_stop_signals(c, stopped.set) as signal_received:
        signal_received()
        await asyncio.sleep(0.05)
        assert c.draining and not stopped.is_set()  # waiting for the live call
        c.call_ended()
        await asyncio.wait_for(stopped.wait(), 1)

    c = make()
    c.call_started()
    stopped = asyncio.Event()
    with on_stop_signals(c, stopped.set) as signal_received:
        signal_received()
        await asyncio.sleep(0.01)
        signal_received()  # Ctrl-C twice: don't wait
        assert stopped.is_set()


@pytest.mark.parametrize("host_first", [False, True])
async def test_the_autoscalers_stop_and_the_hosts_together_cut_no_call(
    host_first, monkeypatch
):
    server = AgentServer()
    enable(server, seats=2, api="https://backend/autoscale", token="tok")
    c = Capacity.from_env(server, {})
    reporter = enabled(server).reporter(c)
    c.call_started()
    stopped = asyncio.Event()
    with on_stop_signals(c, stopped.set) as signal_received:
        monkeypatch.setattr(os, "kill", lambda *_: signal_received())
        both = [reporter.leave, signal_received]
        for stop in reversed(both) if host_first else both:
            stop()
            await asyncio.sleep(0.01)
        assert c.draining and not stopped.is_set()
        signal_received()  # the host again: now
        assert stopped.is_set()


async def test_without_capacity_a_signal_stops_at_once():
    stopped = asyncio.Event()
    with on_stop_signals(None, stopped.set) as signal_received:
        signal_received()
    assert stopped.is_set()


def test_seats_are_the_call_cap():
    server = AgentServer()
    enable(server, seats=4, api="")
    c = Capacity.from_env(server, {})
    assert c.max_calls == 4 and math.isinf(c.load_threshold)
    assert Capacity.from_env(server, {"MAX_CALLS": "0"}).max_calls == 0


async def test_seats_from_the_environment_are_the_call_cap(monkeypatch):
    monkeypatch.setenv("SHIPVOICE_AUTOSCALE_SEATS", "3")
    server = AgentServer()
    enable(server, api="")
    c = Capacity.from_env(server, {})
    for _ in range(3):
        await c.reserve()
    with pytest.raises(Full):
        await c.reserve()


async def test_seven_calls_at_once_on_four_seats():
    """Every place is held before any call runs, so LiveKit's list of jobs is still empty."""
    server = AgentServer()
    enable(server, seats=4, api="")
    c = Capacity.from_env(server, {})
    got = await asyncio.gather(*(c.reserve() for _ in range(7)), return_exceptions=True)
    assert sum(isinstance(g, Full) for g in got) == 3 and c.active == 4


async def test_a_load_check_does_not_let_a_burst_past_the_cap():
    c = make(max_calls=4, load_threshold=0.9)
    c.server.load_fnc = lambda: 0.1
    got = await asyncio.gather(*(c.reserve() for _ in range(7)), return_exceptions=True)
    assert sum(isinstance(g, Full) for g in got) == 3


async def test_a_held_place_is_reported_before_its_call_runs():
    """The backend stops only a worker that reports no call, so a call about to start counts."""
    server = AgentServer()
    enable(server, seats=2, api="https://backend/autoscale", token="tok")
    c = Capacity.from_env(server, {})
    reporter = enabled(server).reporter(c)
    held = await c.reserve("call-1")
    assert c.running == 0 and reporter.body()["active"] == 1
    held.release()
    assert reporter.body()["active"] == 0


async def test_arrivals_are_every_caller_once(monkeypatch):
    c = make(max_calls=1)
    await c.reserve("call-1")
    for key in ("call-2", "call-2", ""):  # turned away: demand all the same
        with pytest.raises(Full):
            await c.reserve(key)
    with pytest.raises(Full):
        await c.reserve("dial-1", outgoing=True)  # its caller tries again and again
    assert list(c.arrivals)[:2] == ["call-1", "call-2"] and len(c.arrivals) == 3
    c.draining = True
    with pytest.raises(Full):
        await c.reserve("call-3")  # a stopping worker: the next one takes it
    assert len(c.arrivals) == 3
    monkeypatch.setattr(cap_mod, "ARRIVALS_KEPT", 2)
    c.draining, c.max_calls = False, None
    await c.reserve("call-4")
    assert len(c.arrivals) == 2 and "call-4" in c.arrivals
