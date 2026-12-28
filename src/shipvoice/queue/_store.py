"""Who has a seat and who is waiting, shared by every process that answers calls.

LiveKit runs each call in a process of its own, so a count kept in memory would
be one call long. ``open_store`` gives the shared place: a SQLite file for one
machine, or a Redis for several.

Every call, waiting or seated, holds its row on a lease. The call renews the
lease as it goes (``step``), so a process that dies loses its place by itself
``LEASE_S`` seconds later. ``step`` does all of it in one transaction: drop the
expired rows, renew this one, and seat it when its turn has come.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sqlite3
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from shipvoice.sdk.extras import require

ENV = "SHIPVOICE_QUEUE_URL"
# A call that says nothing for this long has lost its place.
LEASE_S = 10.0
RENEW_S = 3.0  # how often a seated call renews
POLL_S = 1.0  # how often a waiting call asks, which renews it too
PERSON_S = 4 * 3600.0  # a call with a person is forgotten after this, ended or not

State = Literal["waiting", "seated", "replaced"]


@dataclass(frozen=True)
class Call:
    """One call. ``id`` names it across a restarted job, so it keeps its place.

    A store keeps all of it, and gives it back in ``entries``.
    """

    id: str
    room: str = ""
    identity: str = ""
    name: str = ""
    number: str = ""


@dataclass(frozen=True)
class Place:
    """Where a call stands. ``position`` is 1 for the next in line, 0 once seated.

    ``replaced`` means another process answers this call now, after LiveKit
    restarted its job. ``joined_at`` is the store's own clock, in Unix seconds.
    """

    state: State
    position: int = 0
    joined_at: float = 0.0


@dataclass(frozen=True)
class Entry:
    """One row of the queue as the board reads it. Times are Unix seconds."""

    call: Call
    state: State
    position: int
    joined_at: float
    seated_at: float | None


@dataclass(frozen=True)
class Person:
    """A teammate a call rings or talks to, as another system told the queue."""

    call: Call
    person: str
    state: Literal["ringing", "with_person"]
    at: float


class Store(Protocol):
    """One queue's rows. Write one to keep the line in a place of your own.

    Every call's process has a store of its own, and they all work on the same
    rows. A waiting call runs ``step`` every second and a seated one every three,
    and a row nobody has renewed for ``LEASE_S`` seconds is gone.

    ``step`` counts the seats and takes one, so it must run alone on its queue: a
    transaction that locks the whole line, not the row. Without that, callers who
    arrive together all see the same free seat.

    Raise when the rows can't be reached, within a few seconds. The queue logs
    the error's type and asks again: a waiting caller goes on waiting, and a
    seated one goes on talking.

    ``shipvoice.queue.testing`` has the tests a store should pass.
    """

    async def step(
        self,
        call: Call,
        token: str,
        *,
        join: bool = False,
        seated: bool = False,
        since: float = 0.0,
    ) -> Place:
        """Renew ``call`` and seat it if a seat is free and its turn has come.

        ``join`` takes the row over from an earlier process of the same call.
        ``seated`` says the call is already talking: when its lease ran out, it
        gets its seat back even if that makes one too many, because a live
        conversation is never cut. ``since`` is when the call first joined, so
        one that lost its place while waiting gets it back, not the last one.

        ``replaced`` when the row carries another token and ``join`` is False.
        """

    async def leave(self, call_id: str, token: str) -> bool:
        """Free the row. False when it was gone or belongs to another process."""

    async def entries(self) -> list[Entry]:
        """Everyone seated, then everyone waiting in order."""

    async def set_person(self, call_id: str, person: Person | None) -> None:
        """Note who has a call outside the queue; None when it ended."""

    async def people(self) -> list[Person]:
        """Everyone noted with ``set_person``, oldest first."""

    async def aclose(self) -> None:
        """Let go of connections. The rows stay."""


OpenStore = Callable[[str, int], Store]


def open_store(name: str, seats: int, url: str | None = None) -> Store:
    """The store for a queue: ``url``, or ``SHIPVOICE_QUEUE_URL``, or a file on this machine."""
    found = url if url is not None else os.environ.get(ENV, "")
    if not found:
        return SQLiteStore(name, seats, _default_file())
    if found.startswith("sqlite:///"):
        return SQLiteStore(name, seats, Path(found.removeprefix("sqlite:///")))
    if found.startswith(("redis://", "rediss://", "unix://")):
        return RedisStore(name, seats, found)
    raise ValueError(f"{ENV} must start with redis://, rediss:// or sqlite:///")


def _default_file() -> Path:
    # The rows hold callers' numbers, so the folder is this user's alone.
    uid = os.getuid() if hasattr(os, "getuid") else 0
    folder = Path(tempfile.gettempdir()) / f"shipvoice-queue-{uid}"
    folder.mkdir(mode=0o700, exist_ok=True)
    if hasattr(os, "getuid") and (folder.is_symlink() or folder.stat().st_uid != uid):
        raise PermissionError(f"{folder} belongs to another user. Set {ENV}.")
    return folder / "queue.db"


_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    queue TEXT NOT NULL,
    id TEXT NOT NULL,
    token TEXT NOT NULL,
    call TEXT NOT NULL,
    joined_at REAL NOT NULL,
    seated_at REAL,
    expires_at REAL NOT NULL,
    UNIQUE (queue, id)
)
"""
_PEOPLE = """
CREATE TABLE IF NOT EXISTS people (
    queue TEXT NOT NULL,
    id TEXT NOT NULL,
    at REAL NOT NULL,
    person TEXT NOT NULL,
    PRIMARY KEY (queue, id)
)
"""


class SQLiteStore:
    """One machine: a file every call's process opens."""

    def __init__(
        self, name: str, seats: int, path: Path, lease_s: float = LEASE_S
    ) -> None:
        self._name, self._seats, self._path = name, seats, path
        self._lease_s = lease_s

    @contextlib.contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=5, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(_SCHEMA)
                db.execute(_PEOPLE)
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    async def step(
        self,
        call: Call,
        token: str,
        *,
        join: bool = False,
        seated: bool = False,
        since: float = 0.0,
    ) -> Place:
        return await asyncio.to_thread(self._step, call, token, join, seated, since)

    def _step(
        self, call: Call, token: str, join: bool, seated: bool, since: float
    ) -> Place:
        with self._write() as db:
            now = time.time()
            # This call's own row is kept: being late is not the same as being gone.
            db.execute(
                "DELETE FROM calls WHERE queue = ? AND expires_at < ? AND id != ?",
                (self._name, now, call.id),
            )
            row = db.execute(
                "SELECT token, seated_at, joined_at FROM calls WHERE queue = ? AND id = ?",
                (self._name, call.id),
            ).fetchone()
            if row and row[0] != token and not join:
                return Place("replaced")
            joined = row[2] if row else since or now
            if row:
                db.execute(
                    "UPDATE calls SET token = ?, expires_at = ? WHERE queue = ? AND id = ?",
                    (token, now + self._lease_s, self._name, call.id),
                )
            else:
                db.execute(
                    "INSERT INTO calls (queue, id, token, call, joined_at, seated_at,"
                    " expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        self._name,
                        call.id,
                        token,
                        json.dumps(asdict(call)),
                        joined,
                        now if seated else None,
                        now + self._lease_s,
                    ),
                )
            if seated or (row and row[1] is not None):
                return Place("seated", 0, joined)
            line = [
                found
                for (found,) in db.execute(
                    "SELECT id FROM calls WHERE queue = ? AND seated_at IS NULL ORDER BY joined_at, seq",
                    (self._name,),
                )
            ]
            (taken,) = db.execute(
                "SELECT count(*) FROM calls WHERE queue = ? AND seated_at IS NOT NULL",
                (self._name,),
            ).fetchone()
            position = line.index(call.id) + 1
            if position <= self._seats - taken:
                db.execute(
                    "UPDATE calls SET seated_at = ? WHERE queue = ? AND id = ?",
                    (now, self._name, call.id),
                )
                return Place("seated", 0, joined)
            return Place("waiting", position, joined)

    async def leave(self, call_id: str, token: str) -> bool:
        return await asyncio.to_thread(self._leave, call_id, token)

    def _leave(self, call_id: str, token: str) -> bool:
        with self._write() as db:
            done = db.execute(
                "DELETE FROM calls WHERE queue = ? AND id = ? AND token = ?",
                (self._name, call_id, token),
            )
            return done.rowcount > 0

    async def entries(self) -> list[Entry]:
        return await asyncio.to_thread(self._entries)

    def _entries(self) -> list[Entry]:
        with self._write() as db:
            rows = db.execute(
                "SELECT call, joined_at, seated_at FROM calls"
                " WHERE queue = ? AND expires_at >= ? ORDER BY joined_at, seq",
                (self._name, time.time()),
            ).fetchall()
        return _ordered([(Call(**json.loads(raw)), j, s) for raw, j, s in rows])

    async def set_person(self, call_id: str, person: Person | None) -> None:
        await asyncio.to_thread(self._set_person, call_id, person)

    def _set_person(self, call_id: str, person: Person | None) -> None:
        with self._write() as db:
            db.execute(
                "DELETE FROM people WHERE queue = ? AND (id = ? OR at < ?)",
                (self._name, call_id, time.time() - PERSON_S),
            )
            if person:
                db.execute(
                    "INSERT INTO people VALUES (?, ?, ?, ?)",
                    (self._name, call_id, person.at, json.dumps(asdict(person))),
                )

    async def people(self) -> list[Person]:
        return await asyncio.to_thread(self._people)

    def _people(self) -> list[Person]:
        with self._write() as db:
            rows = db.execute(
                "SELECT person FROM people WHERE queue = ?", (self._name,)
            ).fetchall()
        return _current([raw for (raw,) in rows])

    async def aclose(self) -> None:
        return None


def _ordered(rows: list[tuple[Call, float, float | None]]) -> list[Entry]:
    talking = [Entry(c, "seated", 0, j, s) for c, j, s in rows if s]
    line = [(c, j) for c, j, s in rows if not s]
    return talking + [
        Entry(c, "waiting", n, j, None) for n, (c, j) in enumerate(line, start=1)
    ]


def _current(raws: list[str]) -> list[Person]:
    """The people still worth showing: an 'ended' that never came ages out."""
    found = [json.loads(raw) for raw in raws]
    return [
        Person(**{**row, "call": Call(**row["call"])})
        for row in sorted(found, key=lambda row: float(row["at"]))
        if row["at"] > time.time() - PERSON_S
    ]


# KEYS: calls (hash id -> JSON), leases (zset id -> expiry), line (zset id -> joined at),
# seated (zset id -> seated at). All share one hash tag, so a Redis
# Cluster keeps them on one node. The time is Redis's own: servers' clocks differ.
_STEP = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local id, token, join, talking = ARGV[1], ARGV[2], ARGV[3] == '1', ARGV[4] == '1'
local seats, lease, since = tonumber(ARGV[5]), tonumber(ARGV[6]), tonumber(ARGV[8])
for _, gone in ipairs(redis.call('ZRANGEBYSCORE', KEYS[2], '-inf', '(' .. now)) do
  if gone ~= id then
    redis.call('HDEL', KEYS[1], gone)
    for k = 2, 4 do redis.call('ZREM', KEYS[k], gone) end
  end
end
local raw = redis.call('HGET', KEYS[1], id)
local row
if raw then
  row = cjson.decode(raw)
  if row.token ~= token and not join then return {'replaced', 0, '0'} end
else
  row = cjson.decode(ARGV[7])
  -- As text: Lua numbers lose the microseconds on the way out.
  row.joined_at = string.format('%.6f', since > 0 and since or now)
  if not talking then redis.call('ZADD', KEYS[3], row.joined_at, id) end
end
row.token = token
redis.call('HSET', KEYS[1], id, cjson.encode(row))
redis.call('ZADD', KEYS[2], now + lease, id)
if redis.call('ZSCORE', KEYS[4], id) then return {'seated', 0, row.joined_at} end
local position = 0
if not talking then
  position = redis.call('ZRANK', KEYS[3], id) + 1
  if position > seats - redis.call('ZCARD', KEYS[4]) then return {'waiting', position, row.joined_at} end
end
redis.call('ZREM', KEYS[3], id)
redis.call('ZADD', KEYS[4], now, id)
return {'seated', 0, row.joined_at}
"""

_LEAVE = """
local raw = redis.call('HGET', KEYS[1], ARGV[1])
if not raw or cjson.decode(raw).token ~= ARGV[2] then return 0 end
redis.call('HDEL', KEYS[1], ARGV[1])
for k = 2, 4 do redis.call('ZREM', KEYS[k], ARGV[1]) end
return 1
"""

_ENTRIES = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local out = {}
for _, key in ipairs({KEYS[4], KEYS[3]}) do
  for _, id in ipairs(redis.call('ZRANGE', key, 0, -1)) do
    local ends = redis.call('ZSCORE', KEYS[2], id)
    if ends and tonumber(ends) >= now then
      out[#out + 1] = {redis.call('HGET', KEYS[1], id), redis.call('ZSCORE', KEYS[4], id) or ''}
    end
  end
end
return out
"""


class RedisStore:
    """Several machines: one Redis or Valkey they all reach."""

    def __init__(
        self, name: str, seats: int, url: str, lease_s: float = LEASE_S
    ) -> None:
        require("queue", "The call queue", "redis")
        from redis.asyncio import Redis

        self._seats, self._lease_s = seats, lease_s
        self._redis: Any = Redis.from_url(
            url, decode_responses=True, socket_timeout=3.0, socket_connect_timeout=3.0
        )
        prefix = f"shipvoice:queue:{{{name}}}:"
        self._people_key = prefix + "people"
        self._keys = [prefix + part for part in ("calls", "leases", "line", "seated")]
        self._step = self._redis.register_script(_STEP)
        self._leave = self._redis.register_script(_LEAVE)
        self._entries = self._redis.register_script(_ENTRIES)

    async def step(
        self,
        call: Call,
        token: str,
        *,
        join: bool = False,
        seated: bool = False,
        since: float = 0.0,
    ) -> Place:
        state, position, joined = await self._step(
            keys=self._keys,
            args=[
                call.id,
                token,
                int(join),
                int(seated),
                self._seats,
                self._lease_s,
                json.dumps({"call": asdict(call)}),
                since,
            ],
        )
        return Place(state, int(position), float(joined))

    async def leave(self, call_id: str, token: str) -> bool:
        return bool(await self._leave(keys=self._keys, args=[call_id, token]))

    async def entries(self) -> list[Entry]:
        rows = []
        for raw, seated_at in await self._entries(keys=self._keys):
            row = json.loads(raw)
            since = float(seated_at) if seated_at else None
            rows.append((Call(**row["call"]), float(row["joined_at"]), since))
        return _ordered(rows)

    async def set_person(self, call_id: str, person: Person | None) -> None:
        if person is None:
            await self._redis.hdel(self._people_key, call_id)
            return
        await self._redis.hset(self._people_key, call_id, json.dumps(asdict(person)))
        await self._redis.expire(self._people_key, int(PERSON_S))

    async def people(self) -> list[Person]:
        return _current(await self._redis.hvals(self._people_key))

    async def aclose(self) -> None:
        await self._redis.aclose()
