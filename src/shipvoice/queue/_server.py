"""The queue as JSON: what @shipvoice/queue-ui draws, and what other systems report.

    GET  /queue     who has a seat, who waits, who a teammate talks to
    POST /events    call.ringing, call.with_person and call.ended, from ShipVoice
                    Pro or any system that hands calls to people
    POST /livekit   LiveKit's own webhook: a closed room takes its call off the board

There is no page here, and nothing here changes a call. In an app of yours:

    app.include_router(queue.router(), prefix="/queue-api")

or on its own:

    shipvoice-sdk queue serve front-desk --seats 8

GET /queue shows callers' numbers, so it asks for SHIPVOICE_QUEUE_TOKEN as a
Bearer token. POST /events is signed with SHIPVOICE_QUEUE_WEBHOOK_SECRET, the way
the queue signs its own webhooks.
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

from ._store import Call, Entry, Person, Store, open_store
from ._webhooks import HEADER, SECRET_ENV, URL_ENV, signature

if TYPE_CHECKING:
    from fastapi import APIRouter, FastAPI

TOKEN_ENV = "SHIPVOICE_QUEUE_TOKEN"
MOST_BYTES = 64_000
_LOCAL = ("127.0.0.1", "localhost", "::1")

log = logging.getLogger("shipvoice.queue")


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

    def __init__(
        self,
        name: str,
        seats: int,
        store: Store | None = None,
        *,
        limits: dict[str, Any] | None = None,
    ) -> None:
        self.name, self.seats = name, seats
        # None from the command, which can't know what the agent's Queue was given.
        self._limits = limits or {}
        self.store = store or open_store(name, seats)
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
        """The shape of QueueSnapshot in @shipvoice/queue-ui."""
        entries, people = await self.store.entries(), await self.store.people()
        # A call a person has now is shown with them, not a second time with the AI.
        ids = {p.call.id for p in people}
        rooms = {p.call.room for p in people if p.call.room}
        shown = [
            e for e in entries if e.call.id not in ids and e.call.room not in rooms
        ]
        waiting = [e for e in entries if e.state == "waiting"]
        ringing = [p for p in people if p.state == "ringing"]
        in_use = len(entries) - len(waiting)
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
            "settings": self._settings(),
        }

    def _settings(self) -> dict[str, Any]:
        target = urlsplit(os.environ.get(URL_ENV, ""))
        return {
            **self._limits,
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

    async def room_closed(self, room: str) -> None:
        for person in await self.store.people():
            if person.call.room == room:
                await self.store.set_person(person.call.id, None)


def _who(call: Call) -> dict[str, str]:
    found = {"id": call.id, "number": call.number or call.identity or "Unknown number"}
    return {**found, "name": call.name} if call.name else found


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds")


def _livekit_ready() -> bool:
    return all(os.environ.get(k) for k in ("LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"))


def router(board: Board, *, token: str | None = None) -> "APIRouter":
    """The three routes. ``token=""`` leaves GET /queue open, for an app that guards it."""
    require("queue", "The queue's JSON server", "fastapi")
    from fastapi import APIRouter, HTTPException, Request

    wanted = os.environ.get(TOKEN_ENV, "") if token is None else token
    if token is None and not wanted:
        raise ValueError(
            f"Set {TOKEN_ENV}: GET /queue shows callers' numbers."
            ' Pass token="" if your app already guards this router.'
        )

    @contextlib.asynccontextmanager
    async def lifespan(_: object) -> AsyncIterator[None]:
        watching = asyncio.create_task(board.watch())
        try:
            yield
        finally:
            watching.cancel()
            await board.store.aclose()

    made = APIRouter(lifespan=lifespan)

    async def body_of(request: Request) -> bytes:
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MOST_BYTES:
                raise HTTPException(413, "That request is too large.")
        return body

    @made.get("/queue")
    async def queue(request: Request) -> dict[str, Any]:
        given = request.headers.get("authorization", "")
        if wanted and not _same(given, f"Bearer {wanted}"):
            raise HTTPException(401, f"Send {TOKEN_ENV} as a Bearer token.")
        return await board.snapshot()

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
            await board.room_closed(event.room.name)

    return made


def _same(given: str, wanted: str) -> bool:
    return hmac.compare_digest(given.encode(), wanted.encode())


def make_app(board: Board, *, token: str, origins: Sequence[str] = ()) -> "FastAPI":
    """The server ``shipvoice-sdk queue serve`` runs."""
    require("queue", "The queue's JSON server", "fastapi")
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
        allow_methods=["GET"],
        allow_headers=["Authorization"],
    )
    if not token:
        # Without a token only this machine may ask, by a name no website can borrow.
        app.add_middleware(
            TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]
        )
    app.include_router(router(board, token=token))
    return app


def serve(
    name: str, seats: int, *, host: str, port: int, origins: Sequence[str]
) -> str:
    """Run the server. Returns what is wrong when it can't start."""
    require("queue", "The queue's JSON server", "uvicorn")
    import uvicorn

    token = os.environ.get(TOKEN_ENV, "")
    if not token and host not in _LOCAL:
        return f"Set {TOKEN_ENV} first: {host} is open to others, and GET /queue shows callers' numbers."
    app = make_app(Board(name, seats), token=token, origins=origins)
    uvicorn.run(app, host=host, port=port)
    return ""
