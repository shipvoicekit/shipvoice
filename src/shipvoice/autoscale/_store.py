"""The fleet's records, in SQLite (one backend) or Postgres (several replicas).

Two tables: one row per worker (booting ones too, until their first beat) and the recent
calls workers took. Every method is one transaction under one lock, and reads the clock
inside it: SQLite's ``BEGIN IMMEDIATE`` and the machine's clock, or a Postgres advisory lock
per fleet and Postgres's own clock, so replicas agree on who is silent and nothing is
started twice.

The rows are soft state: workers send their seats every beat, so a lost database fills
again within a second or two.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import sqlite3
import tempfile
import time
from collections.abc import AsyncIterator, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from shipvoice.sdk.extras import require

from ._fleet import Plan, Policy, Worker, arrival_rate, decide

DB_ENV = "SHIPVOICE_AUTOSCALE_DB"
STALE_S = 10.0  # a worker silent this long is gone
# stop_asked: 0 = no, STOP = stop once it has no call, RETIRE = drain now (finish live calls)
STOP = 1
RETIRE = 2


class Tx(Protocol):
    """One locked transaction: SQL with ? for each value, and the store's clock."""

    now: float

    async def rows(self, sql: str, *args: object) -> list[dict[str, Any]]: ...

    async def run(self, sql: str, *args: object) -> int: ...


@dataclass(frozen=True)
class Step:
    """One decision: the plan, the ids of the workers to start, the rate it used."""

    plan: Plan
    start: list[str]
    rate: float
    workers: list[Worker]


def _worker(row: dict[str, Any]) -> Worker:
    return Worker(
        id=row["id"],
        seats=int(row["seats"]),
        active=int(row["active"]),
        booting=row["beat_at"] is None,
        draining=bool(row["draining"]) or int(row["stop_asked"]) == RETIRE,
        started_at=float(row["started_at"]),
        idle_since=row["idle_since"],
    )


class Store:
    """One fleet's rows. Every method is one transaction."""

    def __init__(self, fleet: str) -> None:
        self.fleet = fleet

    def tx(self) -> contextlib.AbstractAsyncContextManager[Tx]:
        raise NotImplementedError

    async def open(self) -> None:
        return None

    async def aclose(self) -> None:
        return None

    async def beat(
        self,
        worker_id: str,
        *,
        seats: int,
        active: int,
        draining: bool,
        jobs: Sequence[str] = (),
        uptime: float | None = None,
    ) -> str:
        """A worker's report. ``"stop"``: stop now (asked to, and no call); ``"retire"``:
        drain now, finishing the live calls; ``""``: keep going. ``uptime``, the worker's
        own age in seconds, sets its start time, so a lost database does not make an old
        worker young again. A worker with no seats (a front door) is not part of the
        fleet: only its arrivals count."""
        async with self.tx() as tx:
            await self._arrived(tx, jobs)
            if seats == 0:
                return ""
            found = await tx.rows(
                "SELECT idle_since, stop_asked FROM shipvoice_autoscale_workers"
                " WHERE fleet = ? AND id = ?",
                self.fleet, worker_id,
            )  # fmt: skip
            asked = int(found[0]["stop_asked"]) if found else 0
            started = tx.now - uptime if uptime is not None else None
            if asked == RETIRE:
                order = "retire"
            elif asked == STOP and active == 0:
                order = "stop"
            else:
                order = ""
            if asked == STOP and active:
                # a call landed after the stop was decided: the seats may be needed, so
                # the next decision looks at this worker again
                asked = 0
            if active:
                idle_since = None
            elif found and found[0]["idle_since"] is not None:
                idle_since = found[0]["idle_since"]
            else:
                idle_since = tx.now
            if found:
                await tx.run(
                    "UPDATE shipvoice_autoscale_workers SET seats = ?, active = ?,"
                    " draining = ?, idle_since = ?, beat_at = ?, stop_asked = ?,"
                    " started_at = COALESCE(?, started_at)"
                    " WHERE fleet = ? AND id = ?",
                    seats, active, int(draining or bool(order)), idle_since, tx.now,
                    asked, started, self.fleet, worker_id,
                )  # fmt: skip
            else:
                await tx.run(
                    "INSERT INTO shipvoice_autoscale_workers (fleet, id, seats, active,"
                    " draining, started_at, idle_since, beat_at, stop_asked)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)",
                    self.fleet, worker_id, seats, active, int(draining),
                    tx.now if started is None else started, idle_since, tx.now,
                )  # fmt: skip
            return order

    async def _arrived(self, tx: Tx, jobs: Sequence[str]) -> None:
        for job in jobs:
            await tx.run(
                "INSERT INTO shipvoice_autoscale_arrivals (fleet, job, at)"
                " VALUES (?, ?, ?) ON CONFLICT (fleet, job) DO NOTHING",
                self.fleet, job, tx.now,
            )  # fmt: skip

    async def gone(self, worker_id: str) -> None:
        async with self.tx() as tx:
            await tx.run(
                "DELETE FROM shipvoice_autoscale_workers WHERE fleet = ? AND id = ?",
                self.fleet, worker_id,
            )  # fmt: skip

    async def step(self, policy: Policy, new_id: Any) -> Step:
        """Drop the silent and the boots that timed out, decide, and record the decision
        (booting rows for the workers to start, stop requests) in the same transaction."""
        boot_timeout = max(4 * policy.boot_s, 120.0)
        async with self.tx() as tx:
            now = tx.now
            await tx.run(
                "DELETE FROM shipvoice_autoscale_workers WHERE fleet = ? AND ("
                " (beat_at IS NOT NULL AND beat_at < ?)"
                " OR (beat_at IS NULL AND started_at < ?))",
                self.fleet, now - STALE_S, now - boot_timeout,
            )  # fmt: skip
            await tx.run(
                "DELETE FROM shipvoice_autoscale_arrivals WHERE fleet = ? AND at < ?",
                self.fleet, now - 2 * policy.rate_window_s,
            )  # fmt: skip
            workers = [
                _worker(r)
                for r in await tx.rows(
                    "SELECT * FROM shipvoice_autoscale_workers WHERE fleet = ?",
                    self.fleet,
                )
            ]
            times = [
                float(r["at"])
                for r in await tx.rows(
                    "SELECT at FROM shipvoice_autoscale_arrivals WHERE fleet = ?",
                    self.fleet,
                )
            ]
            rate = arrival_rate(times, now, policy.rate_window_s)
            plan = decide(workers, policy, rate, now)
            start = [str(new_id()) for _ in range(plan.spawn)]
            for wid in start:
                await tx.run(
                    "INSERT INTO shipvoice_autoscale_workers (fleet, id, seats, active,"
                    " draining, started_at, idle_since, beat_at, stop_asked)"
                    " VALUES (?, ?, ?, 0, 0, ?, ?, NULL, 0)",
                    self.fleet, wid, policy.seats, now, now,
                )  # fmt: skip
            for wid, asked in [(w, STOP) for w in plan.stop] + [
                (w, RETIRE) for w in plan.retire
            ]:
                await tx.run(
                    "UPDATE shipvoice_autoscale_workers SET stop_asked = ?"
                    " WHERE fleet = ? AND id = ?",
                    asked, self.fleet, wid,
                )  # fmt: skip
            return Step(plan, start, rate, workers)

    async def workers(self) -> list[Worker]:
        async with self.tx() as tx:
            return [
                _worker(r)
                for r in await tx.rows(
                    "SELECT * FROM shipvoice_autoscale_workers WHERE fleet = ?"
                    " ORDER BY started_at",
                    self.fleet,
                )
            ]


_TABLES = """
CREATE TABLE IF NOT EXISTS shipvoice_autoscale_workers (
    fleet TEXT NOT NULL, id TEXT NOT NULL, seats INTEGER NOT NULL,
    active INTEGER NOT NULL, draining INTEGER NOT NULL, started_at {real} NOT NULL,
    idle_since {real}, beat_at {real}, stop_asked INTEGER NOT NULL,
    PRIMARY KEY (fleet, id));
CREATE TABLE IF NOT EXISTS shipvoice_autoscale_arrivals (
    fleet TEXT NOT NULL, job TEXT NOT NULL, at {real} NOT NULL, PRIMARY KEY (fleet, job));
"""


# ---- SQLite: one backend ----


class _SQLiteTx:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db, self.now = db, time.time()

    async def rows(self, sql: str, *args: object) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    async def run(self, sql: str, *args: object) -> int:
        return self.db.execute(sql, args).rowcount


class SQLiteStore(Store):
    """One backend: a file. BEGIN IMMEDIATE is the lock."""

    def __init__(self, fleet: str, path: Path) -> None:
        super().__init__(fleet)
        self._path = path
        self._lock = asyncio.Lock()

    @contextlib.asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        # A few small statements on a local file: done on the loop, one at a time.
        async with self._lock:
            with self._connect() as db:
                yield _SQLiteTx(db)

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    async def open(self) -> None:
        db = sqlite3.connect(self._path, timeout=5)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_TABLES.format(real="REAL"))
        finally:
            db.close()


# ---- Postgres: several backend replicas ----


class _PostgresTx:
    def __init__(self, db: Any, now: float) -> None:
        self.db, self.now = db, now

    async def rows(self, sql: str, *args: object) -> list[dict[str, Any]]:
        cursor = await self.db.execute(sql.replace("?", "%s"), args)
        return list(await cursor.fetchall()) if cursor.description else []

    async def run(self, sql: str, *args: object) -> int:
        cursor = await self.db.execute(sql.replace("?", "%s"), args)
        return int(cursor.rowcount)


class PostgresStore(Store):
    """Any number of backend replicas. One advisory lock per fleet; Postgres's clock."""

    def __init__(self, fleet: str, url: str) -> None:
        super().__init__(fleet)
        require("autoscale", "Autoscale's Postgres store", "psycopg_pool")
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            url, min_size=1, max_size=10, open=False, timeout=5,
            kwargs={"row_factory": dict_row, "autocommit": False, "client_encoding": "utf8"},
        )  # fmt: skip

    @contextlib.asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        async with self._pool.connection() as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (f"shipvoice-autoscale:{self.fleet}",),
            )
            cursor = await db.execute(
                "SELECT extract(epoch FROM clock_timestamp()) AS now"
            )
            row: Any = await cursor.fetchone()
            yield _PostgresTx(db, float(row["now"]))

    async def open(self) -> None:
        await self._pool.open()
        async with self._pool.connection() as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtext('shipvoice-autoscale'))"
            )
            await db.execute(_TABLES.format(real="double precision"))

    async def aclose(self) -> None:
        await self._pool.close()


def open_store(fleet: str, url: str | None = None) -> Store:
    """``url``, or SHIPVOICE_AUTOSCALE_DB, or a file on this machine."""
    found = url if url is not None else os.environ.get(DB_ENV, "")
    if not found:
        return SQLiteStore(fleet, _default_file())
    if found.startswith("sqlite:///"):
        return SQLiteStore(fleet, Path(found.removeprefix("sqlite:///")))
    if found.startswith(("postgresql://", "postgres://")):
        return PostgresStore(fleet, found)
    raise ValueError(f"{DB_ENV} must start with postgresql:// or sqlite:///")


def _default_file() -> Path:
    uid = os.getuid() if hasattr(os, "getuid") else 0
    folder = Path(tempfile.gettempdir()) / f"shipvoice-autoscale-{uid}"
    folder.mkdir(mode=0o700, exist_ok=True)
    return folder / "autoscale.db"
