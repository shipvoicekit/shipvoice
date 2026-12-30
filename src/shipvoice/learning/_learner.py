"""The Learner: hears the team in each call, then learns from it when the call ends."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    StopResponse,
    inference,
    room_io,
)
from livekit.agents import llm as lk

from shipvoice.learning._learn import PAST_LIMIT, Suggestion, learn
from shipvoice.learning._store import SQLiteStore, Store
from shipvoice.redact import Redactor, Turn

log = logging.getLogger("shipvoice.learning")

SessionEnd = Callable[[JobContext], Awaitable[Any] | Any]
OnSuggestion = Callable[[JobContext, Suggestion], Awaitable[Any] | Any]


@dataclass(frozen=True)
class _Heard:
    turn: Turn
    #: Seconds since the epoch, when the turn was finished.
    at: float
    name: str = ""


@dataclass
class _Call:
    learner: Learner
    session: AgentSession[Any]
    model: lk.LLM[Any] | None
    known: str
    caller: str = ""
    caller_name: str = ""
    heard: list[_Heard] = field(default_factory=list)
    listeners: dict[str, AgentSession[Any]] = field(default_factory=dict)
    tasks: set[asyncio.Task[Any]] = field(default_factory=set)


class _Listener(Agent):
    """Hears one teammate and never answers."""

    def __init__(self, call: _Call, name: str) -> None:
        super().__init__(instructions="Only listen.")
        self._call = call
        self._name = name

    async def on_user_turn_completed(
        self, turn_ctx: lk.ChatContext, new_message: lk.ChatMessage
    ) -> None:
        text = new_message.text_content or ""
        if text.strip():
            self._call.heard.append(
                _Heard(Turn("teammate", text), time.time(), self._name)
            )
        raise StopResponse()


# Calls by job id. LiveKit runs each job in its own process and sends it the
# session end function by pickling, so that function cannot carry the call:
# the calls live here, in the module, and the function holds only yours.
_CALLS: dict[str, _Call] = {}


def _instructions(session: AgentSession[Any]) -> str:
    try:
        return str(session.current_agent.instructions or "")
    except RuntimeError:  # no agent yet
        return ""


class Learner:
    """Learns from your team: when a teammate joins a call and answers what the
    agent could not, the question and their answer become a suggestion for a
    person to approve. Nothing reaches the agent without that person.

    Every argument is optional. ``llm`` defaults to the session's own model and
    ``known`` to the agent's instructions, so ``Learner()`` is enough. ``llm``
    can be a LiveKit LLM or a LiveKit Inference model name such as
    "openai/gpt-4.1-mini". ``scope`` says what is worth learning.
    ``redactor`` masks the call before the model and the store see it.
    ``store`` keeps suggestions between calls (a SQLite file by default, see
    ``SQLiteStore``). ``on_suggestion`` is told each new suggestion, and each
    open one heard again.
    """

    def __init__(
        self,
        *,
        llm: lk.LLM[Any] | str | None = None,
        known: str | None = None,
        scope: str = "",
        redactor: Redactor | None = None,
        store: Store | str | None = None,
        on_suggestion: OnSuggestion | None = None,
        timeout: float = 60.0,
    ) -> None:
        self._llm = llm
        self._known = known
        self._scope = scope
        self._redactor = redactor
        self._store = store
        self._on_suggestion = on_suggestion
        self._timeout = timeout

    @property
    def store(self) -> Store:
        """Where suggestions are kept."""
        if not isinstance(self._store, Store):
            self._store = SQLiteStore(self._store)
        return self._store

    def _model(self, session: AgentSession[Any]) -> lk.LLM[Any] | None:
        if isinstance(self._llm, str):
            return inference.LLM(model=self._llm)
        if self._llm is not None:
            return self._llm
        return session.llm if isinstance(session.llm, lk.LLM) else None

    def attach(self, ctx: JobContext, session: AgentSession[Any]) -> None:
        """Start keeping this call's turns. Call it after ``session.start``, so
        your session stays the job's main one."""
        known = self._known if self._known is not None else _instructions(session)
        call = _Call(self, session, self._model(session), known)
        _CALLS[ctx.job.id] = call

        def on_heard(ev: Any) -> None:
            # From the transcript, not the chat history: an agent that stays
            # quiet (StopResponse) never adds the caller's words to its history.
            text = ev.transcript or ""
            if ev.is_final and text.strip():
                rio = session.room_io
                lp = rio.linked_participant if rio else None
                name = (lp.name or lp.identity) if lp else ""
                call.caller_name = call.caller_name or name
                call.heard.append(_Heard(Turn("caller", text), time.time(), name))

        def on_item(ev: Any) -> None:
            item = ev.item
            if isinstance(item, lk.ChatMessage) and item.role == "assistant":
                text = item.text_content or ""
                if text.strip():
                    call.heard.append(_Heard(Turn("agent", text), item.created_at))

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
        """Your session end function, then learning from the call.

        Pass it as ``on_session_end``. ``then`` runs first and must be a
        module-level function, as LiveKit sends it to the job's process by
        pickling. If learning fails, the log names only the kind of error."""
        return _SessionEnd(then)

    async def _learn(self, ctx: JobContext, call: _Call) -> None:
        heard = sorted(call.heard, key=lambda h: h.at)
        turns = [h.turn for h in heard]
        if not any(t.speaker == "teammate" for t in turns):
            return
        if call.model is None:
            log.warning("learning: no LLM to learn with; pass Learner(llm=...)")
            return
        if self._redactor is not None:
            names = [call.caller_name] if call.caller_name else []
            turns = (await self._redactor.redact(turns, names=names)).turns
        store = self.store
        learned = await learn(
            turns,
            llm=call.model,
            known=call.known,
            scope=self._scope,
            past=await store.recent(PAST_LIMIT),
            call=ctx.job.id,
        )
        told: list[Suggestion] = []
        for s in learned.new:
            told.append(await store.add(s))
        for s in learned.repeats:
            kept = await store.add_quote(s.id, s.quotes[-1])
            if kept is not None and kept.status == "open":
                told.append(kept)
        log.info(
            "learning: %d new, %d heard again, %d left out",
            len(learned.new),
            len(learned.repeats),
            len(learned.left_out),
        )
        if self._on_suggestion is None:
            return
        for s in told:
            try:
                result = self._on_suggestion(ctx, s)
                if asyncio.iscoroutine(result):
                    await result
            except Exception as e:
                log.error("learning: on_suggestion failed (%s)", type(e).__name__)


@dataclass(frozen=True)
class _SessionEnd:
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
        learner = call.learner
        try:
            await asyncio.wait_for(learner._learn(ctx, call), learner._timeout)
        except Exception as e:
            log.error("learning: failed (%s)", type(e).__name__)
