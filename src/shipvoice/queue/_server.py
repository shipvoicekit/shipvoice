"""The queue's API: what agents ask, what @shipvoice/queue-ui draws, what others report.

    POST  /calls                   an agent's call arrives: seat, or wait with a place
    POST  /calls/{id}/beat         every two seconds, waiting or talking: what to do next
    POST  /calls/{id}/callback     the caller pressed 1 (or not) after the offer, and
                                   the number to ring if they keyed one in
    POST  /calls/{id}/left         the call is over
    GET   /queue                   who has a seat, who waits, who gets a callback
    PATCH /queue/rules             seats, the offer, limits, hours, blocked numbers
    POST  /events                  call.ringing, call.with_person and call.ended, from
                                   ShipVoice Pro or any system that hands calls to people
    POST  /livekit                 LiveKit's webhook: a closed room ends its calls

In an app of yours, beside your own lifespan:

    app.include_router(queue.router(), prefix="/queue-api")

or on its own:

    shipvoice-sdk queue serve front-desk --seats 8 --db postgresql://...

Everything but /events and /livekit asks for SHIPVOICE_QUEUE_TOKEN as a Bearer token:
GET /queue shows callers' numbers, and the rest changes calls. POST /events is signed
with SHIPVOICE_QUEUE_WEBHOOK_SECRET, the way the queue signs its own webhooks.
"""

# No "from __future__ import annotations": FastAPI reads the endpoints'
# annotations at run time, and Request is imported inside router().
import asyncio
import contextlib
import hmac
import logging
import os
import time
from collections import deque
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from shipvoice.sdk.extras import require

from ._hours import Hours, check_patterns
from ._queue import Queue
from ._store import Booked, Call, Entry, Person, Rules, Store
from ._webhooks import HEADER, SECRET_ENV, URL_ENV, Sender, signature

if TYPE_CHECKING:
    from fastapi import APIRouter, FastAPI

TOKEN_ENV = "SHIPVOICE_QUEUE_TOKEN"
MOST_BYTES = 64_000
SWEEP_S = 1.0
OPEN_WAIT_S = 3.0  # at start, how long the host app waits for the queue's database
_LOCAL = ("127.0.0.1", "localhost", "::1")

log = logging.getLogger("shipvoice.queue")


class Arrived(BaseModel):
    """What POST /calls takes."""

    queue: str = Field(min_length=1, max_length=200)
    call_id: str = Field(min_length=1, max_length=200)
    token: str = Field(min_length=8, max_length=200)
    room: str = Field(default="", max_length=200)
    identity: str = Field(default="", max_length=200)
    name: str = Field(default="", max_length=200)
    number: str = Field(default="", max_length=64)
    callback_id: int | None = None


class Beat(BaseModel):
    queue: str = Field(min_length=1, max_length=200)
    token: str = Field(min_length=8, max_length=200)
    # The caller pressed a key since the last beat (a closed line gives them more time).
    keyed: bool = False


class Pressed(Beat):
    accepted: bool
    # Keyed in, E.164 or the digits; none rings the caller ID.
    number: str | None = Field(default=None, max_length=32)


class Left(Beat):
    reason: Literal["hung_up", "finished", "timed_out", "full"] = "hung_up"


class RuleChange(BaseModel):
    seats: int | None = Field(default=None, ge=0, le=10_000)
    offer_callback_after: float | None = Field(default=None, ge=0)
    announce_every: float | None = Field(default=None, ge=1)
    max_waiting: int | None = Field(default=None, ge=0)
    max_wait: float | None = Field(default=None, ge=0)
    # null: always open.
    hours: "HoursIn | None" = None
    blocked_numbers: list[str] | None = Field(default=None, max_length=500)
    callback_countries: list[str] | None = Field(
        default=None, min_length=1, max_length=50
    )


class HoursIn(BaseModel):
    timezone: str = Field(default="UTC", max_length=64)
    weekly: dict[str, list[tuple[str, str]]] = Field(max_length=7)
    closed: list[str] = Field(default_factory=list, max_length=400)


RuleChange.model_rebuild()


class Caller(BaseModel):
    name: str = Field(default="", max_length=200)
    number: str = Field(default="", max_length=64)


class Event(BaseModel):
    """What POST /events takes."""

    event: Literal["call.ringing", "call.with_person", "call.ended"]
    call_id: str = Field(min_length=1, max_length=200)
    room: str = Field(default="", max_length=200)
    person: str = Field(default="", max_length=200)
    caller: Caller = Field(default_factory=Caller)


class Board:
    """One queue as the page sees it. The chart's past is kept here, for a day."""

    def __init__(self, queue: Queue, store: Store) -> None:
        self.name, self.queue, self.store = queue.name, queue, store
        self.seats = queue.rules.seats
        # A point a minute for the last hour, one every ten minutes before that.
        self._minutes: deque[dict[str, Any]] = deque(maxlen=60)
        self._tens: deque[dict[str, Any]] = deque(maxlen=138)

    async def watch(self) -> None:
        """Take a point for the chart every minute, whether or not anyone looks."""
        taken = 0
        while True:
            try:
                point = self._point(
                    await self.store.entries(), await self.store.people()
                )
            except Exception as error:
                log.warning("queue: no point for the chart (%s)", type(error).__name__)
            else:
                if len(self._minutes) == 60 and taken % 10 == 0:
                    self._tens.append(self._minutes[0])
                self._minutes.append(point)
                taken += 1
            await asyncio.sleep(60)

    def _point(self, entries: list[Entry], people: list[Person]) -> dict[str, Any]:
        waiting = sum(e.state == "waiting" for e in entries)
        return {
            "at": _iso(time.time()),
            # With the callers a teammate's phone rings for: they wait too.
            "waiting": waiting + sum(p.state == "ringing" for p in people),
            "inUse": len(entries) - waiting,
        }

    async def snapshot(self) -> dict[str, Any]:
        """The shape of QueueSnapshot in @shipvoice/queue-ui, plus the callbacks."""
        entries, people = await self.store.entries(), await self.store.people()
        rules, booked = await self.store.current_rules(), await self.store.callbacks()
        self.seats = rules.seats
        # A callback ringing now holds a seat.
        dialing = sum(b.state == "dialing" for b in booked)
        # A call a person has now is shown with them, not a second time with the AI.
        ids = {p.call.id for p in people}
        rooms = {p.call.room for p in people if p.call.room}
        shown = [
            e for e in entries if e.call.id not in ids and e.call.room not in rooms
        ]
        waiting = [e for e in entries if e.state == "waiting"]
        ringing = [p for p in people if p.state == "ringing"]
        in_use = len(entries) - len(waiting) + dialing
        return {
            "queue": {"id": self.name, "name": self.name},
            "now": _iso(time.time()),
            "seats": {"inUse": in_use, "max": self.seats},
            "callers": [
                *(
                    {
                        **_who(e.call),
                        "stage": "ai",
                        "waitingSince": _iso(e.joined_at),
                        "position": e.position,
                    }
                    for e in shown
                    if e.state == "waiting"
                ),
                *(
                    {
                        **_who(p.call),
                        "stage": "person",
                        "waitingSince": _iso(p.at),
                        "position": n,
                        "ringing": {"personId": p.person},
                    }
                    for n, p in enumerate(ringing, start=1)
                ),
            ],
            "people": [
                {
                    "id": p.person,
                    "name": p.person,
                    "status": "ringing" if p.state == "ringing" else "on_call",
                    "since": _iso(p.at),
                    "callerId": p.call.id,
                }
                # One row a teammate: the latest thing they were told to be on.
                for p in {p.person: p for p in people}.values()
            ],
            "active": [
                *(
                    {**_who(e.call), "with": "ai", "since": _iso(e.seated_at)}
                    for e in shown
                    if e.seated_at
                ),
                *(
                    {
                        **_who(p.call),
                        "with": {"personId": p.person},
                        "since": _iso(p.at),
                    }
                    for p in people
                    if p.state == "with_person"
                ),
            ],
            "history": [*self._tens, *self._minutes, self._point(entries, people)],
            "settings": self._settings(rules),
            "hours": _hours_now(rules.hours, time.time()),
            "callbacks": [
                {
                    **_who(b.call),
                    "id": str(b.id),
                    "callId": b.call.id,
                    "state": b.state,
                    "waitingSince": _iso(b.first_arrived),
                    "tries": b.tries,
                }
                for b in booked
            ],
        }

    def _settings(self, rules: Rules) -> dict[str, Any]:
        target = urlsplit(os.environ.get(URL_ENV, ""))
        return {
            "maxWaiting": rules.max_waiting,
            "maxWaitSeconds": rules.max_wait,
            "callbackAfterSeconds": rules.offer_callback_after,
            # The host alone: a hook's path or query often holds its key.
            "webhookHost": target.hostname,
            "secretSet": bool(os.environ.get(SECRET_ENV)),
            "livekitReady": _livekit_ready(),
        }

    async def take(self, event: Event) -> None:
        if event.event == "call.ended":
            await self.store.set_person(event.call_id, None)
            return
        call = Call(
            id=event.call_id,
            room=event.room,
            name=event.caller.name,
            number=event.caller.number,
        )
        state: Literal["ringing", "with_person"] = (
            "ringing" if event.event == "call.ringing" else "with_person"
        )
        await self.store.set_person(
            event.call_id, Person(call, event.person, state, time.time())
        )


def _hours_now(hours: Hours | None, now: float) -> dict[str, Any] | None:
    """Open or closed now, today's hours and the next change, as the page draws them."""
    if hours is None:
        return None
    change = hours.next_change(now)
    return {
        "open": hours.is_open(now),
        "timeZone": hours.timezone,
        "today": [{"opens": o, "closes": c} for o, c in hours.today(now)],
        "nextChange": _iso(change) if change else None,
    }


def _rules_json(rules: Rules) -> dict[str, Any]:
    return {
        "seats": rules.seats,
        "maxWaiting": rules.max_waiting,
        "maxWaitSeconds": rules.max_wait,
        "callbackAfterSeconds": rules.offer_callback_after,
        "announceEverySeconds": rules.announce_every,
        "hours": rules.hours.json() if rules.hours else None,
        "blockedNumbers": list(rules.blocked_numbers),
    }


def _who(call: Call) -> dict[str, str]:
    found = {"id": call.id, "number": call.number or call.identity or "Unknown number"}
    return {**found, "name": call.name} if call.name else found


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds")


def _livekit_ready() -> bool:
    return all(os.environ.get(k) for k in ("LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"))


def router(queue: Queue, *, token: str | None = None) -> "APIRouter":
    """Every route, and a lifespan that runs the queue's loop. ``token=""`` leaves the
    routes open, for an app that guards them itself."""
    require("queue", "The queue's server", "fastapi")
    from fastapi import APIRouter, HTTPException, Request

    wanted = os.environ.get(TOKEN_ENV, "") if token is None else token
    if token is None and not wanted:
        raise ValueError(
            f"Set {TOKEN_ENV}: GET /queue shows callers' numbers."
            ' Pass token="" if your app already guards this router.'
        )
    store = queue.open_store()
    board = Board(queue, store)
    kick = asyncio.Event()
    dialing: set[asyncio.Task[None]] = set()
    if not queue.offers_callbacks:
        log.info(
            "queue: no callback offers; set SHIPVOICE_QUEUE_SIP_TRUNK and SHIPVOICE_QUEUE_AGENT"
        )

    async def dial(booked: Booked) -> None:
        assert queue.dialer is not None
        try:
            room = await queue.dialer(booked)
        except (
            Exception
        ) as error:  # a busy line, no answer, a bad number: all the same here
            log.warning(
                "queue: callback %s not answered (%s)", booked.id, type(error).__name__
            )
            await store.missed(booked, type(error).__name__)
            kick.set()
            return
        await store.dialed(booked, room)

    async def loop() -> None:
        """Free dead seats and ring the callbacks whose turn came. A worker without a
        dialer leaves callbacks to one that has it."""
        while True:
            try:
                for booked in await store.sweep(pick=queue.dialer is not None):
                    task = asyncio.create_task(dial(booked))
                    dialing.add(task)
                    task.add_done_callback(dialing.discard)
            except Exception as error:  # the database went away: try again
                log.warning("queue: the loop could not run (%s)", type(error).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(kick.wait(), SWEEP_S)
            kick.clear()

    async def send() -> None:
        """Webhooks, apart from the loop: a slow receiver never holds up a callback."""
        sender = Sender(store)
        try:
            while True:
                try:
                    await sender.send()
                except Exception as error:
                    log.warning(
                        "queue: webhooks could not go out (%s)", type(error).__name__
                    )
                await asyncio.sleep(SWEEP_S)
        finally:
            await sender.aclose()

    tasks: list[asyncio.Task[None]] = []

    async def start() -> None:
        """Open the store, trying again while the database is down, then run."""
        wait = 1.0
        while True:
            try:
                await store.open()
                break
            except Exception as error:
                log.warning(
                    "queue: the database can't be reached (%s); trying again in %.0f s",
                    type(error).__name__, wait,
                )  # fmt: skip
                await asyncio.sleep(wait)
                wait = min(wait * 2, 30.0)
        run()

    def run() -> None:
        ready.set()
        tasks.extend(asyncio.create_task(job()) for job in (loop, send, board.watch))

    ready = asyncio.Event()

    @contextlib.asynccontextmanager
    async def lifespan(_: object) -> AsyncIterator[None]:
        # Never holds up the app it is mounted in for long: a database that is down
        # is tried again in the background, and the routes answer 503 meanwhile.
        try:
            await asyncio.wait_for(store.open(), OPEN_WAIT_S)
            opened = True
        except Exception as error:
            log.warning(
                "queue: the database can't be reached yet (%s)", type(error).__name__
            )
            opened = False
        starting: asyncio.Task[None] | None = None
        if opened:
            run()
        else:
            starting = asyncio.create_task(start())
        try:
            yield
        finally:
            running = [t for t in (starting, *tasks, *dialing) if t is not None]
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)
            await store.aclose()

    made = APIRouter(lifespan=lifespan)

    def guard(request: Request) -> None:
        given = request.headers.get("authorization", "")
        if wanted and not _same(given, f"Bearer {wanted}"):
            raise HTTPException(401, f"Send {TOKEN_ENV} as a Bearer token.")
        need_ready()

    def need_ready() -> None:
        if not ready.is_set():
            raise HTTPException(503, "The queue's database can't be reached yet.")

    def ours(name: str) -> None:
        if name != queue.name:
            raise HTTPException(404, f"This server runs the queue {queue.name!r}.")

    async def body_of(request: Request) -> bytes:
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MOST_BYTES:
                raise HTTPException(413, "That request is too large.")
        return body

    @made.post("/calls")
    async def arrived(request: Request, a: Arrived) -> dict[str, Any]:
        guard(request)
        ours(a.queue)
        call = Call(a.call_id, a.room, a.identity, a.name, a.number)
        answer = await store.join(
            call, a.token, callback_id=a.callback_id, offer=queue.dialer is not None
        )
        return answer.json()

    @made.post("/calls/{call_id}/beat")
    async def beat(request: Request, call_id: str, b: Beat) -> dict[str, Any]:
        guard(request)
        ours(b.queue)
        answer = await store.beat(
            call_id, b.token, offer=queue.dialer is not None, keyed=b.keyed
        )
        return answer.json()

    @made.post("/calls/{call_id}/callback")
    async def pressed(request: Request, call_id: str, p: Pressed) -> dict[str, Any]:
        guard(request)
        ours(p.queue)
        if not p.accepted:
            await store.decline(call_id, p.token)
            return {"booked": False}
        booking = await store.book_callback(call_id, p.token, p.number)
        kick.set()
        return {
            "booked": booking.callback_id is not None,
            "callback_id": booking.callback_id,
            "reason": booking.reason,
        }

    @made.post("/calls/{call_id}/left")
    async def left(request: Request, call_id: str, gone: Left) -> dict[str, Any]:
        guard(request)
        ours(gone.queue)
        changed = await store.leave(call_id, gone.token, gone.reason)
        kick.set()  # a seat may be free for the next caller or a callback
        return {"changed": changed}

    @made.get("/queue")
    async def snapshot(request: Request) -> dict[str, Any]:
        guard(request)
        return await board.snapshot()

    @made.patch("/queue/rules")
    async def change(request: Request, c: RuleChange) -> dict[str, Any]:
        guard(request)
        changes = c.model_dump(exclude_unset=True)
        for key in ("seats", "announce_every", "callback_countries"):
            if key in changes and changes[key] is None:
                raise HTTPException(422, f"{key} can't be null.")
        countries = changes.get("callback_countries") or []
        if not all(x.isdigit() and 1 <= len(x) <= 3 for x in countries):
            raise HTTPException(
                422, 'callback_countries are codes such as "1" or "44".'
            )
        if changes.get("offer_callback_after") is not None and queue.dialer is None:
            raise HTTPException(
                409, "No callbacks without a dialer: set SHIPVOICE_QUEUE_SIP_TRUNK."
            )
        try:
            if "hours" in changes:
                changes["hours"] = c.hours and Hours(
                    c.hours.weekly, timezone=c.hours.timezone, closed=c.hours.closed
                )
            if "blocked_numbers" in changes:
                changes["blocked_numbers"] = check_patterns(c.blocked_numbers or [])
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        rules = await store.change_rules(**changes)
        kick.set()
        return _rules_json(rules)

    @made.post("/events", status_code=204)
    async def events(request: Request) -> None:
        secret = os.environ.get(SECRET_ENV, "")
        if not secret:
            raise HTTPException(503, f"Set {SECRET_ENV} on this server first.")
        body = await body_of(request)
        if not _same(request.headers.get(HEADER, ""), signature(body, secret)):
            raise HTTPException(401, f"{HEADER} does not match the body.")
        try:
            event = Event.model_validate_json(body)
        except ValidationError as error:
            raise HTTPException(
                422, error.errors(include_input=False, include_url=False)
            ) from error
        if event.event != "call.ended" and not event.person:
            raise HTTPException(422, "Name the person this call is for.")
        need_ready()
        await board.take(event)

    @made.post("/livekit", status_code=204)
    async def livekit(request: Request) -> None:
        from livekit import api

        if not _livekit_ready():
            raise HTTPException(
                503, "Set LIVEKIT_API_KEY and LIVEKIT_API_SECRET first."
            )
        body = await body_of(request)
        receiver = api.WebhookReceiver(api.TokenVerifier())
        try:
            event = receiver.receive(
                body.decode(), request.headers.get("authorization", "")
            )
        except Exception as error:  # what LiveKit raises for a bad token or body varies
            raise HTTPException(401, "LiveKit did not sign this.") from error
        if event.event == "room_finished":
            need_ready()
            await store.room_closed(event.room.name)
            kick.set()

    return made


def _same(given: str, wanted: str) -> bool:
    return hmac.compare_digest(given.encode(), wanted.encode())


def make_app(queue: Queue, *, token: str, origins: Sequence[str] = ()) -> "FastAPI":
    """The server ``shipvoice-sdk queue serve`` runs."""
    require("queue", "The queue's server", "fastapi")
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.middleware.trustedhost import TrustedHostMiddleware

    app = FastAPI(
        title="ShipVoice queue", docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(origins),
        # A page on this machine, such as your dev server.
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_methods=["GET", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
    )
    if not token:
        # Without a token only this machine may ask, by a name no website can borrow.
        app.add_middleware(
            TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]
        )
    app.include_router(router(queue, token=token))

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    return app


_SERVE_ENV = "SHIPVOICE_QUEUE_SERVE"


def _served() -> "FastAPI":
    """What each of ``--workers`` builds: the queue the command was given, by env."""
    import json

    given = json.loads(os.environ[_SERVE_ENV])
    queue = Queue(given["name"], seats=given["seats"], db=given["db"])
    return make_app(
        queue, token=os.environ.get(TOKEN_ENV, ""), origins=given["origins"]
    )


def serve(
    name: str,
    seats: int,
    *,
    host: str,
    port: int,
    origins: Sequence[str],
    db: str | None = None,
    workers: int = 1,
) -> str:
    """Run the server. Returns what is wrong when it can't start."""
    require("queue", "The queue's server", "uvicorn")
    import json

    import uvicorn

    token = os.environ.get(TOKEN_ENV, "")
    if not token and host not in _LOCAL:
        return f"Set {TOKEN_ENV} first: {host} is open to others, and GET /queue shows callers' numbers."
    found = db if db is not None else os.environ.get("SHIPVOICE_QUEUE_DB", "")
    if workers > 1 and not found.startswith(("postgresql://", "postgres://")):
        return "Several workers share one queue through Postgres: give --db postgresql://..."
    os.environ[_SERVE_ENV] = json.dumps(
        {"name": name, "seats": seats, "db": found or None, "origins": list(origins)}
    )
    uvicorn.run(
        "shipvoice.queue._server:_served",
        factory=True,
        host=host,
        port=port,
        workers=workers,
        log_level="info",
    )
    return ""
