"""Who has a seat, who waits, and who gets a callback: the queue's records and decisions.

The backend keeps them, and only the backend decides. An agent asks (``join``, then a
``beat`` every two seconds) and does what the answer says. Every decision runs in one
transaction that holds the queue's lock, so any number of backend workers can answer at
once and two of them never give out the same seat.

Postgres (``postgresql://...``) for production and several workers; a SQLite file
(``sqlite:///...``, the default) for one machine while you build.

Seats in use are the seated calls plus the callbacks being dialed: a callback holds its
seat while it rings. Next in line is the oldest of the waiting calls (by when they
arrived) and the callbacks still to dial (by when that caller first arrived), so a
caller who took a callback keeps their place.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import sqlite3
import tempfile
import time
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from shipvoice.sdk.extras import require

from ._hours import Hours, blocked, e164, spoken_time

DB_ENV = "SHIPVOICE_QUEUE_DB"
LEASE_S = 10.0  # a call that stops beating this long loses its seat or place
BEAT_S = 2.0  # how often an agent beats, waiting or talking
PERSON_S = 4 * 3600.0  # a call with a person is forgotten after this, ended or not
CLOSED_PRESS_S = 60.0  # after the closed line or a key: time to press 1 or key on
FAR_OPENING_S = 14 * 86400.0  # closed longer than this: no callback promised
PURGE_EVERY_S = 60.0  # how often sweep() deletes rows older than the rules keep

State = Literal["waiting", "seated", "gone"]


@dataclass(frozen=True)
class Call:
    """One call. ``id`` names it across a restarted job, so it keeps its place."""

    id: str
    room: str = ""
    identity: str = ""
    name: str = ""
    number: str = ""


@dataclass(frozen=True)
class Entry:
    """One row of the queue as the board reads it. Times are Unix seconds."""

    call: Call
    state: Literal["waiting", "seated"]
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


@dataclass(frozen=True)
class Booked:
    """A callback still to make: waiting for a seat, or ringing now."""

    id: int
    call: Call
    state: Literal["pending", "dialing"]
    first_arrived: float
    tries: int


@dataclass
class Rules:
    """What the queue runs with. ``seats`` and the offer can change while it runs."""

    seats: int
    max_waiting: int | None = None
    max_wait: float | None = None
    offer_callback_after: float | None = None
    announce_every: float = 20.0
    lease_s: float = LEASE_S
    callback_ring_s: float = 90.0
    callback_tries: int = 2
    # A callback that was not answered rings again this much later, not at once.
    callback_retry_s: float = 600.0
    # Country codes a callback may ring. Others, such as "00882..." keyed in, are refused.
    callback_countries: tuple[str, ...] = ("1",)
    # Ended calls, finished callbacks and sent events are deleted after this.
    keep_s: float = 7 * 86400.0
    # None: always open. Closed, a caller hears so and may book a callback for opening.
    hours: Hours | None = None
    # Numbers a callback never rings: the queue's own lines, premium prefixes ("+1900*").
    blocked_numbers: tuple[str, ...] = ()


@dataclass(frozen=True)
class Answer:
    """What an agent does next.

    ``seat``: talk now. ``wait``: hold, number ``position`` in line. ``say``: hold, and
    say ``text``. ``offer_callback``: say ``text`` and listen for the key 1; with
    ``reason`` "closed" it is the closed line. ``end``: stop waiting, ``reason`` says
    why: ``full``, ``timed_out``, ``replaced`` (another process answers this call now),
    ``callback``, ``closed`` (say ``text``) or ``gone``.
    """

    action: Literal["seat", "wait", "say", "offer_callback", "end"]
    position: int = 0
    text: str = ""
    reason: str = ""

    def json(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v or k == "action"}


@dataclass(frozen=True)
class Event:
    """A webhook on its way out, from the store's outbox."""

    seq: int
    id: str
    event: str
    payload: dict[str, Any]
    at: float


@dataclass
class Said:
    """The sentences the agent speaks. The backend picks them, so they change in one place."""

    position: Callable[[int], str] = field(
        default=lambda n: f"You are number {n} in line."
    )
    offer: str = (
        "Sorry for the wait. Press 1 and we will call you back"
        " without losing your place. Or stay on the line."
    )
    # Given when it opens next, as spoken_time says it ("tomorrow at 9 AM"), or "".
    closed: Callable[[str], str] = field(default=lambda when: _closed(when))
    closed_offer: Callable[[str], str] = field(
        default=lambda when: (
            _closed(when) + " Press 1 and we will call you back when we open."
        )
    )


def _closed(when: str) -> str:
    if not when:
        return "We are closed right now."
    return f"We are closed right now. We open {when}."


@dataclass(frozen=True)
class Booking:
    """What pressing 1 came to: ``callback_id``, or ``reason`` it could not be booked:
    ``invalid`` or ``blocked`` (the number, or a country the rules leave out), or
    ``gone`` (the call moved on). Booked, ``reason`` may be ``changed`` (a second press
    gave another number) or ``already`` (that number has a callback booked: one each)."""

    callback_id: int | None
    reason: str = ""
    number: str = ""


class Tx(Protocol):
    """One locked transaction: SQL with ? for each value, and the store's clock."""

    now: float

    async def rows(self, sql: str, *args: object) -> list[dict[str, Any]]: ...

    async def run(self, sql: str, *args: object) -> int: ...


class Store:
    """One queue's records, in Postgres or SQLite. Every method is one transaction."""

    def __init__(self, name: str, rules: Rules, said: Said | None = None) -> None:
        self.name, self.rules, self.said = name, rules, said or Said()
        self._purged = 0.0  # when sweep() last deleted old rows

    # The parts a database gives.
    def tx(self) -> contextlib.AbstractAsyncContextManager[Tx]:
        raise NotImplementedError

    async def open(self) -> None:
        """Make the tables, and write this queue's rules the first time only.

        After that the stored rules win, so what PATCH /queue/rules changed survives a
        restart or a new worker. Change them with PATCH, or delete the queue's row in
        shipvoice_queue_rules to start again from the code's.
        """
        async with self.tx() as tx:
            r = self.rules
            await tx.run(
                "INSERT INTO shipvoice_queue_rules (queue, seats, max_waiting, max_wait,"
                " offer_after, announce_every, lease_s, ring_s, tries, hours, blocked,"
                " retry_s, countries, keep_s)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (queue) DO NOTHING",
                self.name, r.seats, r.max_waiting, r.max_wait, r.offer_callback_after,
                r.announce_every, r.lease_s, r.callback_ring_s, r.callback_tries,
                _hours_text(r.hours), json.dumps(list(r.blocked_numbers)),
                r.callback_retry_s, json.dumps(list(r.callback_countries)), r.keep_s,
            )  # fmt: skip

    async def aclose(self) -> None:
        return None

    # ---- inside a transaction ----

    async def _rules(self, tx: Tx) -> Rules:
        (row,) = await tx.rows(
            "SELECT * FROM shipvoice_queue_rules WHERE queue = ?", self.name
        )
        return Rules(
            seats=row["seats"],
            max_waiting=row["max_waiting"],
            max_wait=row["max_wait"],
            offer_callback_after=row["offer_after"],
            announce_every=row["announce_every"],
            lease_s=row["lease_s"],
            callback_ring_s=row["ring_s"],
            callback_tries=row["tries"],
            hours=Hours.from_json(json.loads(row["hours"])) if row["hours"] else None,
            blocked_numbers=tuple(json.loads(row["blocked"])),
            callback_retry_s=row["retry_s"],
            callback_countries=tuple(json.loads(row["countries"])),
            keep_s=row["keep_s"],
        )

    async def _emit(self, tx: Tx, event: str, call: Call | None, **fields: Any) -> None:
        payload: dict[str, Any] = {"queue": self.name}
        if call is not None:
            caller = {
                k: v for k in ("identity", "name", "number") if (v := getattr(call, k))
            }
            payload |= {"call_id": call.id, "room": call.room, "caller": caller}
        payload |= fields
        await tx.run(
            "INSERT INTO shipvoice_queue_outbox (queue, id, event, payload, at, tries)"
            " VALUES (?, ?, ?, ?, ?, 0)",
            self.name, f"evt_{secrets.token_hex(12)}", event, json.dumps(payload), tx.now,
        )  # fmt: skip

    async def _call_row(self, tx: Tx, call_id: str) -> dict[str, Any] | None:
        found = await tx.rows(
            "SELECT * FROM shipvoice_queue_calls WHERE queue = ? AND id = ?",
            self.name, call_id,
        )  # fmt: skip
        return found[0] if found else None

    async def _expire(self, tx: Tx, rules: Rules) -> None:
        """Calls that stopped beating lose their seat or place; stale callbacks go back."""
        for row in await tx.rows(
            "SELECT * FROM shipvoice_queue_calls WHERE queue = ? AND state != 'gone'"
            " AND expires_at < ?",
            self.name, tx.now,
        ):  # fmt: skip
            await tx.run(
                "UPDATE shipvoice_queue_calls SET state = 'gone', outcome = 'lost',"
                " lost_from = state, ended_at = ? WHERE queue = ? AND id = ?",
                tx.now, self.name, row["id"],
            )  # fmt: skip
            await self._emit(tx, "call.left", _call(row), reason="lost")
        for cb in await tx.rows(
            "SELECT * FROM shipvoice_queue_callbacks WHERE queue = ? AND state = 'dialing'"
            " AND dial_started < ?",
            self.name, tx.now - rules.callback_ring_s,
        ):  # fmt: skip
            await self._missed(tx, rules, cb, "no agent joined")

    async def _missed(self, tx: Tx, rules: Rules, cb: dict[str, Any], why: str) -> None:
        final = cb["tries"] >= rules.callback_tries
        await tx.run(
            "UPDATE shipvoice_queue_callbacks SET state = ?, dial_started = NULL,"
            " retry_at = ? WHERE queue = ? AND seq = ?",
            "failed" if final else "pending",
            None if final else tx.now + rules.callback_retry_s, self.name, cb["seq"],
        )  # fmt: skip
        await self._emit(
            tx, "call.callback_missed", _call(cb), callback_id=cb["seq"],
            tries=cb["tries"], final=final, reason=why,
        )  # fmt: skip

    async def _in_use(self, tx: Tx) -> int:
        (row,) = await tx.rows(
            "SELECT (SELECT count(*) FROM shipvoice_queue_calls WHERE queue = ?"
            " AND state = 'seated') + (SELECT count(*) FROM shipvoice_queue_callbacks"
            " WHERE queue = ? AND state = 'dialing') AS n",
            self.name, self.name,
        )  # fmt: skip
        return int(row["n"])

    async def _ahead(
        self, tx: Tx, arrived: float, seq: int, *, closed: bool = False
    ) -> int:
        """Callers ahead of this one: older waiting calls, and older callbacks that may
        ring now. Not those waiting for opening, nor those resting between tries."""
        callbacks = (
            "0"
            if closed
            else "(SELECT count(*) FROM shipvoice_queue_callbacks WHERE queue = ?"
            " AND state = 'pending' AND first_arrived <= ?"
            " AND (retry_at IS NULL OR retry_at <= ?))"
        )
        args: list[object] = [self.name, arrived, arrived, seq]
        if not closed:
            args += [self.name, arrived, tx.now]
        (row,) = await tx.rows(
            "SELECT (SELECT count(*) FROM shipvoice_queue_calls WHERE queue = ?"
            " AND state = 'waiting' AND (joined_at < ? OR (joined_at = ? AND seq < ?)))"
            f" + {callbacks} AS n",
            *args,
        )
        return int(row["n"])

    def _refused(self, rules: Rules, number: str) -> bool:
        """A number no callback may ring: blocked, or in a country the rules leave out."""
        if blocked(number, rules.blocked_numbers):
            return True
        return not any(number.startswith("+" + c) for c in rules.callback_countries)

    # ---- what an agent asks ----

    async def join(
        self,
        call: Call,
        token: str,
        *,
        callback_id: int | None = None,
        offer: bool = True,
    ) -> Answer:
        """A call arrives, or its restarted job takes it over and keeps its place."""
        async with self.tx() as tx:
            rules = await self._rules(tx)
            await self._expire(tx, rules)
            if callback_id is not None:
                answered = await self._callback_answered(
                    tx, rules, call, token, callback_id
                )
                if answered:
                    return answered
            row = await self._call_row(tx, call.id)
            if row is None or (row["state"] == "gone" and row["outcome"] != "lost"):
                if row is not None:  # an ended call's id again: a new call
                    await tx.run(
                        "DELETE FROM shipvoice_queue_calls WHERE queue = ? AND id = ?",
                        self.name, call.id,
                    )  # fmt: skip
                closed = rules.hours is not None and not rules.hours.is_open(tx.now)
                await tx.run(
                    "INSERT INTO shipvoice_queue_calls (queue, id, token, room, identity,"
                    " name, number, state, joined_at, expires_at, closed_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?, ?)",
                    self.name, call.id, token, call.room, call.identity, call.name,
                    call.number, tx.now, tx.now + rules.lease_s,
                    tx.now if closed else None,
                )  # fmt: skip
                if closed:
                    assert rules.hours is not None
                    opens = rules.hours.next_change(tx.now)
                    await self._emit(
                        tx, "call.closed", call, opens_at=_iso(opens),
                        offered=offer and bool(call.number) and opens is not None
                        and opens - tx.now <= FAR_OPENING_S,
                    )  # fmt: skip
                return await self._decide(tx, rules, call.id, joined=True, offer=offer)
            await self._revive(tx, rules, row, token)
            return await self._decide(tx, rules, call.id, offer=offer)

    async def beat(
        self, call_id: str, token: str, *, offer: bool = True, keyed: bool = False
    ) -> Answer:
        """Renew the call, then say what it does next. ``keyed``: the caller pressed a
        key since the last beat, so one who came while closed gets more time."""
        async with self.tx() as tx:
            rules = await self._rules(tx)
            row = await self._call_row(tx, call_id)
            if row is None:
                return Answer("end", reason="gone")
            if row["token"] != token:
                return Answer("end", reason="replaced")
            if row["state"] == "gone" and row["outcome"] == "callback":
                await self._hold_callback(tx, call_id, tx.now + rules.lease_s)
            if keyed and row["closed_at"] is not None and row["offered_at"] is not None:
                await tx.run(
                    "UPDATE shipvoice_queue_calls SET offered_at = ? WHERE queue = ? AND id = ?",
                    tx.now, self.name, call_id,
                )  # fmt: skip
            await self._revive(tx, rules, row, token)
            await self._expire(tx, rules)
            return await self._decide(tx, rules, call_id, offer=offer)

    async def _revive(
        self, tx: Tx, rules: Rules, row: dict[str, Any], token: str
    ) -> None:
        """Renew the lease. A call that was only late gets back what it had: a seat
        even past the limit, because a live conversation is never cut, or its place."""
        state = row["state"]
        if state == "gone" and row["outcome"] == "lost":
            state = row["lost_from"]
        await tx.run(
            "UPDATE shipvoice_queue_calls SET token = ?, state = ?, outcome = CASE WHEN"
            " ? = 'gone' THEN outcome ELSE NULL END, expires_at = ?"
            " WHERE queue = ? AND id = ?",
            token, state, state, tx.now + rules.lease_s, self.name, row["id"],
        )  # fmt: skip

    async def _decide(
        self,
        tx: Tx,
        rules: Rules,
        call_id: str,
        *,
        joined: bool = False,
        offer: bool = True,
    ) -> Answer:
        row = await self._call_row(tx, call_id)
        assert row is not None
        if row["state"] == "gone":
            return Answer("end", reason=row["outcome"] or "gone")
        if row["state"] == "seated":
            return Answer("seat")
        call = _call(row)
        if row["closed_at"] is not None:
            return await self._closed(tx, rules, row, offer)
        closed = rules.hours is not None and not rules.hours.is_open(tx.now)
        ahead = await self._ahead(tx, row["joined_at"], row["seq"], closed=closed)
        if rules.seats - await self._in_use(tx) > ahead:
            await tx.run(
                "UPDATE shipvoice_queue_calls SET state = 'seated', seated_at = ?"
                " WHERE queue = ? AND id = ?",
                tx.now, self.name, call_id,
            )  # fmt: skip
            await self._emit(
                tx, "call.seated", call, waited_s=round(tx.now - row["joined_at"], 1)
            )
            return Answer("seat")
        position = ahead + 1
        if joined and rules.max_waiting is not None and position > rules.max_waiting:
            await self._end(tx, call, "full")
            await self._emit(
                tx, "queue.full", call, seats=rules.seats, limit=rules.max_waiting
            )
            return Answer("end", reason="full")
        if joined:
            await self._emit(tx, "call.waiting", call, position=position)
        waited = tx.now - row["joined_at"]
        if rules.max_wait is not None and waited > rules.max_wait:
            await self._end(tx, call, "timed_out")
            await self._emit(tx, "call.left", call, reason="timed_out")
            return Answer("end", reason="timed_out")
        after = rules.offer_callback_after
        # No number, no offer: a web caller has no line to ring or keypad to key one in.
        fresh = row["offered_at"] is None and call.number
        if offer and after is not None and fresh and waited >= after:
            await tx.run(
                "UPDATE shipvoice_queue_calls SET offered_at = ? WHERE queue = ? AND id = ?",
                tx.now, self.name, call_id,
            )  # fmt: skip
            return Answer("offer_callback", position, self.said.offer)
        said_at = row["said_at"]
        due = said_at is None or tx.now - said_at >= rules.announce_every
        if position != row["said_pos"] and due:
            await tx.run(
                "UPDATE shipvoice_queue_calls SET said_pos = ?, said_at = ?"
                " WHERE queue = ? AND id = ?",
                position, tx.now, self.name, call_id,
            )  # fmt: skip
            return Answer("say", position, self.said.position(position))
        return Answer("wait", position)

    async def _closed(
        self, tx: Tx, rules: Rules, row: dict[str, Any], offer: bool
    ) -> Answer:
        """A call that came while closed: offer a callback for opening, then goodbye."""
        hours = rules.hours
        opens = (
            hours.next_change(tx.now) if hours and not hours.is_open(tx.now) else None
        )
        when = spoken_time(opens, hours.timezone, tx.now) if hours and opens else ""
        # No opening in sight: promise no callback that would ring weeks from now.
        near = opens is not None and opens - tx.now <= FAR_OPENING_S
        offer = offer and bool(row["number"]) and near
        if offer and row["offered_at"] is None:
            await tx.run(
                "UPDATE shipvoice_queue_calls SET offered_at = ? WHERE queue = ? AND id = ?",
                tx.now, self.name, row["id"],
            )  # fmt: skip
            return Answer("offer_callback", 0, self.said.closed_offer(when), "closed")
        if offer and tx.now - row["offered_at"] < CLOSED_PRESS_S:
            return Answer("wait", 0)  # still choosing, or keying in a number
        await self._end(tx, _call(row), "closed")
        await self._emit(tx, "call.left", _call(row), reason="closed")
        return Answer("end", text=self.said.closed(when), reason="closed")

    async def decline(self, call_id: str, token: str) -> None:
        """The caller let the offer go. One who came while closed is done at the next beat."""
        async with self.tx() as tx:
            row = await self._call_row(tx, call_id)
            if (
                row
                and row["token"] == token
                and row["state"] == "waiting"
                and row["closed_at"] is not None
            ):
                await tx.run(
                    "UPDATE shipvoice_queue_calls SET offered_at = ?"
                    " WHERE queue = ? AND id = ?",
                    tx.now - CLOSED_PRESS_S, self.name, call_id,
                )  # fmt: skip

    async def _end(self, tx: Tx, call: Call, outcome: str) -> None:
        await tx.run(
            "UPDATE shipvoice_queue_calls SET state = 'gone', outcome = ?, ended_at = ?"
            " WHERE queue = ? AND id = ?",
            outcome, tx.now, self.name, call.id,
        )  # fmt: skip

    async def book_callback(
        self, call_id: str, token: str, number: str | None = None
    ) -> Booking:
        """The waiting caller pressed 1: they leave the line and keep their place in it.

        The callback rings ``number`` when they keyed one in, else their caller ID. A
        number that is not E.164, or that the rules block, books nothing: ask again.
        """
        async with self.tx() as tx:
            rules = await self._rules(tx)
            row = await self._call_row(tx, call_id)
            if not row or row["token"] != token:
                return Booking(None, "gone")
            call = _call(row)
            ring = e164(number if number is not None else call.number)
            if ring is None:
                return Booking(None, "invalid")
            if self._refused(rules, ring):
                return Booking(None, "blocked", ring)
            if row["state"] == "gone" and row["outcome"] == "callback":
                return await self._renumber(tx, call, ring)
            if row["state"] != "waiting":
                return Booking(None, "gone")
            same = await tx.rows(
                "SELECT seq FROM shipvoice_queue_callbacks WHERE queue = ? AND number = ?"
                " AND state IN ('pending', 'dialing') ORDER BY seq LIMIT 1",
                self.name, ring,
            )  # fmt: skip
            if same:  # one callback a number: this caller already has one coming
                await self._end(tx, call, "callback")
                await self._emit(tx, "call.left", call, reason="callback")
                return Booking(int(same[0]["seq"]), "already", ring)
            (made,) = await tx.rows(
                "INSERT INTO shipvoice_queue_callbacks (queue, call_id, room, identity,"
                " name, number, first_arrived, state, tries, created_at, held_until)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?) RETURNING seq",
                self.name, call.id, call.room, call.identity, call.name, ring,
                row["joined_at"], tx.now, tx.now + rules.lease_s,
            )  # fmt: skip
            await self._end(tx, call, "callback")
            await self._emit(
                tx, "call.callback_booked", call, callback_id=made["seq"],
                callback_number=ring, changed_number=ring != e164(call.number),
                at_opening=row["closed_at"] is not None,
            )  # fmt: skip
            await self._emit(tx, "call.left", call, reason="callback")
            return Booking(int(made["seq"]), number=ring)

    async def _renumber(self, tx: Tx, call: Call, ring: str) -> Booking:
        """The caller booked on the 1 and then keyed in another number: ring that one.
        The same number again (a reply that was lost and sent again) changes nothing."""
        found = await tx.rows(
            "SELECT * FROM shipvoice_queue_callbacks WHERE queue = ? AND call_id = ?"
            " AND state = 'pending' ORDER BY seq DESC LIMIT 1",
            self.name, call.id,
        )  # fmt: skip
        if not found:
            return Booking(None, "gone")
        cb = found[0]
        if cb["number"] == ring:
            return Booking(int(cb["seq"]), number=ring)
        await tx.run(
            "UPDATE shipvoice_queue_callbacks SET number = ? WHERE queue = ? AND seq = ?",
            ring, self.name, cb["seq"],
        )  # fmt: skip
        await self._emit(
            tx, "call.callback_changed", call, callback_id=cb["seq"],
            callback_number=ring, was=cb["number"],
        )  # fmt: skip
        return Booking(int(cb["seq"]), "changed", ring)

    async def _callback_answered(
        self, tx: Tx, rules: Rules, call: Call, token: str, callback_id: int
    ) -> Answer | None:
        found = await tx.rows(
            "SELECT * FROM shipvoice_queue_callbacks WHERE queue = ? AND seq = ?"
            " AND state = 'dialing'",
            self.name, callback_id,
        )  # fmt: skip
        if not found:
            return None
        cb = found[0]
        await tx.run(
            "UPDATE shipvoice_queue_callbacks SET state = 'done' WHERE queue = ? AND seq = ?",
            self.name, callback_id,
        )  # fmt: skip
        number = call.number or cb["number"]
        name = call.name or cb["name"]
        await tx.run(
            "DELETE FROM shipvoice_queue_calls WHERE queue = ? AND id = ?",
            self.name,
            call.id,
        )
        await tx.run(
            "INSERT INTO shipvoice_queue_calls (queue, id, token, room, identity, name,"
            " number, state, joined_at, seated_at, expires_at, callback_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'seated', ?, ?, ?, ?)",
            self.name, call.id, token, call.room, call.identity, name, number,
            cb["first_arrived"], tx.now, tx.now + rules.lease_s, callback_id,
        )  # fmt: skip
        seated = Call(call.id, call.room, call.identity, name, number)
        await self._emit(
            tx, "call.seated", seated, callback_id=callback_id, via="callback"
        )
        return Answer("seat")

    async def _hold_callback(self, tx: Tx, call_id: str, until: float | None) -> None:
        """A callback booked on a call that is still up does not ring until it hangs up:
        the caller would hear it as call waiting, and lose the read-back of the number.
        The call's beats keep it held; its hang-up, or a lease gone by, lets it ring."""
        await tx.run(
            "UPDATE shipvoice_queue_callbacks SET held_until = ? WHERE queue = ?"
            " AND call_id = ? AND state = 'pending' AND held_until IS NOT NULL",
            until, self.name, call_id,
        )  # fmt: skip

    async def leave(self, call_id: str, token: str, reason: str = "hung_up") -> bool:
        """The call ended. A second leave for the same call changes nothing."""
        async with self.tx() as tx:
            row = await self._call_row(tx, call_id)
            if row and row["token"] == token and row["outcome"] == "callback":
                await self._hold_callback(
                    tx, call_id, None
                )  # off the line: it may ring
            if not row or row["state"] == "gone" or row["token"] != token:
                return False
            await self._end(tx, _call(row), reason)
            if row["state"] == "seated":
                reason = "finished" if reason == "hung_up" else reason
            await self._emit(tx, "call.left", _call(row), reason=reason)
            return True

    async def room_closed(self, room: str) -> int:
        """LiveKit's room_finished: a backup for an agent that died without a word."""
        async with self.tx() as tx:
            rows = await tx.rows(
                "SELECT * FROM shipvoice_queue_calls WHERE queue = ? AND room = ?"
                " AND state != 'gone'",
                self.name, room,
            )  # fmt: skip
            await tx.run(
                "UPDATE shipvoice_queue_callbacks SET held_until = NULL WHERE queue = ?"
                " AND room = ? AND state = 'pending'",
                self.name, room,
            )  # fmt: skip
            for row in rows:
                await self._end(tx, _call(row), "room_finished")
                await self._emit(tx, "call.left", _call(row), reason="room_finished")
            await tx.run(
                "DELETE FROM shipvoice_queue_people WHERE queue = ? AND room = ?",
                self.name, room,
            )  # fmt: skip
            return len(rows)

    # ---- what the backend's own loop runs ----

    async def sweep(self, *, pick: bool = True) -> list[Booked]:
        """Free the seats of dead calls, and pick the callbacks whose turn has come.

        Each one picked holds a seat now; dial it, then ``dialed`` or ``missed``. A
        worker that can't dial passes ``pick=False`` and leaves them to one that can.
        """
        async with self.tx() as tx:
            rules = await self._rules(tx)
            await self._expire(tx, rules)
            if tx.now - self._purged >= PURGE_EVERY_S:
                await self._purge(tx, rules)
                self._purged = tx.now
            picked: list[Booked] = []
            if not pick:
                return picked
            if rules.hours is not None and not rules.hours.is_open(tx.now):
                return picked  # callbacks booked after hours ring once it opens
            while rules.seats - await self._in_use(tx) > 0:
                heads = await tx.rows(
                    "SELECT * FROM shipvoice_queue_callbacks WHERE queue = ?"
                    " AND state = 'pending' AND (retry_at IS NULL OR retry_at <= ?)"
                    " AND (held_until IS NULL OR held_until <= ?)"
                    " ORDER BY first_arrived, seq LIMIT 1",
                    self.name, tx.now, tx.now,
                )  # fmt: skip
                if not heads:
                    break
                cb = heads[0]
                if self._refused(
                    rules, cb["number"] or ""
                ):  # blocked since it was booked
                    await tx.run(
                        "UPDATE shipvoice_queue_callbacks SET state = 'failed'"
                        " WHERE queue = ? AND seq = ?",
                        self.name, cb["seq"],
                    )  # fmt: skip
                    await self._emit(
                        tx, "call.callback_missed", _call(cb), callback_id=cb["seq"],
                        tries=cb["tries"], final=True, reason="blocked",
                    )  # fmt: skip
                    continue
                (older,) = await tx.rows(
                    "SELECT count(*) AS n FROM shipvoice_queue_calls WHERE queue = ?"
                    " AND state = 'waiting' AND joined_at < ?",
                    self.name, cb["first_arrived"],
                )  # fmt: skip
                if older["n"]:  # a live caller is older: their next beat takes it
                    break
                await tx.run(
                    "UPDATE shipvoice_queue_callbacks SET state = 'dialing',"
                    " tries = tries + 1, dial_started = ? WHERE queue = ? AND seq = ?",
                    tx.now, self.name, cb["seq"],
                )  # fmt: skip
                picked.append(
                    _booked({**cb, "state": "dialing", "tries": cb["tries"] + 1})
                )
            return picked

    async def _purge(self, tx: Tx, rules: Rules) -> None:
        """Forget what is over: callers' numbers are kept no longer than the rules say."""
        before = tx.now - rules.keep_s
        await tx.run(
            "DELETE FROM shipvoice_queue_calls WHERE queue = ? AND state = 'gone'"
            " AND ended_at < ?",
            self.name, before,
        )  # fmt: skip
        await tx.run(
            "DELETE FROM shipvoice_queue_callbacks WHERE queue = ?"
            " AND state IN ('done', 'failed') AND created_at < ?",
            self.name, before,
        )  # fmt: skip
        await tx.run(
            "DELETE FROM shipvoice_queue_outbox WHERE queue = ? AND at < ?"
            " AND (sent_at IS NOT NULL OR tries >= 4)",
            self.name, before,
        )  # fmt: skip

    async def dialed(self, booked: Booked, room: str) -> None:
        async with self.tx() as tx:
            await self._emit(
                tx, "call.callback_dialed", booked.call, callback_id=booked.id,
                tries=booked.tries, callback_room=room,
            )  # fmt: skip

    async def missed(self, booked: Booked, why: str) -> None:
        async with self.tx() as tx:
            rules = await self._rules(tx)
            found = await tx.rows(
                "SELECT * FROM shipvoice_queue_callbacks WHERE queue = ? AND seq = ?"
                " AND state = 'dialing'",
                self.name, booked.id,
            )  # fmt: skip
            if found:
                await self._missed(tx, rules, found[0], why)

    async def outbox(self, most: int = 5) -> list[Event]:
        """Events for this worker to send. Others skip them for a minute: longer than
        ``most`` slow receivers take (5 seconds each), so none goes out twice."""
        async with self.tx() as tx:
            rows = await tx.rows(
                "SELECT * FROM shipvoice_queue_outbox WHERE queue = ? AND sent_at IS NULL"
                " AND tries < 4 AND (claimed_until IS NULL OR claimed_until < ?)"
                " ORDER BY seq LIMIT ?",
                self.name, tx.now, most,
            )  # fmt: skip
            for row in rows:
                await tx.run(
                    "UPDATE shipvoice_queue_outbox SET claimed_until = ?, tries = tries + 1"
                    " WHERE seq = ?",
                    tx.now + 60, row["seq"],
                )  # fmt: skip
        return [
            Event(r["seq"], r["id"], r["event"], json.loads(r["payload"]), r["at"])
            for r in rows
        ]

    async def sent(self, event: Event, ok: bool) -> None:
        async with self.tx() as tx:
            if ok:
                await tx.run(
                    "UPDATE shipvoice_queue_outbox SET sent_at = ? WHERE seq = ?",
                    tx.now, event.seq,
                )  # fmt: skip
            else:  # again in 1, 2, then 4 seconds
                (row,) = await tx.rows(
                    "SELECT tries FROM shipvoice_queue_outbox WHERE seq = ?", event.seq
                )
                await tx.run(
                    "UPDATE shipvoice_queue_outbox SET claimed_until = ? WHERE seq = ?",
                    tx.now + 2 ** (row["tries"] - 1), event.seq,
                )  # fmt: skip

    # ---- the board and the console ----

    async def entries(self) -> list[Entry]:
        """Everyone seated, then everyone waiting in order."""
        async with self.tx() as tx:
            rows = await tx.rows(
                "SELECT * FROM shipvoice_queue_calls WHERE queue = ? AND state != 'gone'"
                " ORDER BY joined_at, seq",
                self.name,
            )  # fmt: skip
        seated = [
            Entry(_call(r), "seated", 0, r["joined_at"], r["seated_at"])
            for r in rows
            if r["state"] == "seated"
        ]
        waiting = [r for r in rows if r["state"] == "waiting"]
        return seated + [
            Entry(_call(r), "waiting", n, r["joined_at"], None)
            for n, r in enumerate(waiting, start=1)
        ]

    async def callbacks(self) -> list[Booked]:
        async with self.tx() as tx:
            rows = await tx.rows(
                "SELECT * FROM shipvoice_queue_callbacks WHERE queue = ?"
                " AND state IN ('pending', 'dialing') ORDER BY first_arrived, seq",
                self.name,
            )  # fmt: skip
        return [_booked(r) for r in rows]

    async def set_person(self, call_id: str, person: Person | None) -> None:
        """Note who has a call outside the queue; None when it ended."""
        async with self.tx() as tx:
            await tx.run(
                "DELETE FROM shipvoice_queue_people WHERE queue = ? AND (id = ? OR at < ?)",
                self.name, call_id, tx.now - PERSON_S,
            )  # fmt: skip
            if person:
                await tx.run(
                    "INSERT INTO shipvoice_queue_people (queue, id, room, at, person)"
                    " VALUES (?, ?, ?, ?, ?)",
                    self.name, call_id, person.call.room, person.at,
                    json.dumps(asdict(person)),
                )  # fmt: skip

    async def people(self) -> list[Person]:
        async with self.tx() as tx:
            rows = await tx.rows(
                "SELECT person FROM shipvoice_queue_people WHERE queue = ? AND at > ?"
                " ORDER BY at",
                self.name, tx.now - PERSON_S,
            )  # fmt: skip
        found = [json.loads(r["person"]) for r in rows]
        return [Person(**{**p, "call": Call(**p["call"])}) for p in found]

    async def current_rules(self) -> Rules:
        async with self.tx() as tx:
            return await self._rules(tx)

    async def change_rules(self, **changes: Any) -> Rules:
        """Change the running queue: seats, the offer, the limits, hours, blocked numbers."""
        columns = {"seats": "seats", "offer_callback_after": "offer_after",
                   "announce_every": "announce_every", "max_waiting": "max_waiting",
                   "max_wait": "max_wait", "hours": "hours",
                   "blocked_numbers": "blocked", "callback_countries": "countries",
                   "callback_retry_s": "retry_s", "keep_s": "keep_s"}  # fmt: skip
        unknown = set(changes) - set(columns)
        if unknown:
            raise ValueError(
                f"These can't change while the queue runs: {sorted(unknown)}"
            )
        stored, said = dict(changes), dict(changes)
        if "hours" in changes:
            stored["hours"] = _hours_text(changes["hours"])
            said["hours"] = changes["hours"].json() if changes["hours"] else None
        for key in ("blocked_numbers", "callback_countries"):
            if key in changes:
                said[key] = list(changes[key])
                stored[key] = json.dumps(said[key])
        async with self.tx() as tx:
            for key, value in stored.items():
                await tx.run(
                    f"UPDATE shipvoice_queue_rules SET {columns[key]} = ? WHERE queue = ?",
                    value, self.name,
                )  # fmt: skip
            if changes:
                await self._emit(tx, "queue.rules_changed", None, **said)
            return await self._rules(tx)


def _iso(t: float | None) -> str | None:
    return datetime.fromtimestamp(t, UTC).isoformat(timespec="seconds") if t else None


def _hours_text(hours: Hours | None) -> str | None:
    return json.dumps(hours.json()) if hours else None


def _call(row: dict[str, Any]) -> Call:
    return Call(
        id=row.get("call_id") or row["id"],
        room=row["room"] or "",
        identity=row["identity"] or "",
        name=row["name"] or "",
        number=row["number"] or "",
    )


def _booked(row: dict[str, Any]) -> Booked:
    return Booked(
        row["seq"], _call(row), row["state"], row["first_arrived"], row["tries"]
    )


# ---- SQLite: one machine ----

_SQLITE = """
CREATE TABLE IF NOT EXISTS shipvoice_queue_rules (
    queue TEXT PRIMARY KEY, seats INTEGER NOT NULL, max_waiting INTEGER, max_wait REAL,
    offer_after REAL, announce_every REAL NOT NULL, lease_s REAL NOT NULL,
    ring_s REAL NOT NULL, tries INTEGER NOT NULL, hours TEXT, blocked TEXT NOT NULL,
    retry_s REAL NOT NULL, countries TEXT NOT NULL, keep_s REAL NOT NULL);
CREATE TABLE IF NOT EXISTS shipvoice_queue_calls (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, queue TEXT NOT NULL, id TEXT NOT NULL,
    token TEXT NOT NULL, room TEXT, identity TEXT, name TEXT, number TEXT,
    state TEXT NOT NULL, joined_at REAL NOT NULL, seated_at REAL, expires_at REAL NOT NULL,
    said_pos INTEGER, said_at REAL, offered_at REAL, callback_id INTEGER,
    outcome TEXT, lost_from TEXT, ended_at REAL, closed_at REAL, UNIQUE (queue, id));
CREATE TABLE IF NOT EXISTS shipvoice_queue_callbacks (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, queue TEXT NOT NULL, call_id TEXT NOT NULL,
    room TEXT, identity TEXT, name TEXT, number TEXT, first_arrived REAL NOT NULL,
    state TEXT NOT NULL, tries INTEGER NOT NULL, dial_started REAL, created_at REAL NOT NULL,
    retry_at REAL, held_until REAL);
CREATE TABLE IF NOT EXISTS shipvoice_queue_outbox (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, queue TEXT NOT NULL, id TEXT NOT NULL,
    event TEXT NOT NULL, payload TEXT NOT NULL, at REAL NOT NULL, claimed_until REAL,
    sent_at REAL, tries INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS shipvoice_queue_people (
    queue TEXT NOT NULL, id TEXT NOT NULL, room TEXT, at REAL NOT NULL, person TEXT NOT NULL,
    PRIMARY KEY (queue, id));
CREATE INDEX IF NOT EXISTS shipvoice_queue_calls_live
    ON shipvoice_queue_calls (queue, state, joined_at) WHERE state != 'gone';
CREATE INDEX IF NOT EXISTS shipvoice_queue_callbacks_open
    ON shipvoice_queue_callbacks (queue, state, first_arrived)
    WHERE state IN ('pending', 'dialing');
CREATE INDEX IF NOT EXISTS shipvoice_queue_outbox_unsent
    ON shipvoice_queue_outbox (queue, seq) WHERE sent_at IS NULL;
"""


class _SQLiteTx:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db, self.now = db, time.time()

    async def rows(self, sql: str, *args: object) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    async def run(self, sql: str, *args: object) -> int:
        return self.db.execute(sql, args).rowcount


class SQLiteStore(Store):
    """One machine: a file. BEGIN IMMEDIATE is the queue's lock."""

    def __init__(
        self, name: str, rules: Rules, path: Path, said: Said | None = None
    ) -> None:
        super().__init__(name, rules, said)
        self._path = path
        self._lock = asyncio.Lock()

    @contextlib.asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        # The work is a few small statements on a local file: done on the loop, one at a time.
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
            db.executescript(_SQLITE)
        finally:
            db.close()
        await super().open()


# ---- Postgres: several workers and machines ----

_POSTGRES = """
CREATE TABLE IF NOT EXISTS shipvoice_queue_rules (
    queue text PRIMARY KEY, seats int NOT NULL, max_waiting int, max_wait double precision,
    offer_after double precision, announce_every double precision NOT NULL,
    lease_s double precision NOT NULL, ring_s double precision NOT NULL, tries int NOT NULL,
    hours text, blocked text NOT NULL, retry_s double precision NOT NULL,
    countries text NOT NULL, keep_s double precision NOT NULL);
CREATE TABLE IF NOT EXISTS shipvoice_queue_calls (
    seq bigserial PRIMARY KEY, queue text NOT NULL, id text NOT NULL, token text NOT NULL,
    room text, identity text, name text, number text, state text NOT NULL,
    joined_at double precision NOT NULL, seated_at double precision,
    expires_at double precision NOT NULL, said_pos int, said_at double precision,
    offered_at double precision, callback_id bigint, outcome text, lost_from text,
    ended_at double precision, closed_at double precision, UNIQUE (queue, id));
CREATE TABLE IF NOT EXISTS shipvoice_queue_callbacks (
    seq bigserial PRIMARY KEY, queue text NOT NULL, call_id text NOT NULL, room text,
    identity text, name text, number text, first_arrived double precision NOT NULL,
    state text NOT NULL, tries int NOT NULL, dial_started double precision,
    created_at double precision NOT NULL, retry_at double precision,
    held_until double precision);
CREATE TABLE IF NOT EXISTS shipvoice_queue_outbox (
    seq bigserial PRIMARY KEY, queue text NOT NULL, id text NOT NULL, event text NOT NULL,
    payload text NOT NULL, at double precision NOT NULL, claimed_until double precision,
    sent_at double precision, tries int NOT NULL);
CREATE TABLE IF NOT EXISTS shipvoice_queue_people (
    queue text NOT NULL, id text NOT NULL, room text, at double precision NOT NULL,
    person text NOT NULL, PRIMARY KEY (queue, id));
CREATE INDEX IF NOT EXISTS shipvoice_queue_calls_live
    ON shipvoice_queue_calls (queue, state, joined_at) WHERE state != 'gone';
CREATE INDEX IF NOT EXISTS shipvoice_queue_callbacks_open
    ON shipvoice_queue_callbacks (queue, state, first_arrived)
    WHERE state IN ('pending', 'dialing');
CREATE INDEX IF NOT EXISTS shipvoice_queue_outbox_unsent
    ON shipvoice_queue_outbox (queue, seq) WHERE sent_at IS NULL;
"""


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
    """Any number of workers on any number of machines. The clock is Postgres's own."""

    def __init__(
        self, name: str, rules: Rules, url: str, said: Said | None = None
    ) -> None:
        super().__init__(name, rules, said)
        require("queue", "The call queue's Postgres store", "psycopg_pool")
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            url, min_size=1, max_size=10, open=False, timeout=5,
            kwargs={"row_factory": dict_row, "autocommit": False},
        )  # fmt: skip

    @contextlib.asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        async with self._pool.connection() as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (f"shipvoice-queue:{self.name}",),
            )
            # Read after the lock: arrival order is the order calls got it.
            cursor = await db.execute(
                "SELECT extract(epoch FROM clock_timestamp()) AS now"
            )
            row: Any = await cursor.fetchone()
            yield _PostgresTx(db, float(row["now"]))

    async def open(self) -> None:
        await self._pool.open()
        async with self._pool.connection() as db:
            await db.execute(
                "SELECT pg_advisory_xact_lock(hashtext('shipvoice-queue'))"
            )
            await db.execute(_POSTGRES)
        await super().open()

    async def aclose(self) -> None:
        await self._pool.close()


def open_store(
    name: str, rules: Rules, url: str | None = None, said: Said | None = None
) -> Store:
    """``url``, or SHIPVOICE_QUEUE_DB, or a file on this machine."""
    found = url if url is not None else os.environ.get(DB_ENV, "")
    if not found:
        return SQLiteStore(name, rules, _default_file(), said)
    if found.startswith("sqlite:///"):
        return SQLiteStore(name, rules, Path(found.removeprefix("sqlite:///")), said)
    if found.startswith(("postgresql://", "postgres://")):
        return PostgresStore(name, rules, found, said)
    raise ValueError(f"{DB_ENV} must start with postgresql:// or sqlite:///")


def _default_file() -> Path:
    # The rows hold callers' numbers, so the folder is this user's alone.
    uid = os.getuid() if hasattr(os, "getuid") else 0
    folder = Path(tempfile.gettempdir()) / f"shipvoice-queue-{uid}"
    folder.mkdir(mode=0o700, exist_ok=True)
    if hasattr(os, "getuid") and (folder.is_symlink() or folder.stat().st_uid != uid):
        raise PermissionError(f"{folder} belongs to another user. Set {DB_ENV}.")
    return folder / "queue.db"
