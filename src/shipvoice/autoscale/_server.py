"""The fleet's backend: workers report their seats here, and the decisions are made here.

    POST /workers/{id}/beat   a worker's seats, every second: answers stop or retire
    POST /workers/{id}/gone   a worker that stopped
    GET  /fleet               every worker, the arrival rate and the last decision

In an app of yours, beside your own lifespan:

    app.include_router(Autoscale("front-desk").router(), prefix="/autoscale")

The router's lifespan runs the loop: once a second, one transaction drops silent workers,
decides, and records what it decided; then the provider starts the new workers. With
Postgres (SHIPVOICE_AUTOSCALE_DB) any number of replicas can run it: they take turns under
one lock. Every route asks for SHIPVOICE_AUTOSCALE_TOKEN as a Bearer token.
"""

# No "from __future__ import annotations": FastAPI reads the endpoints'
# annotations at run time.
import asyncio
import contextlib
import hmac
import logging
import os
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from shipvoice.sdk.extras import require

from ._fleet import Plan, Policy
from ._provider import Provider
from ._store import Step, Store, open_store

if TYPE_CHECKING:
    from fastapi import APIRouter

TOKEN_ENV = "SHIPVOICE_AUTOSCALE_TOKEN"
STEP_S = 1.0
# After a start, let live workers report before the first decision: a backend that lost
# its rows would otherwise see no worker and start a whole new minimum.
WARMUP_S = 3.0

log = logging.getLogger("shipvoice.autoscale")


class Beat(BaseModel):
    # 0: a front door, which passes every call on and only reports who called
    seats: int = Field(ge=0, le=1000)
    active: int = Field(ge=0, le=1000)
    draining: bool = False
    jobs: list[str] = Field(default_factory=list, max_length=1000)
    # seconds since the worker started, so its age survives a lost database
    uptime: float | None = Field(default=None, ge=0, le=30 * 24 * 3600)


class Exit(BaseModel):
    """How a worker ended, sent by its host's runner (or its host) after the agent exits."""

    code: int | None = Field(default=None, ge=-255, le=255)
    ran_s: float | None = Field(default=None, ge=0, le=30 * 24 * 3600)
    reason: str | None = Field(default=None, max_length=200)


# how many recent exits GET /fleet lists (this backend's own, newest last)
EXITS_KEPT = 50


def _new_id() -> str:
    return f"w-{uuid.uuid4().hex[:8]}"


class Autoscale:
    """One fleet: its policy, its records and the provider that starts its workers."""

    def __init__(
        self,
        fleet: str,
        *,
        policy: Policy | None = None,
        provider: Provider | None = None,
        db: str | None = None,
    ) -> None:
        from ._worker import policy_from_env, provider_from_env

        self.fleet = fleet
        self.policy = policy or policy_from_env()
        self.provider = provider if provider is not None else provider_from_env()
        self.store: Store = open_store(fleet, db)
        self.last: Step | None = None
        self._starting: set[asyncio.Task[None]] = set()
        self.exits: deque[dict[str, Any]] = deque(maxlen=EXITS_KEPT)

    def exited(self, worker_id: str, how: "Exit") -> None:
        """Keep how a worker ended; an exit code other than 0 is logged as a warning."""
        self.exits.append({"id": worker_id, "at": time.time(), **how.model_dump()})
        if how.code not in (None, 0):
            log.warning(
                "autoscale: worker %s exited with code %s (%s)",
                worker_id, how.code, how.reason or "no reason given",
            )  # fmt: skip

    async def step(self) -> Plan:
        """One decision, then start what it decided."""
        found = await self.store.step(self.policy, _new_id)
        self.last = found
        if found.plan.spawn or found.plan.stop or found.plan.retire:
            log.info(
                "autoscale %s: start %d, stop %s, retire %s (%s)",
                self.fleet, len(found.start), found.plan.stop, found.plan.retire,
                found.plan.reason,
            )  # fmt: skip
        for wid in found.start:
            task = asyncio.create_task(self._start(wid))
            self._starting.add(task)
            task.add_done_callback(self._starting.discard)
        return found.plan

    async def _start(self, worker_id: str) -> None:
        try:
            await self.provider.spawn(worker_id)
        except Exception as error:
            log.warning("could not start %s (%s)", worker_id, type(error).__name__)
            await self.store.gone(worker_id)

    async def run_once(self) -> Plan:
        """Open, decide once, wait for the starts, close: for a scheduled fallback."""
        await self.store.open()
        try:
            plan = await self.step()
            await asyncio.gather(*self._starting, return_exceptions=True)
            return plan
        finally:
            await self.store.aclose()

    async def snapshot(self) -> dict[str, Any]:
        workers = await self.store.workers()
        last = self.last
        return {
            "fleet": self.fleet,
            "provider": self.provider.name,
            "policy": {
                "seats": self.policy.seats,
                "min_spare": self.policy.min_spare,
                "boot_s": self.policy.boot_s,
                "max_workers": self.policy.max_workers,
            },
            "workers": [
                {
                    "id": w.id,
                    "seats": w.seats,
                    "active": w.active,
                    "booting": w.booting,
                    "draining": w.draining,
                    "started_at": w.started_at,
                    "idle_since": w.idle_since,
                }
                for w in workers
            ],
            "rate_per_s": last.rate if last else 0.0,
            "need_seats": last.plan.need_seats if last else None,
            "free_seats": last.plan.free_seats if last else None,
            "exits": list(self.exits),
        }

    def router(self, *, token: str | None = None) -> "APIRouter":
        """Every route, and a lifespan that runs the loop. ``token=""`` leaves the routes
        open, for an app that guards them itself."""
        require("autoscale", "Autoscale's backend", "fastapi")
        from fastapi import APIRouter, HTTPException, Request

        wanted = os.environ.get(TOKEN_ENV, "") if token is None else token
        if token is None and not wanted:
            raise ValueError(
                f"Set {TOKEN_ENV}: the routes start and stop workers."
                ' Pass token="" if your app already guards this router.'
            )

        async def loop() -> None:
            await asyncio.sleep(WARMUP_S)
            while True:
                try:
                    await self.step()
                except Exception as error:  # the database went away: try again
                    log.warning("autoscale: no decision (%s)", type(error).__name__)
                await asyncio.sleep(STEP_S)

        @contextlib.asynccontextmanager
        async def lifespan(_: object) -> AsyncIterator[None]:
            await self.store.open()
            task = asyncio.create_task(loop())
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, *self._starting, return_exceptions=True)
                await self.store.aclose()

        made = APIRouter(lifespan=lifespan)

        def guard(request: Request) -> None:
            given = request.headers.get("authorization", "")
            if wanted and not hmac.compare_digest(given, f"Bearer {wanted}"):
                raise HTTPException(401, f"Send {TOKEN_ENV} as a Bearer token.")

        @made.post("/workers/{worker_id}/beat")
        async def beat(request: Request, worker_id: str, b: Beat) -> dict[str, Any]:
            guard(request)
            order = await self.store.beat(
                worker_id,
                seats=b.seats,
                active=b.active,
                draining=b.draining,
                jobs=b.jobs,
                uptime=b.uptime,
            )
            return {"stop": bool(order), "retire": order == "retire"}

        @made.post("/workers/{worker_id}/gone")
        async def gone(
            request: Request, worker_id: str, how: Exit | None = None
        ) -> dict[str, Any]:
            guard(request)
            await self.store.gone(worker_id)
            if how is not None:
                self.exited(worker_id, how)
            return {"ok": True}

        @made.get("/fleet")
        async def fleet(request: Request) -> dict[str, Any]:
            guard(request)
            return await self.snapshot()

        return made
