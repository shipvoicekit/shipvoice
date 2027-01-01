"""How many calls a box takes, whether it is ready for more, and draining before it stops.

LiveKit's agent servers refuse new jobs above ``load_threshold`` (``load_fnc``, CPU by
default), report health over HTTP, and on SIGTERM stop taking jobs and wait up to
``drain_timeout`` for the running ones. A LiveKit server does the routing; here every box
answers for itself, with the same knobs read off the same ``AgentServer``:

- **Call cap.** A new call is refused when the box is draining, when ``MAX_CALLS`` calls are
  live, or when ``load_fnc`` is above ``load_threshold``. The load check is off unless you
  set ``load_threshold`` on the ``AgentServer`` or ``LOAD_THRESHOLD`` in the environment, so
  a single box behaves as it always has. Set 0.7 for LiveKit's production behaviour.
  ``shipvoice.autoscale.enable(server, seats=4)`` sets the cap too (``MAX_CALLS`` wins),
  and with it the worker reports this count to the autoscaler.
- **Health.** ``/healthz`` answers 200 while the process serves. ``/readyz`` answers 503
  while the box would refuse a call, so a load balancer sends new calls elsewhere.
  ``/metrics`` is Prometheus text (``prometheus_client``, which LiveKit Agents installs).
- **Drain.** The first SIGTERM or Ctrl-C refuses new calls and waits for the live ones to
  end, up to ``DRAIN_TIMEOUT`` seconds (default: the server's ``drain_timeout``, LiveKit's
  one hour). A second signal stops at once.

A call counts from the moment its box says yes (``reserve``) until its job ends, so two
calls arriving together cannot both take the last place. A reservation that never becomes
a call (a browser that never answered) lapses after ``RESERVE_TTL_S``.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
import os
import secrets
import time
from collections import Counter
from typing import Any

from aiohttp import web
from livekit.agents import AgentServer
from livekit.agents.worker import ServerEnvOption

from shipvoice.autoscale._worker import enabled

logger = logging.getLogger("shipvoice.anysfu")

RESERVE_TTL_S = 60.0
RETRY_AFTER_S = 10
ARRIVALS_KEPT = 1000
LOAD_CACHE_S = 1.0  # LiveKit's own CPU load is a 2.5 s moving average


class Full(Exception):
    """The box takes no new call. ``reason`` is ``draining``, ``max_calls`` or ``load``."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"not taking calls: {reason}")
        self.reason = reason


class Reservation:
    """A place held for a call that has not started yet; ``release`` frees it."""

    def __init__(self, capacity: Capacity) -> None:
        self._capacity = capacity
        self.expires = time.monotonic() + RESERVE_TTL_S

    def release(self) -> None:
        self._capacity._reservations.discard(self)
        self._capacity._changed()


class Capacity:
    """One box's call cap, readiness and drain. ``CallRunner.capacity`` holds it."""

    def __init__(
        self,
        server: AgentServer,
        *,
        max_calls: int | None = None,
        load_threshold: float = math.inf,
        drain_timeout: float | None = None,
    ) -> None:
        self.server = server
        self.max_calls = max_calls
        self.load_threshold = load_threshold
        self.drain_timeout = drain_timeout
        self.draining = False
        # the autoscaler's own stop signal: the next one is the host's first
        self.asked_to_leave = False
        self.running = 0
        self.started = 0
        self.refused: Counter[str] = Counter()
        self._reservations: set[Reservation] = set()
        self._idle = asyncio.Event()
        self._idle.set()
        self._load = 0.0
        self._load_at = -math.inf
        # set while this box shares its calls with others (shipvoice.anysfu.dispatch)
        self.dispatcher: Any = None
        # calls that came and are not reported to the autoscaler yet, oldest first
        self.arrivals: dict[str, None] = {}

    def _changed(self) -> None:
        if self.dispatcher is not None:
            self.dispatcher.changed()

    @classmethod
    def from_env(cls, server: AgentServer, environ: Any = None) -> Capacity:
        """``MAX_CALLS``, ``LOAD_THRESHOLD`` and ``DRAIN_TIMEOUT``, else the server's own
        ``load_threshold`` (only if you set it) and ``drain_timeout``. The seats of
        ``autoscale.enable`` are ``max_calls``: an exact count, where its ``load_fnc`` is
        read at most once a second and misses calls about to start."""
        env = os.environ if environ is None else environ
        seats = enabled(server)
        max_calls = seats.seats if seats is not None else None
        if env.get("MAX_CALLS"):
            max_calls = int(env["MAX_CALLS"])
        if env.get("LOAD_THRESHOLD"):
            threshold = float(env["LOAD_THRESHOLD"])
        elif seats is not None:
            threshold = math.inf
        else:
            opt = server._load_threshold
            threshold = math.inf if isinstance(opt, ServerEnvOption) else float(opt)
        drain = (
            float(env["DRAIN_TIMEOUT"])
            if env.get("DRAIN_TIMEOUT")
            else server._drain_timeout
        )
        return cls(
            server, max_calls=max_calls, load_threshold=threshold, drain_timeout=drain
        )

    # -- counting ------------------------------------------------------------------------

    @property
    def active(self) -> int:
        """Live calls plus places held for calls about to start."""
        now = time.monotonic()
        for r in [r for r in self._reservations if r.expires < now]:
            self._reservations.discard(r)
        return self.running + len(self._reservations)

    async def load(self) -> float:
        """The server's ``load_fnc``, run as LiveKit runs it (in a thread), cached 1 s."""
        if time.monotonic() - self._load_at < LOAD_CACHE_S:
            return self._load
        fnc = self.server.load_fnc
        if fnc is None:
            return 0.0

        def call() -> float:
            return float(
                fnc() if not inspect.signature(fnc).parameters else fnc(self.server)
            )  # type: ignore[call-arg]

        try:
            self._load = await asyncio.get_running_loop().run_in_executor(None, call)
        except Exception:
            logger.exception("load_fnc failed; counting the box as not loaded")
            self._load = 0.0
        self._load_at = time.monotonic()
        return self._load

    async def reason_full(self) -> str | None:
        """Why the box would refuse a call now, or None."""
        # the load first: it waits, and nothing may come between the count and the answer
        loaded = (
            not math.isinf(self.load_threshold)
            and await self.load() > self.load_threshold
        )
        if self.draining:
            return "draining"
        if self.max_calls is not None and self.active >= self.max_calls:
            return "max_calls"
        return "load" if loaded else None

    def _arrived(self, key: str) -> None:
        self.arrivals[key or secrets.token_hex(8)] = None
        while len(self.arrivals) > ARRIVALS_KEPT:
            del self.arrivals[next(iter(self.arrivals))]

    async def reserve(self, key: str = "", *, outgoing: bool = False) -> Reservation:
        """Hold a place for a new call, or raise ``Full``.

        The autoscaler hears of a caller turned away too, or the demand would look lowest
        when every worker is full. ``key``: the call's own id if it has one, so a call
        offered again, here or to another worker, counts once. A refused ``outgoing`` call
        does not count: whoever places it tries again, as often as they like.

        Nor does a caller refused while draining, on purpose: that worker is leaving, and
        the one that takes the call counts it."""
        reason = await self.reason_full()
        if reason is None or (reason != "draining" and not outgoing):
            self._arrived(key)
        if reason is not None:
            self.refused[reason] += 1
            logger.warning("refusing a call: %s (%d live)", reason, self.active)
            raise Full(reason)
        r = Reservation(self)
        self._reservations.add(r)
        self._idle.clear()
        self._changed()
        return r

    def call_started(self) -> None:
        self.running += 1
        self.started += 1
        self._idle.clear()
        self._changed()

    def call_ended(self) -> None:
        self.running = max(self.running - 1, 0)
        if self.running == 0:
            self._idle.set()
        self._changed()

    # -- drain ---------------------------------------------------------------------------

    async def drain(self) -> bool:
        """Refuse new calls and wait for the live ones to end, up to ``drain_timeout``.
        True if every call ended in time."""
        self.draining = True
        self._changed()
        if self.dispatcher is not None:
            # a deploy stops these workers often: finish answering what was accepted
            while self.active > self.running:
                await asyncio.sleep(0.1)
        self._reservations.clear()  # a call not started yet won't start now
        if self.running == 0:
            return True
        logger.info(
            "draining: no new calls; waiting for %d live call(s), up to %s s",
            self.running,
            "no limit" if not self.drain_timeout else f"{self.drain_timeout:g}",
        )
        try:
            await asyncio.wait_for(self._idle.wait(), self.drain_timeout or None)
        except TimeoutError:
            logger.warning("drain timed out with %d call(s) still live", self.running)
            return False
        logger.info("drained: every call ended")
        return True

    # -- HTTP ----------------------------------------------------------------------------

    def routes(self) -> list[web.RouteDef]:
        return [
            web.get("/healthz", self._healthz),
            web.get("/readyz", self._readyz),
            web.get("/metrics", self._metrics),
        ]

    async def _healthz(self, _: web.Request) -> web.Response:
        return web.Response(text="ok\n")

    async def _readyz(self, _: web.Request) -> web.Response:
        reason = await self.reason_full()
        if self.dispatcher is not None and reason != "draining":
            reason = None  # full, it still passes calls on to the others
        if reason is None:
            return web.Response(text="ready\n")
        return web.Response(
            status=503, text=f"{reason}\n", headers={"Retry-After": str(RETRY_AFTER_S)}
        )

    async def _metrics(self, _: web.Request) -> web.Response:
        from prometheus_client import generate_latest

        await self.load()
        body = generate_latest(_Registry(self))
        return web.Response(body=body, content_type="text/plain", charset="utf-8")

    def full_response(self, reason: str) -> web.Response:
        """The 503 a full box answers an HTTP request for a new call with."""
        return web.json_response(
            {"error": f"not taking calls: {reason}"},
            status=503,
            headers={"Retry-After": str(RETRY_AFTER_S)},
        )


class _Registry:
    """A prometheus_client registry with this box's numbers, built on each scrape."""

    def __init__(self, capacity: Capacity) -> None:
        self.c = capacity

    def collect(self) -> Any:
        from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily

        c = self.c
        yield GaugeMetricFamily(
            "shipvoice_calls_active", "Live calls on this box", c.running
        )
        yield GaugeMetricFamily(
            "shipvoice_calls_reserved",
            "Calls accepted and about to start",
            c.active - c.running,
        )
        yield CounterMetricFamily("shipvoice_calls_started", "Calls started", c.started)
        refused = CounterMetricFamily(
            "shipvoice_calls_refused", "Calls refused, by reason", labels=["reason"]
        )
        for reason in ("draining", "max_calls", "load"):
            refused.add_metric([reason], c.refused[reason])
        yield refused
        yield GaugeMetricFamily("shipvoice_load", "The AgentServer's load_fnc", c._load)
        if not math.isinf(c.load_threshold):
            yield GaugeMetricFamily(
                "shipvoice_load_threshold",
                "Above this load no call starts",
                c.load_threshold,
            )
        if c.max_calls is not None:
            yield GaugeMetricFamily(
                "shipvoice_max_calls", "Most live calls", c.max_calls
            )
        yield GaugeMetricFamily(
            "shipvoice_draining", "1 while the box drains", int(c.draining)
        )
        if c.dispatcher is not None:
            yield from c.dispatcher.collect()
