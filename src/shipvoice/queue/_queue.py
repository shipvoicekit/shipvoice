"""The queue a developer names once, and each call's place in it."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Literal

from livekit import rtc
from livekit.agents import AgentSession, AudioConfig, BuiltinAudioClip, JobContext

from ._store import RENEW_S, Call, OpenStore, Place, Store, open_store
from ._webhooks import Webhooks

if TYPE_CHECKING:
    from fastapi import APIRouter

HOLD_MUSIC = AudioConfig(BuiltinAudioClip.HOLD_MUSIC, volume=0.8)

Outcome = Literal["seated", "hung_up", "timed_out", "full", "replaced"]

log = logging.getLogger("shipvoice.queue")


def position_in_line(position: int) -> str:
    return f"You are number {position} in line."


class Queue:
    """A line of callers for a fixed number of seats.

    ``seats`` is how many callers the AI talks to at once, over every server that
    shares the queue. ``max_waiting`` and ``max_wait`` (seconds) end the wait: the
    ``QueueTask`` then gives False, and its ``outcome`` says "full" or "timed_out",
    with the caller still on the line for you to say something to.

    The line is kept at ``url``, or ``SHIPVOICE_QUEUE_URL``, or in a file on this
    machine. ``store`` keeps it in a place of your own instead: a function, or a
    ``Store`` class, that takes the queue's name and seats and gives a ``Store``.
    Each call opens one and closes it at its end, and ``router()`` does the same
    for as long as its app runs.

    ``announce`` turns a place in line into the sentence a held caller hears, in
    the session's voice, when the place changes and at most every
    ``announce_every`` seconds. None says nothing. ``hold_audio`` is any LiveKit
    audio source, or None for silence.
    """

    def __init__(
        self,
        name: str,
        *,
        seats: int,
        url: str | None = None,
        store: OpenStore | None = None,
        max_waiting: int | None = None,
        max_wait: float | None = None,
        hold_audio: AudioConfig | str | None = HOLD_MUSIC,
        announce: Callable[[int], str] | None = position_in_line,
        announce_every: float = 20.0,
    ) -> None:
        if not name or seats < 1:
            raise ValueError("A queue needs a name and at least one seat.")
        if url is not None and store is not None:
            raise ValueError("Give a queue a url or a store, not both.")
        self.name = name
        self.seats = seats
        self.url = url
        self.store = store
        self.max_waiting = max_waiting
        self.max_wait = max_wait
        self.hold_audio = hold_audio
        self.announce = announce
        self.announce_every = announce_every
        self._lines: dict[str, Line] = {}

    def router(self, *, token: str | None = None) -> APIRouter:
        """The queue as JSON, for a FastAPI app of yours. See ``shipvoice.queue._server``."""
        from ._server import Board, router

        board = Board(
            self.name,
            self.seats,
            self._open_store(),
            limits={"maxWaiting": self.max_waiting, "maxWaitSeconds": self.max_wait},
        )
        return router(board, token=token)

    def _open_store(self) -> Store:
        if self.store is not None:
            return self.store(self.name, self.seats)
        return open_store(self.name, self.seats, self.url)

    def _line(
        self, ctx: JobContext, session: AgentSession[Any], caller: rtc.RemoteParticipant
    ) -> Line:
        """This call's place. A second ``QueueTask`` in the call finds the first one's."""
        found = self._lines.get(ctx.job.id)
        if found is None:
            found = self._lines[ctx.job.id] = Line(self, ctx, session, caller)
        return found


class Line:
    """One call's place in a queue, renewed until the caller leaves or the call ends."""

    def __init__(
        self,
        queue: Queue,
        ctx: JobContext,
        session: AgentSession[Any],
        caller: rtc.RemoteParticipant,
    ) -> None:
        self.webhooks = Webhooks()
        self.call = _call(ctx, caller)
        self.over = asyncio.Event()
        self.seated = False
        self._queue = queue
        self._store = queue._open_store()
        self._token = secrets.token_hex(8)
        self._joined_at = 0.0
        self._lock = asyncio.Lock()
        self._renewing: asyncio.Task[None] | None = None
        self._leaving: asyncio.Task[None] | None = None
        self._room = ctx.room
        self._room.on("participant_disconnected", self._on_left)
        session.on("close", self._on_close)
        ctx.add_shutdown_callback(self._on_shutdown)
        if caller.identity not in self._room.remote_participants:
            self.release("hung_up")  # left before the handler above was on

    def tell(self, event: str, **fields: object) -> None:
        caller = {
            key: value
            for key in ("identity", "name", "number")
            if (value := getattr(self.call, key))
        }
        self.webhooks.emit(
            event,
            queue=self._queue.name,
            call_id=self.call.id,
            room=self.call.room,
            caller=caller,
            **fields,
        )

    async def step(self) -> Place | None:
        """Renew the place, and take a seat when it is this call's turn.

        None when the store could not be reached or the call is over. A call
        that waits then goes on waiting, and one that talks goes on talking.
        """
        # Shielded: a step cut short could still write the row, after release() freed it.
        return await asyncio.shield(asyncio.ensure_future(self._step()))

    async def _step(self) -> Place | None:
        async with self._lock:
            if self.over.is_set():
                return None
            try:
                place = await self._store.step(
                    self.call,
                    self._token,
                    join=not self._joined_at,
                    seated=self.seated,
                    since=self._joined_at,
                )
            except Exception as error:
                log.warning(
                    "queue: the store did not answer (%s), trying again", _brief(error)
                )
                return None
            if place.state == "replaced":
                return place
            self._joined_at = place.joined_at
            self.seated = place.state == "seated"
            return place

    def sit(self, waited_s: float) -> None:
        """The call has its seat: keep it until the call is over."""
        self.tell("call.seated", waited_s=round(waited_s, 1))
        self._renewing = asyncio.create_task(self._renew())

    async def _renew(self) -> None:
        while True:
            try:
                await asyncio.wait_for(self.over.wait(), RENEW_S)
                return
            except TimeoutError:
                place = await self.step()
            if place and place.state == "replaced":
                log.warning("queue: another process answers call %s now", self.call.id)
                self.release("replaced")

    def release(self, outcome: Outcome) -> None:
        """Free the place, once. The rest of the call goes on without one."""
        if self.over.is_set():
            return
        self.over.set()
        self._queue._lines.pop(self.call.id, None)
        self._room.off("participant_disconnected", self._on_left)
        if outcome == "full":
            self.tell(
                "queue.full", seats=self._queue.seats, limit=self._queue.max_waiting
            )
        elif outcome != "replaced":
            reason = "finished" if self.seated else outcome
            self.tell("call.left", reason=reason)
        self._leaving = asyncio.create_task(self._leave())

    async def _leave(self) -> None:
        async with self._lock:
            try:
                await self._store.leave(self.call.id, self._token)
            except Exception as error:
                # The lease frees it a few seconds from now.
                log.warning("queue: could not free a place (%s)", _brief(error))

    def _on_left(self, participant: rtc.RemoteParticipant) -> None:
        # Any way of leaving counts. The session only closes itself on some of them.
        if participant.identity == self.call.identity:
            self.release("hung_up")

    def _on_close(self, *_: object) -> None:
        self.release("hung_up")

    async def _on_shutdown(self) -> None:
        self.release("hung_up")
        if self._leaving:
            await self._leaving
        await self.webhooks.flush()
        await self._store.aclose()


def _call(ctx: JobContext, caller: rtc.RemoteParticipant) -> Call:
    attributes: Mapping[str, str] = caller.attributes
    return Call(
        id=ctx.job.id,
        room=ctx.room.name,
        identity=caller.identity,
        name=caller.name,
        number=attributes.get("sip.phoneNumber", ""),
    )


def _brief(error: Exception) -> str:
    # The type only: a Redis error's text can hold the address and its password.
    return type(error).__name__
