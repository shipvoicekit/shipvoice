"""The worker side: seats, free-at-hang-up's wrapper, and the reports it sends."""

from __future__ import annotations

import asyncio
import signal
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from shipvoice.autoscale import SeatLoad, _worker, policy_from_env, threshold
from shipvoice.autoscale._worker import Reporter


@dataclass
class _Job:
    id: str


@dataclass
class _Running:
    job: _Job


@dataclass
class FakeServer:
    """What the worker side reads off an AgentServer."""

    id: str = "AW_test"
    draining: bool = False
    active_jobs: list[_Running] = field(default_factory=list)
    drained: int = 0

    def take(self, job_id: str) -> None:
        self.active_jobs.append(_Running(_Job(job_id)))

    async def drain(self) -> None:
        """LiveKit's drain: no new call; returns once the live ones have ended."""
        self.draining = True
        self.drained += 1
        while self.active_jobs:
            await asyncio.sleep(0)


def test_seat_load_and_threshold() -> None:
    server: Any = FakeServer()
    load, t = SeatLoad(4), threshold(4)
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


class _Answer:
    def __init__(self, stop: bool, retire: bool = False) -> None:
        self.stop = stop
        self.retire = retire

    async def __aenter__(self) -> _Answer:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def raise_for_status(self) -> None:
        return None

    async def json(self) -> dict[str, Any]:
        return {"stop": self.stop, "retire": self.retire}


class FakeHTTP:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.stop = False
        self.retire = False

    def post(self, url: str, json: dict[str, Any]) -> _Answer:
        self.sent.append((url, json))
        return _Answer(self.stop, self.retire)


def reporter(server: FakeServer) -> tuple[Reporter, FakeHTTP]:
    r = Reporter(server, 4, "https://backend/autoscale/", "tok", "w-1")  # type: ignore[arg-type]
    http = FakeHTTP()
    r._http = http  # type: ignore[assignment]
    return r, http


async def test_reports_seats_and_each_new_job_once() -> None:
    server = FakeServer()
    r, http = reporter(server)
    server.take("job-a")
    await r.beat()
    await r.beat()
    url, body = http.sent[0]
    assert url == "https://backend/autoscale/workers/w-1/beat"
    assert body.pop("uptime") >= 0
    assert body == {"seats": 4, "active": 1, "draining": False, "jobs": ["job-a"]}
    assert http.sent[1][1]["jobs"] == []


async def test_a_booting_worker_sends_nothing() -> None:
    r, http = reporter(FakeServer(id="unregistered"))
    await r.beat()
    assert http.sent == []


async def test_stops_only_when_told_and_empty(monkeypatch: Any) -> None:
    killed: list[int] = []
    monkeypatch.setattr(_worker.os, "kill", lambda pid, sig: killed.append(sig))
    server = FakeServer()
    server.take("job-a")
    r, http = reporter(server)
    http.stop = True  # the backend never says so with a call, but if it did
    await r.beat()
    assert killed == []
    server.active_jobs.clear()
    await r.beat()
    await r._leaving  # type: ignore[misc]
    assert len(killed) == 1 and r.stopping
    await r.beat()
    assert len(killed) == 1  # once


def test_unknown_provider_is_refused() -> None:
    with pytest.raises(ValueError):
        _worker.provider_from_env({"SHIPVOICE_AUTOSCALE_PROVIDER": "nope"})


def test_serve_runs_a_file_or_a_module(monkeypatch: Any) -> None:
    from shipvoice.autoscale import _process
    from shipvoice.autoscale import modal as autoscale_modal

    ran: list[list[str]] = []

    class Proc:
        def __init__(self, cmd: list[str], **_: Any) -> None:
            ran.append(cmd)

        def wait(self) -> int:
            return 0

        def send_signal(self, _: int) -> None:
            return None

    monkeypatch.setattr(_process.subprocess, "Popen", Proc)
    monkeypatch.setattr(_process.signal, "signal", lambda *_: None)
    assert autoscale_modal.serve("/root/agent.py", "w1", reuse_container=True) == 0
    assert autoscale_modal.serve("app.agent", "w2", reuse_container=True) == 0
    assert ran[0][1:] == ["/root/agent.py", "start"]
    assert ran[1][1:] == ["-m", "app.agent", "start"]


async def test_retire_drains_even_with_calls(monkeypatch: Any) -> None:
    killed: list[int] = []
    monkeypatch.setattr(_worker.os, "kill", lambda pid, sig: killed.append(sig))
    server = FakeServer()
    server.take("job-a")
    r, http = reporter(server)
    http.stop = http.retire = True
    await r.beat()
    # drains with no signal: no new call, and job-a keeps going
    await asyncio.sleep(0)
    assert server.draining and r.stopping and killed == []
    assert http.sent[-1][1]["active"] == 1
    server.active_jobs.clear()  # job-a ends on its own
    await r._leaving  # type: ignore[misc]
    assert killed == [signal.SIGTERM]  # then the CLI's stop, with no call live


async def test_a_hosts_stop_during_a_retire_is_its_first(monkeypatch: Any) -> None:
    """A retire drains; a host's SIGTERM then (a redeploy) reaches the CLI's handler as
    its first signal, so the CLI drains too instead of ending the call, and the worker
    sends no signal of its own after."""
    killed: list[int] = []
    monkeypatch.setattr(_worker.os, "kill", lambda pid, sig: killed.append(sig))
    cli: list[int] = []
    previous = signal.signal(signal.SIGTERM, lambda signum, _: cli.append(signum))
    try:
        server = FakeServer()
        server.take("job-a")
        r, http = reporter(server)
        http.stop = http.retire = True
        await r.beat()
        await asyncio.sleep(0)
        signal.raise_signal(signal.SIGTERM)  # the host's stop
        assert cli == [signal.SIGTERM]  # the CLI's handler got it, once
        server.active_jobs.clear()
        await r._leaving  # type: ignore[misc]
        assert killed == []  # the CLI is already stopping: no second signal from us
    finally:
        signal.signal(signal.SIGTERM, previous)


async def test_no_retire_signal_once_the_host_is_draining(monkeypatch: Any) -> None:
    killed: list[int] = []
    monkeypatch.setattr(_worker.os, "kill", lambda pid, sig: killed.append(sig))
    server = FakeServer(draining=True)  # the host's SIGTERM came first
    server.take("job-a")
    r, http = reporter(server)
    http.stop = http.retire = True
    await r.beat()
    assert killed == [] and r._leaving is None and server.drained == 0


def test_max_uptime_comes_from_the_environment() -> None:
    env = {"SHIPVOICE_AUTOSCALE_MAX_UPTIME_S": "3600"}
    assert policy_from_env(environ=env).max_uptime_s == 3600
    assert policy_from_env(environ={}).max_uptime_s == 20 * 3600


def test_worker_options_preemption_is_off_unless_asked() -> None:
    from shipvoice.autoscale.modal import worker_options

    assert worker_options(environ={}) == {}
    on = {"SHIPVOICE_AUTOSCALE_MODAL_NONPREEMPTIBLE": "1"}
    assert worker_options(environ=on) == {"nonpreemptible": True}
    assert worker_options(nonpreemptible=False, environ=on) == {}


def test_uptime_counts_from_the_hosts_start(monkeypatch: Any) -> None:
    monkeypatch.setenv(
        "SHIPVOICE_AUTOSCALE_STARTED_AT", str(_worker.time.time() - 3600)
    )
    r, _ = reporter(FakeServer())
    assert 3599 <= r.body()["uptime"] <= 3602


def _empty_server(**options: Any) -> Any:
    from livekit.agents import AgentServer

    server = AgentServer(**options)
    # what run() sets once the worker is up: production mode, open, nothing running yet
    server._devmode, server._closed, server._draining = False, False, False
    server._worker_load, server._reserved_slots = 0.0, 0
    server._proc_pool = SimpleNamespace(processes=[])  # no process runs a call
    return server


def test_an_empty_worker_takes_a_burst_up_to_its_seats() -> None:
    """LiveKit counts a reserved call on an empty worker as threshold / idle processes. With
    its default (one per CPU, 1 here) the first reservation filled a 3-seat worker."""
    from livekit.agents.worker import ServerEnvOption

    server = _empty_server()
    _worker.enable(server, seats=3)
    assert ServerEnvOption.getvalue(server._num_idle_processes, False) == 3
    # development mode keeps LiveKit's 0 idle processes
    assert ServerEnvOption.getvalue(server._num_idle_processes, True) == 0
    for reserved in range(3):
        server._reserved_slots = reserved
        assert server._is_available(), f"refused call {reserved + 1} of 3"
    server._reserved_slots = 3
    assert not server._is_available()  # the fourth goes to another worker


def test_idle_processes_you_set_are_kept() -> None:
    server = _empty_server(num_idle_processes=2)
    _worker.enable(server, seats=4)
    assert server._num_idle_processes == 2


# -- workers that count their own calls (shipvoice.anysfu) ------------------------------------


@dataclass
class Calls:
    """What the reports read off ``anysfu``'s ``Capacity``."""

    server: Any = None
    max_calls: int = 4
    active: int = 0
    draining: bool = False
    arrivals: dict[str, None] = field(default_factory=dict)


async def test_a_worker_that_counts_its_own_calls_reports_them() -> None:
    from shipvoice.autoscale._worker import CallReporter

    # LiveKit's side says "unregistered" for ever here: no LiveKit server is asked
    calls = Calls(server=FakeServer(id="unregistered"), active=2)
    calls.arrivals = {"a": None, "b": None}
    r = CallReporter(calls, "https://backend/autoscale", "tok", "w-1")
    http: Any = FakeHTTP()

    class Away(FakeHTTP):
        def post(self, url: str, json: dict[str, Any]) -> _Answer:
            raise OSError("backend away")

    r._http = Away()  # type: ignore[assignment]
    with pytest.raises(OSError):
        await r.beat()
    assert list(calls.arrivals) == ["a", "b"]  # kept until the backend has them
    r._http = http
    await r.beat()
    await r.beat()
    body = http.sent[0][1]
    assert body.pop("uptime") >= 0
    assert body == {"seats": 4, "active": 2, "draining": False, "jobs": ["a", "b"]}
    assert http.sent[1][1]["jobs"] == []


def test_enable_leaves_its_settings_for_such_a_worker(monkeypatch: Any) -> None:
    monkeypatch.setenv("SHIPVOICE_AUTOSCALE_ID", "w-9")
    server = _empty_server()
    assert _worker.enabled(server) is None
    _worker.enable(server, seats=3, api="https://backend/a", token="tok")
    found = _worker.enabled(server)
    assert found is not None and found.seats == 3
    r = found.reporter(Calls(server=server))
    assert r is not None and (r.id, r.url) == ("w-9", "https://backend/a")
    _worker.enable(server, seats=3, api="", token="")
    found = _worker.enabled(server)
    assert found is not None and found.reporter(Calls(server=server)) is None
