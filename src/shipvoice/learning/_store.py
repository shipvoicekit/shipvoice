"""Where suggestions are remembered between calls: suggestions and quotes, never transcripts."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Protocol, runtime_checkable

from shipvoice.learning._learn import Quote, Status, Suggestion

#: Where the default store keeps its file, as sqlite:///path or a plain path.
URL_ENV = "SHIPVOICE_LEARNING_URL"
DEFAULT_PATH = "learning.db"


@runtime_checkable
class Store(Protocol):
    """Keeps suggestions. Write your own to keep them in your database."""

    async def recent(self, limit: int) -> list[Suggestion]:
        """The newest suggestions, rejected ones included, so they are not
        suggested again."""
        ...

    async def add(self, suggestion: Suggestion) -> Suggestion:
        """Keep a new suggestion and return it with its id."""
        ...

    async def add_quote(self, id: str, quote: Quote) -> Suggestion | None:
        """Add a quote to a kept suggestion and return it, or None if it is gone."""
        ...

    async def decide(self, id: str, status: Status) -> None:
        """Mark a suggestion approved or rejected."""
        ...


_SCHEMA = """
create table if not exists suggestions (
    id integer primary key,
    question text not null,
    answer text not null,
    status text not null default 'open',
    needs_person integer not null default 0,
    updated real not null
);
create table if not exists quotes (
    suggestion integer not null references suggestions(id) on delete cascade,
    text text not null,
    call text not null default ''
);
"""


class SQLiteStore:
    """A SQLite file on this machine, from the standard library.

    Fine for one agent machine that keeps its disk. If your agent's container
    is replaced on each deploy, the file goes with it: use your own Store.
    """

    def __init__(self, path: str | None = None) -> None:
        url = path or os.environ.get(URL_ENV) or DEFAULT_PATH
        # Never put the URL in the message: it can hold a password.
        if "://" in url and not url.startswith("sqlite:///"):
            raise ValueError(
                "learning: SQLiteStore takes a sqlite:/// URL or a file path. "
                "For another database, pass Learner(store=...) your own Store."
            )
        self.path = url.removeprefix("sqlite:///")
        if self.path in ("", ":memory:") or self.path.startswith("file::memory:"):
            raise ValueError(
                "learning: an in-memory SQLite database keeps nothing between "
                "calls. Give a file path, or pass your own Store."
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
            "select question, answer, status, needs_person from suggestions where id = ?",
            (id,),
        ).fetchone()
        if row is None:
            return None
        quotes = tuple(
            Quote(text, call)
            for text, call in db.execute(
                "select text, call from quotes where suggestion = ? order by rowid",
                (id,),
            )
        )
        return Suggestion(row[0], row[1], quotes, str(id), row[2], bool(row[3]))

    def _recent(self, limit: int) -> list[Suggestion]:
        with self._connect() as db:
            ids = [
                r[0]
                for r in db.execute(
                    "select id from suggestions order by updated desc limit ?", (limit,)
                )
            ]
            return [s for i in ids if (s := self._read(db, i)) is not None]

    def _add(self, s: Suggestion) -> Suggestion:
        with self._connect() as db:
            cur = db.execute(
                "insert into suggestions (question, answer, status, needs_person, updated)"
                " values (?, ?, ?, ?, ?)",
                (s.question, s.answer, s.status, int(s.needs_person), time.time()),
            )
            id = int(cur.lastrowid or 0)
            db.executemany(
                "insert into quotes (suggestion, text, call) values (?, ?, ?)",
                [(id, q.text, q.call) for q in s.quotes],
            )
            kept = self._read(db, id)
        assert kept is not None
        return kept

    def _add_quote(self, id: str, quote: Quote) -> Suggestion | None:
        with self._connect() as db:
            cur = db.execute(
                "update suggestions set updated = ? where id = ?",
                (time.time(), int(id)),
            )
            if cur.rowcount == 0:
                return None
            db.execute(
                "insert into quotes (suggestion, text, call) values (?, ?, ?)",
                (int(id), quote.text, quote.call),
            )
            return self._read(db, int(id))

    def _decide(self, id: str, status: Status) -> None:
        with self._connect() as db:
            db.execute(
                "update suggestions set status = ? where id = ?", (status, int(id))
            )

    async def recent(self, limit: int) -> list[Suggestion]:
        return await asyncio.to_thread(self._recent, limit)

    async def add(self, suggestion: Suggestion) -> Suggestion:
        return await asyncio.to_thread(self._add, suggestion)

    async def add_quote(self, id: str, quote: Quote) -> Suggestion | None:
        return await asyncio.to_thread(self._add_quote, id, quote)

    async def decide(self, id: str, status: Status) -> None:
        await asyncio.to_thread(self._decide, id, status)
