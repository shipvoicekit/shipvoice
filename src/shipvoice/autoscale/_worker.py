"""The worker side: count seats, free a seat at hang-up, report, and run the scaler.

``enable(server, seats=4)`` does all of it on a LiveKit ``AgentServer``:

- **Seats.** ``load_fnc`` is jobs / seats and ``load_threshold`` sits just under 1, so the
  worker says no to the call after its last seat and LiveKit offers it to the next worker.
  LiveKit counts a job from the moment the worker says yes, before any audio.
- **Free at hang-up.** When the last caller leaves the room the job ends. Without this a
  job holds its seat about 20 s more, until LiveKit closes the empty room.
- **Report and scale.** With ``SHIPVOICE_AUTOSCALE_URL`` (Redis), each worker reports its
  calls every second; whichever holds the lease runs ``decide`` and starts workers through
  the provider, or asks an empty one to stop. A worker asked to stop drains and exits, and
  only when it has no call.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from livekit import rtc
from livekit.agents import AgentServer, JobContext

from ._fleet import Plan, Policy, Worker, arrival_rate, decide
from ._provider import NoProvider, Provider
from ._store import Store

logger = logging.getLogger("shipvoice.autoscale")

BEAT_S = 1.0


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
    ``_MIN_UPTIME_S``, ``_IDLE_GRACE_S``; arguments win over the environment."""
    env = os.environ if environ is None else environ
    p = "SHIPVOICE_AUTOSCALE_"
    values: dict[str, Any] = {
        "seats": seats if seats is not None else _env_int(env, p + "SEATS", 4),
        "min_spare": _env_int(env, p + "MIN_SPARE", 2),
        "boot_s": _env_float(env, p + "BOOT_S", 15.0),
        "max_workers": _env_int(env, p + "MAX_WORKERS", 20),
        "min_uptime_s": _env_float(env, p + "MIN_UPTIME_S", 120.0),
        "idle_grace_s": _env_float(env, p + "IDLE_GRACE_S", 60.0),
    }
    values.update({k: v for k, v in kw.items() if v is not None})
    return Policy(**values)


class Autoscaler:
    """One worker's reporter and, while it holds the lease, the fleet's scaler."""

    def __init__(
        self,
        server: AgentServer,
        policy: Policy,
        store: Store,
        provider: Provider,
        worker_id: str,
    ) -> None:
        self.server = server
        self.policy = policy
        self.store = store
        self.provider = provider
        self.id = worker_id
        self.started_at = time.time()
        self.idle_since: float | None = self.started_at
        self.seen: set[str] = set()
        self.stopping = False
        self.leader = False
        self.last_plan: Plan | None = None
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("autoscale beat failed")
            await asyncio.sleep(BEAT_S)

    def me(self, now: float) -> Worker:
        jobs = self.server.active_jobs
        if jobs:
            self.idle_since = None
        elif self.idle_since is None:
            self.idle_since = now
        return Worker(
            id=self.id,
            seats=self.policy.seats,
            active=len(jobs),
            draining=self.stopping or self.server.draining,
            started_at=self.started_at,
            idle_since=self.idle_since,
        )

    async def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if self.server.id == "unregistered":
            return  # still booting: the scaler counts the booting row
        for job in self.server.active_jobs:
            if job.job.id not in self.seen:
                self.seen.add(job.job.id)
                await self.store.arrived(f"{self.id}:{job.job.id}", now)
        me = self.me(now)
        await self.store.beat(me, now)

        if (
            not self.stopping
            and await self.store.stop_asked(self.id)
            and me.active == 0
        ):
            await self.stop()
            return

        self.leader = await self.store.lease(self.id)
        if self.leader and not self.stopping:
            await self.scale(now)

    async def scale(self, now: float) -> Plan:
        p = self.policy
        workers = await self.store.fleet(p.seats, max(4 * p.boot_s, 120.0), now)
        rate = arrival_rate(
            await self.store.arrivals(p.rate_window_s, now), now, p.rate_window_s
        )
        plan = decide(workers, p, rate, now)
        for _ in range(plan.spawn):
            wid = f"w-{uuid.uuid4().hex[:8]}"
            await self.store.booting(wid, now)
            try:
                await self.provider.spawn(wid)
            except Exception:
                logger.exception("could not start worker %s", wid)
                await self.store.gone(wid)
                continue
            logger.info("started worker %s (%s)", wid, plan.reason)
        for wid in plan.stop:
            await self.store.ask_stop(wid)
            logger.info("asked worker %s to stop (%s)", wid, plan.reason)
        self.last_plan = plan
        return plan

    async def stop(self) -> None:
        """Drain and exit; only called with no call on this worker."""
        self.stopping = True
        logger.info("stopping: asked to, and no call is live")
        await self.store.beat(self.me(time.time()))
        await self.store.release(self.id)
        # the CLI's own SIGTERM handler drains (no call to wait for) and closes the server
        os.kill(os.getpid(), signal.SIGTERM)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        with contextlib.suppress(Exception):
            await self.store.gone(self.id)
            await self.store.release(self.id)


def enable(
    server: AgentServer,
    *,
    seats: int | None = None,
    min_spare: int | None = None,
    boot_s: float | None = None,
    max_workers: int | None = None,
    url: str | None = None,
    provider: Provider | None = None,
    fleet: str | None = None,
    free_at_hangup: bool = True,
) -> Policy:
    """Turn on seat-based load, free-at-hang-up and, with Redis, the fleet scaler.

    ``url`` defaults to ``SHIPVOICE_AUTOSCALE_URL``; without one, only the seat rule and
    free-at-hang-up apply. ``provider`` defaults to the one ``SHIPVOICE_AUTOSCALE_PROVIDER``
    names (``modal``), else none. ``fleet`` defaults to the agent name.
    """
    policy = policy_from_env(
        seats, min_spare=min_spare, boot_s=boot_s, max_workers=max_workers
    )
    server.load_fnc = SeatLoad(policy.seats)
    server._load_threshold = threshold(policy.seats)
    url = url or os.environ.get("SHIPVOICE_AUTOSCALE_URL")
    original_run = server.run

    async def run(*, devmode: bool = False, unregistered: bool = False) -> None:
        if (
            free_at_hangup
            and server._entrypoint_fnc is not None
            and not isinstance(server._entrypoint_fnc, FreeAtHangup)
        ):
            server._entrypoint_fnc = FreeAtHangup(server._entrypoint_fnc)
        scaler: Autoscaler | None = None
        if url and not unregistered:
            prov = provider if provider is not None else provider_from_env()
            name = fleet or server._agent_name or "default"
            wid = os.environ.get("SHIPVOICE_AUTOSCALE_ID") or (
                f"{socket.gethostname()}-{os.getpid()}"
            )
            scaler = Autoscaler(server, policy, Store(url, name), prov, wid)
            server.on("worker_started", lambda *_: scaler.start() if scaler else None)
        try:
            await original_run(devmode=devmode, unregistered=unregistered)
        finally:
            if scaler is not None:
                await scaler.close()

    server.run = run  # type: ignore[method-assign]
    logger.info(
        "autoscale: %d seats per worker, threshold %.3f%s",
        policy.seats,
        threshold(policy.seats),
        "" if url else " (no Redis: seat rule only)",
    )
    return policy


def provider_from_env(environ: Any = None) -> Provider:
    env = os.environ if environ is None else environ
    name = env.get("SHIPVOICE_AUTOSCALE_PROVIDER", "")
    if name == "modal":
        from .modal import ModalProvider

        return ModalProvider.from_env(env)
    if name in ("", "none"):
        return NoProvider()
    raise ValueError(f"unknown SHIPVOICE_AUTOSCALE_PROVIDER: {name}")


__all__ = [
    "Autoscaler",
    "FreeAtHangup",
    "SeatLoad",
    "enable",
    "policy_from_env",
    "provider_from_env",
    "threshold",
]
