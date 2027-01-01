"""The worker side: count seats, free a seat at hang-up, and send the seats to the backend.

``enable(server, seats=4)`` does all of it on a LiveKit ``AgentServer``:

- **Seats.** ``load_fnc`` is jobs / seats and ``load_threshold`` sits just under 1, so the
  worker says no to the call after its last seat and LiveKit offers it to the next worker.
  LiveKit counts a job from the moment the worker says yes, before any audio.
- **Free at hang-up.** When the last caller leaves the room the job ends. Without this a
  job holds its seat about 20 s more, until LiveKit closes the empty room.
- **Report.** With ``SHIPVOICE_AUTOSCALE_API`` (where the backend's router answers), the
  worker sends its seats every second. The worker keeps no state and makes no decision:
  when the backend answers ``stop`` (only ever with no call), it drains and exits; on
  ``retire`` (up ``max_uptime_s``) it takes no new call, finishes the live ones and exits.

With ``shipvoice.anysfu`` no LiveKit server hands out the calls, so the worker counts them
itself (``anysfu._core.capacity``). ``enable`` leaves its settings for it (``enabled``): the
seats become its call cap, and ``CallReporter`` reports that same count.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from weakref import WeakKeyDictionary

import aiohttp
from livekit import rtc
from livekit.agents import AgentServer, JobContext

from ._fleet import Policy
from ._provider import NoProvider, Provider

logger = logging.getLogger("shipvoice.autoscale")
STARTED_ENV = (
    "SHIPVOICE_AUTOSCALE_STARTED_AT"  # wall clock when the host started the run
)

API_ENV = "SHIPVOICE_AUTOSCALE_API"
TOKEN_ENV = "SHIPVOICE_AUTOSCALE_TOKEN"
BEAT_S = 1.0
TIMEOUT_S = 3.0


class SeatLoad:
    """``load_fnc``: the share of seats taken."""

    def __init__(self, seats: int) -> None:
        self.seats = seats

    def __call__(self, server: AgentServer) -> float:
        return len(server.active_jobs) / self.seats


def threshold(seats: int) -> float:
    """Just under the last seat: ``seats - 1`` calls pass, the next is refused."""
    return (seats - 0.5) / seats


class FreeAtHangup:
    """Wraps the entrypoint so the job ends when the last caller leaves the room.

    A class, not a closure, so the process executor can pickle it to the job process."""

    def __init__(self, entrypoint: Callable[[JobContext], Awaitable[None]]) -> None:
        self.entrypoint = entrypoint

    async def __call__(self, ctx: JobContext) -> None:
        def left(p: rtc.RemoteParticipant) -> None:
            callers = [
                q
                for q in ctx.room.remote_participants.values()
                if q.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
            ]
            if p.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT and not callers:
                ctx.shutdown(reason="caller left")

        ctx.room.on("participant_disconnected", left)
        await self.entrypoint(ctx)


def _env_int(env: Any, key: str, default: int) -> int:
    return int(env[key]) if env.get(key) else default


def _env_float(env: Any, key: str, default: float) -> float:
    return float(env[key]) if env.get(key) else default


def policy_from_env(seats: int | None = None, environ: Any = None, **kw: Any) -> Policy:
    """``SHIPVOICE_AUTOSCALE_SEATS``, ``_MIN_SPARE``, ``_BOOT_S``, ``_MAX_WORKERS``,
    ``_MIN_UPTIME_S``, ``_IDLE_GRACE_S``, ``_MAX_UPTIME_S``; arguments win over the
    environment."""
    env = os.environ if environ is None else environ
    p = "SHIPVOICE_AUTOSCALE_"
    values: dict[str, Any] = {
        "seats": seats if seats is not None else _env_int(env, p + "SEATS", 4),
        "min_spare": _env_int(env, p + "MIN_SPARE", 2),
        "boot_s": _env_float(env, p + "BOOT_S", 15.0),
        "max_workers": _env_int(env, p + "MAX_WORKERS", 20),
        "min_uptime_s": _env_float(env, p + "MIN_UPTIME_S", 120.0),
        "idle_grace_s": _env_float(env, p + "IDLE_GRACE_S", 60.0),
        "max_uptime_s": _env_float(env, p + "MAX_UPTIME_S", 20 * 3600.0),
    }
    values.update({k: v for k, v in kw.items() if v is not None})
    return Policy(**values)


def _started_at() -> float:
    """When this worker's run began: the host's start time if it set one, else now."""
    try:
        return float(os.environ[STARTED_ENV])
    except (KeyError, ValueError):
        return time.time()


class _HostStop:
    """Notes a host's SIGTERM or SIGINT, then hands it to the handler it replaced (the
    CLI's), so the CLI still drains and exits on it as before."""

    SIGNALS = (signal.SIGTERM, signal.SIGINT)

    def __init__(self) -> None:
        self.signalled = False
        self._previous: dict[int, Any] = {}

    def install(self) -> None:
        for s in self.SIGNALS:
            self._previous[s] = signal.signal(s, self._on_signal)

    def _on_signal(self, signum: int, frame: Any) -> None:
        self.signalled = True
        previous = self._previous.get(signum)
        if callable(previous):
            previous(signum, frame)
        elif (
            previous != signal.SIG_IGN
        ):  # the default: end the process, as it would have
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)


class Reporter:
    """Sends this worker's seats to the backend every second; stops when told to."""

    def __init__(
        self, server: Any, seats: int, api: str, token: str, worker_id: str
    ) -> None:
        self.server = server
        self.seats = seats
        self.url = api.rstrip("/")
        self.id = worker_id
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.seen: set[str] = set()
        self.stopping = False
        self.born = _started_at()
        self._task: asyncio.Task[None] | None = None
        self._leaving: asyncio.Task[None] | None = None
        self._http: aiohttp.ClientSession | None = None

    def start(self) -> None:
        self._http = aiohttp.ClientSession(
            headers=self._headers, timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)
        )
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            try:
                await self.beat()
            except asyncio.CancelledError:
                raise
            except Exception as error:  # the backend is away: keep serving calls
                logger.warning("autoscale: no beat (%s)", type(error).__name__)
            await asyncio.sleep(BEAT_S)

    def ready(self) -> bool:
        """False while still booting: the backend counts the booting row."""
        return bool(self.server.id != "unregistered")

    def sent(self, body: dict[str, Any]) -> None:
        """The backend has this report."""

    def body(self) -> dict[str, Any]:
        jobs = [j.job.id for j in self.server.active_jobs]
        new = [j for j in jobs if j not in self.seen]
        self.seen.update(new)
        return {
            "seats": self.seats,
            "active": len(jobs),
            "draining": self.stopping or self.server.draining,
            "jobs": new,
            "uptime": round(max(time.time() - self.born, 0.0), 1),
        }

    async def beat(self) -> bool:
        """One report; True if the backend asked this worker to stop."""
        if not self.ready() or self._http is None:
            return False
        body = self.body()
        async with self._http.post(
            f"{self.url}/workers/{self.id}/beat", json=body
        ) as r:
            r.raise_for_status()
            answer = await r.json()
        self.sent(body)
        stop = bool(answer.get("stop"))
        retire = bool(answer.get("retire"))
        if stop and (retire or body["active"] == 0) and not self.stopping:
            self.stopping = True
            if retire:
                logger.info(
                    "retiring: up long enough; finishing %d calls", body["active"]
                )
            else:
                logger.info("stopping: the backend asked, and no call is live")
            self.leave()
        return stop

    def leave(self) -> None:
        """Drain, then exit through the CLI's own stop.

        LiveKit's CLI ends live calls at once on a second SIGTERM. Signalling ourselves
        to drain would make a host's stop that follows (a redeploy, a retire that ends the
        container) that second one. So this worker drains first, with no signal, and
        signals only once no call is live, and only if the host has not stopped it in
        the meantime: then the CLI's stop is a clean exit, and the host's first stop
        during the drain is still only a drain."""
        if self.server.draining:
            return  # the host's stop came first; the CLI is draining already
        host = _HostStop()
        host.install()
        self._leaving = asyncio.get_running_loop().create_task(
            self._drain_then_exit(host)
        )

    async def _drain_then_exit(self, host: _HostStop) -> None:
        try:
            await self.server.drain()
        except TimeoutError:
            logger.warning("drain timed out; stopping with calls still live")
        except Exception:
            logger.exception("drain failed; stopping")
        if not host.signalled:
            self._signal_stop()

    def _signal_stop(self) -> None:
        os.kill(os.getpid(), signal.SIGTERM)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self._http is not None:
            with contextlib.suppress(Exception):
                async with self._http.post(f"{self.url}/workers/{self.id}/gone"):
                    pass
            await self._http.close()


class CallReporter(Reporter):
    """The same reports for a worker that counts its own calls: ``calls`` is the
    ``Capacity`` of ``shipvoice.anysfu``, the count its dispatcher shares too."""

    def __init__(self, calls: Any, api: str, token: str, worker_id: str) -> None:
        super().__init__(calls.server, calls.max_calls, api, token, worker_id)
        self.calls = calls

    def ready(self) -> bool:
        return True  # started once the worker takes calls

    def body(self) -> dict[str, Any]:
        return {
            "seats": self.calls.max_calls,
            "active": self.calls.active,
            "draining": self.stopping or self.calls.draining,
            "jobs": list(self.calls.arrivals),
            "uptime": round(max(time.time() - self.born, 0.0), 1),
        }

    def sent(self, body: dict[str, Any]) -> None:
        for job in body["jobs"]:
            self.calls.arrivals.pop(job, None)

    def leave(self) -> None:
        if self.calls.draining:
            return  # the host's stop came first; a second signal would end the calls
        self.calls.asked_to_leave = True  # so the host's stop, if it follows, doesn't
        # its own stop handler drains on this signal and does not count it as the first
        self._signal_stop()


@dataclass(frozen=True)
class Enabled:
    """What ``enable`` was told, for a worker that counts its own calls."""

    seats: int
    api: str
    token: str

    def reporter(self, calls: Any) -> CallReporter | None:
        """Reports for ``calls``, or None without a backend."""
        if not self.api:
            return None
        return CallReporter(calls, self.api, self.token, _worker_id())


_enabled: WeakKeyDictionary[AgentServer, Enabled] = WeakKeyDictionary()


def enabled(server: AgentServer) -> Enabled | None:
    """The settings of ``enable(server)``, or None if it was not called."""
    return _enabled.get(server)


def _worker_id() -> str:
    return os.environ.get("SHIPVOICE_AUTOSCALE_ID") or (
        f"{socket.gethostname()}-{os.getpid()}"
    )


def _idle_processes_for_seats(server: AgentServer, seats: int) -> None:
    """Keep one warm process per seat, unless you chose a number yourself.

    LiveKit's default is one per CPU: 1 on a one-core worker. On an empty worker it also
    reads that number as how many calls fit, so it accepted one call at a time while it
    started a process for the next, and a burst waited seconds for its second and third
    calls. Development mode keeps LiveKit's 0."""
    from livekit.agents import AgentServer as _Server
    from livekit.agents.worker import ServerEnvOption

    if server._num_idle_processes is _Server._default_num_idle_processes:
        server._num_idle_processes = ServerEnvOption(dev_default=0, prod_default=seats)


def enable(
    server: AgentServer,
    *,
    seats: int | None = None,
    api: str | None = None,
    token: str | None = None,
    free_at_hangup: bool = True,
) -> int:
    """Turn on seat-based load, one warm process per seat, free-at-hang-up and, with a
    backend, the reports.

    ``api`` defaults to ``SHIPVOICE_AUTOSCALE_API`` and ``token`` to
    ``SHIPVOICE_AUTOSCALE_TOKEN``. Returns the seats per worker."""
    n = policy_from_env(seats).seats
    server.load_fnc = SeatLoad(n)
    server._load_threshold = threshold(n)
    _idle_processes_for_seats(server, n)
    url = api if api is not None else os.environ.get(API_ENV, "")
    key = token if token is not None else os.environ.get(TOKEN_ENV, "")
    _enabled[server] = Enabled(n, url, key)
    original_run = server.run

    async def run(*, devmode: bool = False, unregistered: bool = False) -> None:
        if (
            free_at_hangup
            and server._entrypoint_fnc is not None
            and not isinstance(server._entrypoint_fnc, FreeAtHangup)
        ):
            server._entrypoint_fnc = FreeAtHangup(server._entrypoint_fnc)
        reporter: Reporter | None = None
        if url and not unregistered:
            reporter = Reporter(server, n, url, key, _worker_id())
            started = reporter.start
            server.on("worker_started", lambda *_: started())
        try:
            await original_run(devmode=devmode, unregistered=unregistered)
        finally:
            if reporter is not None:
                await reporter.close()

    server.run = run  # type: ignore[method-assign]
    logger.info(
        "autoscale: %d seats per worker, threshold %.3f%s",
        n,
        threshold(n),
        "" if url else f" (no {API_ENV}: seat rule only)",
    )
    return n


def provider_from_env(environ: Any = None) -> Provider:
    env = os.environ if environ is None else environ
    name = env.get("SHIPVOICE_AUTOSCALE_PROVIDER", "")
    if name == "modal":
        from .modal import ModalProvider

        return ModalProvider.from_env(env)
    if name == "cloudflare":
        from .cloudflare import CloudflareProvider

        return CloudflareProvider.from_env(env)
    if name in ("", "none"):
        return NoProvider()
    raise ValueError(f"unknown SHIPVOICE_AUTOSCALE_PROVIDER: {name}")
