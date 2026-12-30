"""Where suggestions are remembered between calls: suggestions and quotes, never transcripts."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any, Protocol, runtime_checkable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from shipvoice.learning._learn import Quote, Status, Suggestion

#: Where suggestions are kept: sqlite:///path, a plain path, or postgresql://...
URL_ENV = "SHIPVOICE_LEARNING_URL"
DEFAULT_PATH = "learning.db"


@runtime_checkable
class Store(Protocol):
    """Keeps suggestions. Write your own to keep them in your database."""

    async def recent(
        self, limit: int, status: Status | None = None
    ) -> list[Suggestion]:
        """The newest suggestions, or only those with this status. Without one,
        rejected ones are included, so they are not suggested again."""
        ...

    async def add(self, suggestion: Suggestion) -> Suggestion:
        """Keep a new suggestion and return it with its id. If the same question
        is already kept, whatever its status, add to that one as ``add_quote``
        does and return it instead."""
        ...

    async def add_quote(
        self, id: str, quote: Quote, answer: str = ""
    ) -> Suggestion | None:
        """Add a quote to a kept suggestion and return it, or None if it is gone.
        An answer fills in an ``unanswered`` one, which becomes ``open``. It
        never replaces an answer that is already there: on an ``approved`` one, a
        different answer is kept as ``newer`` until a person decides."""
        ...

    async def decide(
        self, id: str, status: Status, answer: str | None = None
    ) -> Suggestion | None:
        """Approve or reject a suggestion, with a person's own answer if given,
        and return it, or None if it is gone. ``newer`` is cleared: to take it,
        pass it as the answer. Raises ValueError, changing nothing, when the
        answer to approve is missing or still holds a mask."""
        ...


def _approvable(kept: Suggestion | None) -> None:
    """Called before the change is committed, so raising undoes it."""
    if kept is not None and kept.status == "approved" and kept.needs_person:
        raise ValueError(
            "learning: an answer that is empty or still holds a mask cannot be "
            "approved. Give the whole answer: decide(id, 'approved', '...')."
        )


_SCHEMA = """
create table if not exists suggestions (
    id integer primary key,
    question text not null,
    answer text not null,
    status text not null default 'open',
    newer text not null default '',
    updated real not null
);
create table if not exists quotes (
    suggestion integer not null references suggestions(id) on delete cascade,
    text text not null,
    call text not null default '',
    speaker text not null default 'teammate'
);
create index if not exists quotes_suggestion on quotes (suggestion);
"""


class SQLiteStore:
    """A SQLite file on this machine, from the standard library.

    Fine for one agent machine that keeps its disk. If your agent's container
    is replaced on each deploy, the file goes with it: use Postgres.
    """

    def __init__(self, path: str | None = None) -> None:
        url = path or os.environ.get(URL_ENV) or DEFAULT_PATH
        # Never put the URL in the message: it can hold a password.
        if "://" in url and not url.startswith("sqlite:///"):
            raise ValueError(
                "learning: suggestions are kept in a sqlite:/// file or a "
                "postgresql:// database. For another one, pass your own Store."
            )
        self.path = url.removeprefix("sqlite:///")
        if self.path in ("", ":memory:") or self.path.startswith("file::memory:"):
            raise ValueError(
                "learning: an in-memory SQLite database keeps nothing between "
                "calls. Give a file path or a postgresql:// URL, or pass your own Store."
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("pragma foreign_keys = on")
            db.executescript(_SCHEMA)
            with db:  # one transaction: committed, or rolled back on an error
                yield db
        finally:
            db.close()

    def _read(self, db: sqlite3.Connection, id: int) -> Suggestion | None:
        row = db.execute(
            "select question, answer, status, newer from suggestions where id = ?",
            (id,),
        ).fetchone()
        if row is None:
            return None
        quotes = tuple(
            Quote(*q)
            for q in db.execute(
                "select text, call, speaker from quotes where suggestion = ? order by rowid",
                (id,),
            )
        )
        return Suggestion(row[0], row[1], quotes, str(id), row[2], row[3])

    def _recent(self, limit: int, status: Status | None) -> list[Suggestion]:
        with self._connect() as db:
            ids = [
                r[0]
                for r in db.execute(
                    "select id from suggestions where ? is null or status = ?"
                    " order by updated desc, id desc limit ?",
                    (status, status, limit),
                )
            ]
            return [s for i in ids if (s := self._read(db, i)) is not None]

    def _add(self, s: Suggestion) -> Suggestion:
        with self._connect() as db:
            db.execute("begin immediate")  # nobody else adds it in between
            same = db.execute(
                "select id from suggestions where lower(question) = lower(?)",
                (s.question,),
            ).fetchone()
            if same is not None:
                for q in s.quotes:
                    self._hear(db, same[0], q, s.answer)
                kept = self._read(db, same[0])
                assert kept is not None
                return kept
            cur = db.execute(
                "insert into suggestions (question, answer, status, updated)"
                " values (?, ?, ?, ?)",
                (s.question, s.answer, s.status, time.time()),
            )
            id = int(cur.lastrowid or 0)
            db.executemany(
                "insert into quotes (suggestion, text, call, speaker) values (?, ?, ?, ?)",
                [(id, q.text, q.call, q.speaker) for q in s.quotes],
            )
            kept = self._read(db, id)
        assert kept is not None
        return kept

    def _hear(self, db: sqlite3.Connection, id: int, q: Quote, answer: str) -> bool:
        cur = db.execute(
            "update suggestions set updated = ? where id = ?", (time.time(), id)
        )
        if cur.rowcount == 0:
            return False
        db.execute(
            "insert into quotes (suggestion, text, call, speaker) values (?, ?, ?, ?)",
            (id, q.text, q.call, q.speaker),
        )
        if answer:
            db.execute(
                "update suggestions set answer = ?, status = 'open'"
                " where id = ? and status = 'unanswered'",
                (answer, id),
            )
            db.execute(
                "update suggestions set newer = ?"
                " where id = ? and status = 'approved' and answer <> ?",
                (answer, id, answer),
            )
        return True

    def _add_quote(self, id: str, quote: Quote, answer: str) -> Suggestion | None:
        with self._connect() as db:
            self._hear(db, int(id), quote, answer)
            return self._read(db, int(id))

    def _decide(self, id: str, status: Status, answer: str | None) -> Suggestion | None:
        with self._connect() as db:
            db.execute(
                "update suggestions set status = ?, answer = coalesce(?, answer), newer = ''"
                " where id = ?",
                (status, answer, int(id)),
            )
            kept = self._read(db, int(id))
            _approvable(kept)
            return kept

    async def recent(
        self, limit: int, status: Status | None = None
    ) -> list[Suggestion]:
        return await asyncio.to_thread(self._recent, limit, status)

    async def add(self, suggestion: Suggestion) -> Suggestion:
        return await asyncio.to_thread(self._add, suggestion)

    async def add_quote(
        self, id: str, quote: Quote, answer: str = ""
    ) -> Suggestion | None:
        return await asyncio.to_thread(self._add_quote, id, quote, answer)

    async def decide(
        self, id: str, status: Status, answer: str | None = None
    ) -> Suggestion | None:
        return await asyncio.to_thread(self._decide, id, status, answer)


_PG_SCHEMA = """
create table if not exists shipvoice_learning_suggestions (
    id bigint generated always as identity primary key,
    question text not null,
    answer text not null,
    status text not null default 'open',
    newer text not null default '',
    updated timestamptz not null default clock_timestamp()
);
create table if not exists shipvoice_learning_quotes (
    id bigint generated always as identity primary key,
    suggestion bigint not null
        references shipvoice_learning_suggestions(id) on delete cascade,
    text text not null,
    call text not null default '',
    speaker text not null default 'teammate'
);
create index if not exists shipvoice_learning_quotes_suggestion
    on shipvoice_learning_quotes (suggestion);
"""
#: Held while the tables are made, so two agents starting at once don't collide.
_PG_LOCK = 7450_1130


class PostgresStore:
    """Two tables in your Postgres, made on first use. Every agent machine
    shares them, and they outlive a deploy."""

    def __init__(self, url: str) -> None:
        # channel_binding is libpq's: asyncpg would send it to the server, which
        # refuses it. Neon puts it in the URL it gives you.
        parts = urlsplit(url)
        query = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k != "channel_binding"
        ]
        self._url = urlunsplit(parts._replace(query=urlencode(query)))
        self._ready = False

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[Any]:
        import asyncpg

        # No statement cache: a pooler such as PgBouncer hands each
        # transaction to another connection. One connection per use: it is
        # needed once or twice a call, from a process that ends with it.
        db = await asyncpg.connect(self._url, timeout=10, statement_cache_size=0)
        try:
            # Look before making the tables: each call is a new process, and
            # must not wait for the others' lock or need the right to create.
            if not self._ready and not await db.fetchval(
                "select to_regclass('shipvoice_learning_quotes') is not null"
            ):
                async with db.transaction():
                    await db.execute("select pg_advisory_xact_lock($1)", _PG_LOCK)
                    await db.execute(_PG_SCHEMA)
            self._ready = True
            async with db.transaction():
                yield db
        finally:
            await db.close()

    async def _read(self, db: Any, ids: list[int]) -> list[Suggestion]:
        rows = await db.fetch(
            "select id, question, answer, status, newer"
            " from shipvoice_learning_suggestions"
            " where id = any($1::bigint[])",
            ids,
        )
        quotes: dict[int, list[Quote]] = {i: [] for i in ids}
        for q in await db.fetch(
            "select suggestion, text, call, speaker from shipvoice_learning_quotes"
            " where suggestion = any($1::bigint[]) order by id",
            ids,
        ):
            quotes[q["suggestion"]].append(Quote(q["text"], q["call"], q["speaker"]))
        kept = {
            r["id"]: Suggestion(
                r["question"],
                r["answer"],
                tuple(quotes[r["id"]]),
                str(r["id"]),
                r["status"],
                r["newer"],
            )
            for r in rows
        }
        return [kept[i] for i in ids if i in kept]

    async def _hear(self, db: Any, id: int, q: Quote, answer: str) -> bool:
        found = await db.fetchval(
            "update shipvoice_learning_suggestions set updated = clock_timestamp()"
            " where id = $1 returning id",
            id,
        )
        if found is None:
            return False
        await self._quote(db, id, q)
        if answer:
            await db.execute(
                "update shipvoice_learning_suggestions set answer = $2, status = 'open'"
                " where id = $1 and status = 'unanswered'",
                id,
                answer,
            )
            await db.execute(
                "update shipvoice_learning_suggestions set newer = $2"
                " where id = $1 and status = 'approved' and answer <> $2",
                id,
                answer,
            )
        return True

    async def _quote(self, db: Any, id: int, q: Quote) -> None:
        await db.execute(
            "insert into shipvoice_learning_quotes (suggestion, text, call, speaker)"
            " values ($1, $2, $3, $4)",
            id,
            q.text,
            q.call,
            q.speaker,
        )

    async def recent(
        self, limit: int, status: Status | None = None
    ) -> list[Suggestion]:
        async with self._connect() as db:
            rows = await db.fetch(
                "select id from shipvoice_learning_suggestions"
                " where $1::text is null or status = $1"
                " order by updated desc, id desc limit $2",
                status,
                limit,
            )
            return await self._read(db, [r["id"] for r in rows])

    async def add(self, suggestion: Suggestion) -> Suggestion:
        s = suggestion
        async with self._connect() as db:
            # Nobody else adds the same question in between.
            await db.execute(
                "select pg_advisory_xact_lock(hashtextextended(lower($1), $2))",
                s.question,
                _PG_LOCK,
            )
            same = await db.fetchval(
                "select id from shipvoice_learning_suggestions"
                " where lower(question) = lower($1) order by id limit 1",
                s.question,
            )
            if same is not None:
                for q in s.quotes:
                    await self._hear(db, same, q, s.answer)
                return (await self._read(db, [same]))[0]
            id = await db.fetchval(
                "insert into shipvoice_learning_suggestions (question, answer, status)"
                " values ($1, $2, $3) returning id",
                s.question,
                s.answer,
                s.status,
            )
            for q in s.quotes:
                await self._quote(db, id, q)
            [kept] = await self._read(db, [id])
            return kept

    async def add_quote(
        self, id: str, quote: Quote, answer: str = ""
    ) -> Suggestion | None:
        async with self._connect() as db:
            if not await self._hear(db, int(id), quote, answer):
                return None
            return (await self._read(db, [int(id)]))[0]

    async def decide(
        self, id: str, status: Status, answer: str | None = None
    ) -> Suggestion | None:
        async with self._connect() as db:
            await db.execute(
                "update shipvoice_learning_suggestions"
                " set status = $2, answer = coalesce($3::text, answer), newer = ''"
                " where id = $1",
                int(id),
                status,
                answer,
            )
            rows = await self._read(db, [int(id)])
            kept = rows[0] if rows else None
            _approvable(kept)
            return kept


def open_store(url: str | None = None) -> Store:
    """The store for a URL: Postgres for postgresql://, else a SQLite file.
    Without one, ``SHIPVOICE_LEARNING_URL``, else learning.db right here."""
    url = url or os.environ.get(URL_ENV) or DEFAULT_PATH
    if url.startswith(("postgresql://", "postgres://")):
        return PostgresStore(url)
    return SQLiteStore(url)
