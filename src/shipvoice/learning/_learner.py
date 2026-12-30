"""The Learner: keeps each call's turns, the teammates' included."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from livekit import rtc
from livekit.agents import Agent, AgentSession, JobContext, StopResponse, llm, room_io

log = logging.getLogger("shipvoice.learning")

Speaker = Literal["caller", "agent", "teammate"]
SessionEnd = Callable[[JobContext], Awaitable[Any] | Any]
CallDone = Callable[[JobContext, list["Turn"]], Awaitable[Any] | Any]


@dataclass(frozen=True)
class Turn:
    """One thing someone said in the call."""

    speaker: Speaker
    text: str
    #: Seconds since the epoch, when the turn was finished.
    at: float
    #: The name the person joined with; empty for the agent.
    name: str = ""


@dataclass
class _Call:
    session: AgentSession[Any]
    caller: str = ""
    turns: list[Turn] = field(default_factory=list)
    listeners: dict[str, AgentSession[Any]] = field(default_factory=dict)
    tasks: set[asyncio.Task[Any]] = field(default_factory=set)


class _Listener(Agent):
    """Hears one teammate and never answers."""

    def __init__(self, call: _Call, name: str) -> None:
        super().__init__(instructions="Only listen.")
        self._call = call
        self._name = name

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        text = new_message.text_content or ""
        if text.strip():
            self._call.turns.append(Turn("teammate", text, time.time(), self._name))
        raise StopResponse()


# Calls by job id. LiveKit runs each job in its own process and sends it the
# session end function by pickling, so that function gets a copy of the Learner:
# the calls must live here, in the module, not on the instance.
_CALLS: dict[str, _Call] = {}


class Learner:
    """Keeps every call's turns and hands them on when the call ends.

    ``on_call`` gets the call's turns in the order they were said. Learning from
    them comes next; for now this is the part that hears the team.
    """

    def __init__(self, *, on_call: CallDone | None = None) -> None:
        self._on_call = on_call

    def attach(self, ctx: JobContext, session: AgentSession[Any]) -> None:
        """Start keeping this call's turns. Call it after ``session.start``, so
        your session stays the job's main one."""
        call = _Call(session=session)
        _CALLS[ctx.job.id] = call

        def on_heard(ev: Any) -> None:
            # From the transcript, not the chat history: an agent that stays
            # quiet (StopResponse) never adds the caller's words to its history.
            text = ev.transcript or ""
            if ev.is_final and text.strip():
                rio = session.room_io
                lp = rio.linked_participant if rio else None
                name = (lp.name or lp.identity) if lp else ""
                call.turns.append(Turn("caller", text, time.time(), name))

        def on_item(ev: Any) -> None:
            item = ev.item
            if isinstance(item, llm.ChatMessage) and item.role == "assistant":
                text = item.text_content or ""
                if text.strip():
                    call.turns.append(Turn("agent", text, item.created_at))

        session.on("user_input_transcribed", on_heard)
        session.on("conversation_item_added", on_item)

        def on_joined(p: rtc.RemoteParticipant) -> None:
            task = asyncio.create_task(self._maybe_listen(ctx, call, p))
            call.tasks.add(task)
            task.add_done_callback(call.tasks.discard)

        ctx.room.on("participant_connected", on_joined)
        for p in ctx.room.remote_participants.values():
            on_joined(p)

    async def _maybe_listen(
        self, ctx: JobContext, call: _Call, p: rtc.RemoteParticipant
    ) -> None:
        if p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
            return
        rio = call.session.room_io
        linked = rio.linked_participant if rio else None
        if linked is None and rio is not None:
            # The first person in the room is the caller: wait until the session
            # has linked them before deciding who is a teammate.
            for _ in range(100):
                await asyncio.sleep(0.1)
                if (linked := rio.linked_participant) is not None:
                    break
        if linked is None:
            return
        call.caller = linked.identity
        if p.identity == linked.identity or p.identity in call.listeners:
            return
        name = p.name or p.identity
        if call.session.stt is None:
            log.warning(
                "learning: the session has no speech-to-text to hear a teammate with"
            )
            return
        listener: AgentSession[Any] = AgentSession(
            stt=call.session.stt, vad=call.session.vad
        )
        call.listeners[p.identity] = listener
        await listener.start(
            agent=_Listener(call, name),
            room=ctx.room,
            room_options=room_io.RoomOptions(
                participant_identity=p.identity,
                audio_input=True,
                audio_output=False,
                text_input=False,
                text_output=False,
                close_on_disconnect=False,
            ),
        )
        log.info("learning: listening to a teammate")

    def at_end(self, then: SessionEnd | None = None) -> _SessionEnd:
        """Your session end function, then the call's turns to ``on_call``.

        Pass it as ``on_session_end``. ``then`` must be a module-level function,
        as LiveKit sends it to the job's process by pickling."""
        return _SessionEnd(self, then)


@dataclass(frozen=True)
class _SessionEnd:
    learner: Learner
    then: SessionEnd | None

    async def __call__(self, ctx: JobContext) -> None:
        if self.then is not None:
            try:
                result = self.then(ctx)
                if asyncio.iscoroutine(result):
                    await result
            except Exception as e:  # theirs failed: say so, then still learn
                log.error(
                    "learning: session end function failed (%s)", type(e).__name__
                )
        call = _CALLS.pop(ctx.job.id, None)
        if call is None:
            return
        for task in list(call.tasks):
            task.cancel()
        for listener in call.listeners.values():
            try:
                await listener.aclose()
            except Exception as e:
                log.warning("learning: listener close failed (%s)", type(e).__name__)
        turns = sorted(call.turns, key=lambda t: t.at)
        on_call = self.learner._on_call
        if on_call is None:
            return
        try:
            result = on_call(ctx, turns)
            if asyncio.iscoroutine(result):
                await result
        except Exception as e:
            log.error("learning: on_call failed (%s)", type(e).__name__)
