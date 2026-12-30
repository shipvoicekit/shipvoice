"""The Learner: gives the agent its approved answers, hears each call, then learns from it."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentSession,
    AgentTask,
    JobContext,
    StopResponse,
    inference,
    room_io,
    utils,
)
from livekit.agents import llm as lk
from livekit.agents.llm.chat_context import Instructions

from shipvoice.learning._learn import PAST_LIMIT, Suggestion, learn
from shipvoice.learning._store import Store, open_store
from shipvoice.redact import Redactor, Turn

log = logging.getLogger("shipvoice.learning")

#: At most this many approved answers go in the agent's instructions, the newest
#: ones, so the prompt stays small. Past that, use a knowledge base.
APPROVED_LIMIT = 100

_APPROVED = """\

Answers your team has approved. When a caller asks one of these, answer with it, \
even where the instructions above say something else:
"""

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
    model: lk.LLM[Any] | None = None
    known: str = ""
    #: The agent the call is about, once it runs: not a task it started, such as
    #: asking for consent or waiting in a queue.
    agent: Agent | None = None
    #: The approved answers this call's agent was given, as instructions text.
    answers: str = ""
    caller: str = ""
    caller_name: str = ""
    teammate_names: list[str] = field(default_factory=list)
    heard: list[_Heard] = field(default_factory=list)
    listeners: dict[str, AgentSession[Any]] = field(default_factory=dict)
    tasks: set[asyncio.Task[Any]] = field(default_factory=set)


class _Listener(Agent):
    """Never answers. The teammate's words are kept from the transcript, not
    here: LiveKit skips this while a session closes, so a teammate who answers
    and hangs up at once would be lost."""

    def __init__(self) -> None:
        super().__init__(instructions="Only listen.")

    async def on_user_turn_completed(
        self, turn_ctx: lk.ChatContext, new_message: lk.ChatMessage
    ) -> None:
        raise StopResponse()


#: The kinds of participant that are people: in a browser or app, on the phone,
#: or through a connector. Agents, recorders and bridges are not listened to.
_PEOPLE = {
    rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD,
    rtc.ParticipantKind.PARTICIPANT_KIND_SIP,
    rtc.ParticipantKind.PARTICIPANT_KIND_CONNECTOR,
}


def _keeper(
    call: _Call, speaker: str, name: Callable[[], str]
) -> Callable[[Any], None]:
    """Keeps each final transcript of one session as a turn, stamped when heard."""

    def on_heard(ev: Any) -> None:
        text = ev.transcript or ""
        if ev.is_final and text.strip():
            call.heard.append(_Heard(Turn(speaker, text), time.time(), name()))

    return on_heard


# Calls by job id. LiveKit runs each job in its own process and sends it the
# session end function by pickling, so that function cannot carry the call:
# the calls live here, in the module, and the function holds only yours.
_CALLS: dict[str, _Call] = {}


def _instructions(agent: Agent) -> str:
    instructions = agent.instructions
    if isinstance(instructions, Instructions):
        return instructions.render(modality="audio")
    return instructions or ""


def _current(session: AgentSession[Any]) -> Agent | None:
    try:
        return session.current_agent
    except RuntimeError:  # no agent yet
        return None


def _part(session: AgentSession[Any], name: str, *agents: Agent | None) -> Any:
    """The ``llm``, ``stt`` or ``vad`` in use: the first of the agents' own, as in
    LiveKit's starter, else the session's."""
    for agent in agents:
        own = getattr(agent, name, None)
        if own is not None and utils.is_given(own):
            return own
    return getattr(session, name)


def approved_answers(suggestions: Sequence[Suggestion]) -> str:
    """The text that goes after the agent's instructions, or "" when there is
    nothing to add. An answer that is empty or still holds a mask is left out."""
    lines = [
        f"- {' '.join(s.question.split())}\n  {' '.join(s.answer.split())}"
        for s in suggestions
        if s.status == "approved" and not s.needs_person
    ]
    return _APPROVED + "\n".join(lines) if lines else ""


def _holds(agent: Agent, answers: str) -> bool:
    now = agent.instructions
    return answers in (now.common if isinstance(now, Instructions) else now)


async def _teach(session: AgentSession[Any], answers: str) -> None:
    agent = session.current_agent
    if _holds(agent, answers):
        return
    now = agent.instructions
    if not isinstance(now, Instructions):
        await agent.update_instructions(now + answers)
        return
    model = agent.llm if isinstance(agent.llm, lk.RealtimeModel) else session.llm
    if isinstance(model, lk.RealtimeModel) and not isinstance(agent.llm, lk.LLM):
        # A running realtime session takes them as plain text only.
        await agent.update_instructions(now.render(modality="audio") + answers)
        return
    try:
        await agent.update_instructions(
            Instructions(  # type: ignore[arg-type]
                now.common + answers,
                audio=now.audio,
                text=now.text,
                dynamic=now.dynamic,
            )
        )
    except ValueError:
        # LiveKit 1.9 sets them on a running agent, then fails to log the change,
        # as its log entry takes plain text only. The next reply has them.
        if not _holds(agent, answers):
            raise


class Learner:
    """Learns what your agent could not answer. Each such question is kept, with
    the answer if a teammate gave one on the call. A person answers or approves
    it, and from the next call the agent has it. Nothing reaches the agent
    without that person.

    Every argument is optional. ``llm`` defaults to the agent's own model and
    ``known`` to the agent's instructions, so ``Learner()`` is enough. ``llm``
    can be a LiveKit LLM or a LiveKit Inference model name such as
    "openai/gpt-4.1-mini". ``scope`` says what is worth learning.
    ``redactor`` masks the call before the model and the store see it.
    ``store`` keeps suggestions between calls: a postgresql:// URL, a SQLite file
    (the default) or your own ``Store``. ``on_suggestion`` is told each new
    suggestion, and each one heard again that still waits for a person.
    ``teach=False`` leaves the agent's instructions alone, for when approved
    answers go to your knowledge base instead.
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
        teach: bool = True,
        timeout: float = 60.0,
    ) -> None:
        self._llm = llm
        self._known = known
        self._scope = scope
        self._redactor = redactor
        self._store: Store = store if isinstance(store, Store) else open_store(store)
        self._on_suggestion = on_suggestion
        self._teach = teach
        self._timeout = timeout

    @property
    def store(self) -> Store:
        """Where suggestions are kept."""
        return self._store

    def _look(self, call: _Call, *, over: bool = False) -> None:
        """Take the model and what is known from the agent, once. A task that
        runs first has neither, so wait for the agent, or for the call to end."""
        agent = _current(call.session)
        if call.agent is not None or agent is None:
            return
        if isinstance(agent, AgentTask) and not over:
            return
        call.agent = agent
        if self._llm is None:
            model = _part(call.session, "llm", agent)
            call.model = model if isinstance(model, lk.LLM) else None
        if self._known is None:
            known = _instructions(agent)
            call.known = known.replace(call.answers, "") if call.answers else known

    def attach(self, ctx: JobContext, session: AgentSession[Any]) -> None:
        """Give the agent its approved answers and start keeping this call's
        turns. Call it after ``session.start``, so your session stays the job's
        main one."""
        model = inference.LLM(self._llm) if isinstance(self._llm, str) else self._llm
        call = _Call(self, session, model, self._known or "")
        self._look(call)
        _CALLS[ctx.job.id] = call

        def caller() -> str:
            rio = session.room_io
            lp = rio.linked_participant if rio else None
            call.caller_name = call.caller_name or (lp.name if lp else "")
            return call.caller_name

        # From the transcript, not the chat history: an agent that stays quiet
        # (StopResponse) never adds the caller's words to its history.
        on_heard = _keeper(call, "caller", caller)

        def spawn(work: Awaitable[Any]) -> None:
            task = asyncio.ensure_future(work)
            call.tasks.add(task)
            task.add_done_callback(call.tasks.discard)

        def on_item(ev: Any) -> None:
            item = ev.item
            if isinstance(item, lk.AgentHandoff):
                spawn(self._give(call))
            elif isinstance(item, lk.ChatMessage) and item.role == "assistant":
                text = item.text_content or ""
                if text.strip():
                    call.heard.append(_Heard(Turn("agent", text), item.created_at))

        session.on("user_input_transcribed", on_heard)
        session.on("conversation_item_added", on_item)

        async def listen(p: rtc.RemoteParticipant) -> None:
            try:
                await self._maybe_listen(ctx, call, p)
            except Exception as e:
                log.error("learning: could not listen (%s)", type(e).__name__)

        def on_joined(p: rtc.RemoteParticipant) -> None:
            spawn(listen(p))

        ctx.room.on("participant_connected", on_joined)
        for p in ctx.room.remote_participants.values():
            on_joined(p)
        if self._teach:
            spawn(self._load(call))

    async def _load(self, call: _Call) -> None:
        """Read the approved answers, for the agent now and any it hands off to."""
        try:
            kept = await self.store.recent(APPROVED_LIMIT, "approved")
        except Exception as e:  # the call goes on without them
            log.error("learning: no approved answers (%s)", type(e).__name__)
            return
        if len(kept) == APPROVED_LIMIT:
            log.warning(
                "learning: the agent gets at most %d approved answers; move some to "
                "its instructions or a knowledge base",
                APPROVED_LIMIT,
            )
        call.answers = approved_answers(kept)
        await self._give(call)

    async def _give(self, call: _Call) -> None:
        self._look(call)
        if not call.answers:
            return
        try:
            await _teach(call.session, call.answers)
        except Exception as e:
            log.error("learning: could not add the answers (%s)", type(e).__name__)

    async def _maybe_listen(
        self, ctx: JobContext, call: _Call, p: rtc.RemoteParticipant
    ) -> None:
        if p.kind not in _PEOPLE:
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
        name = p.name
        agents = (_current(call.session), call.agent)
        ears = _part(call.session, "stt", *agents)
        if ears is None:
            log.warning(
                "learning: the session has no speech-to-text to hear a teammate with"
            )
            return
        listener: AgentSession[Any] = AgentSession(
            stt=ears, vad=_part(call.session, "vad", *agents)
        )
        listener.on("user_input_transcribed", _keeper(call, "teammate", lambda: name))
        call.listeners[p.identity] = listener
        if name:
            call.teammate_names.append(name)
        try:
            await listener.start(
                agent=_Listener(),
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
        except Exception as e:
            call.listeners.pop(p.identity, None)
            log.error("learning: could not listen to a teammate (%s)", type(e).__name__)
            return
        log.info("learning: listening to a teammate")

    def at_end(self, then: SessionEnd | None = None) -> _SessionEnd:
        """Your session end function, then learning from the call.

        Pass it as ``on_session_end``. ``then`` runs first and must be a
        module-level function, as LiveKit sends it to the job's process by
        pickling. If it fails, its error still reaches LiveKit's log, after
        learning. If learning fails, the log names only the kind of error."""
        return _SessionEnd(then)

    async def _learn(self, ctx: JobContext, call: _Call) -> None:
        heard = sorted(call.heard, key=lambda h: h.at)
        turns = [h.turn for h in heard]
        spoke = {t.speaker for t in turns}
        if "teammate" not in spoke and not {"caller", "agent"} <= spoke:
            return
        if call.session is not None:
            self._look(call, over=True)
        if call.model is None:
            log.warning("learning: no LLM to learn with; pass Learner(llm=...)")
            return
        if self._redactor is not None:
            names = [n for n in (call.caller_name, *call.teammate_names) if n]
            turns = (await self._redactor.redact(turns, names=names)).turns
        store = self.store
        past = await store.recent(PAST_LIMIT)
        learned = await learn(
            turns,
            llm=call.model,
            known=call.known + call.answers,
            scope=self._scope,
            past=past,
            call=ctx.job.id,
        )
        told: list[Suggestion] = []
        for s in learned.new:  # it can be an old one the model was not shown
            kept = await store.add(s)
            if kept.waits:
                told.append(kept)
        unanswered = {s.id for s in past if s.status == "unanswered"}
        for s in learned.repeats:
            # Only an answer from this call: a person may have decided since the
            # earlier one was read.
            answer = s.answer if s.id in unanswered else s.newer
            again = await store.add_quote(s.id, s.quotes[-1], answer)
            if again is not None and again.waits:
                told.append(again)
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
        failed: Exception | None = None
        if self.then is not None:
            try:
                result = self.then(ctx)
                if asyncio.iscoroutine(result):
                    await result
            except Exception as e:  # theirs failed: learn, then let LiveKit log it
                failed = e
        try:
            await self._learn(ctx)
        finally:
            if failed is not None:
                raise failed

    async def _learn(self, ctx: JobContext) -> None:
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
