"""One call's register, step by step.

``RegisterCall`` holds everything a register needs for one call: the rules, the
moment read for each caller message, the newest tone heard and the replies the
caller heard. ``Register`` uses it for you. An agent with its own ``llm_node`` can
call the steps itself, in its own order:

- ``instructions()``: the rules as a block for the instructions.
- ``delivery()``: the same rules as notes for a voice that takes them.
- ``hear(event)``: reads a final transcript's voice profile, when ``tone`` is on.
- ``prepare(chat_ctx)``: a copy of the conversation with the rules and this reply's
  moment note, and the ``Turn`` it answers. The stored history is never changed.
- ``clean(stream, turn)``: the reply with its topic marker taken out.
- ``quiet()``: instructions for checking in on a caller who has gone quiet.
- ``on_moment(name, callback)``: calls you back when a caller message shows a
  moment, once ``attach(session)`` is called.
- ``replies``: one ``Reply`` for each reply the caller really heard, once
  ``attach(session)`` is called.

A caller message's moment is read once, by the message's id: every generation for
that message, after a tool call or a second try, gets the same note.
"""

from __future__ import annotations

import asyncio
import inspect
import re
from collections import OrderedDict
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from livekit.agents import llm

from . import engine
from .settings import Moment, Rules

# How the rules rank when they pull different ways.
ORDER = (
    "When these pull different ways, the moment comes first, then the topic, then"
    " the caller, then the channel."
)
_WHO = {
    "first_time": "a first-time caller",
    "returning": "a regular, who has been in touch before",
}
# Caller messages and unheard replies kept per call.
_KEEP = 16


@dataclass(frozen=True)
class Reply:
    """One reply the caller heard, and the register it was spoken in.

    ``reason`` says what noticed the moment: "words", "model", "tone", "marker"
    (hard news, which the model marks itself), "silence", or "" for no moment.
    ``interrupted`` is True when the caller cut the reply short; ``text`` is then
    what was heard."""

    caller: str
    channel: str
    topic: str
    moment: str
    reason: str
    tone: str
    text: str
    interrupted: bool
    message_id: str


@dataclass
class Turn:
    """One generation's register: the caller message it answers and its moment."""

    message_id: str
    moment: str = ""
    reason: str = ""
    tone: str = ""
    topic: str = ""
    text: str = ""


OnMoment = Callable[[Turn], Awaitable[None] | None]


@dataclass
class _Read:
    moment: str = ""
    reason: str = ""
    tone: str = ""


@dataclass
class _Marks:
    """What a reply's markers said: the first topic, and hard news."""

    topic: str = ""
    hard_news: bool = False
    seen: bool = False

    def add(self, attrs: Mapping[str, str]) -> None:
        self.seen = True
        topic = attrs.get("topic", "")
        if topic and not self.topic:
            self.topic = topic
        if attrs.get("moment") == "hard_news":
            self.hard_news = True


# A marker the model wrote without its name, such as <topic="billing"/>: seen on
# real calls once a few replies have gone by.
_BARE = re.compile(r'<\s*((?:(?:topic|moment)="[^"]*"\s*)+)/?\s*>')
_NAMES = ("register", "topic", "moment")


def _named(tail: str) -> bool:
    """True when the text opens with a marker's name, as an unclosed marker does."""
    rest = tail[1:].lstrip()
    return tail.startswith("<") and any(rest.startswith(n) for n in _NAMES)


def _opening(tail: str) -> bool:
    """True when the text may be the start of a marker still to come."""
    if not tail.startswith("<") or ">" in tail:
        return False
    rest = tail[1:].lstrip()
    return _named(tail) or any(n.startswith(rest) for n in _NAMES)


class _Cleaner:
    """Takes every marker out of the text, wherever it falls, and remembers what
    it said. A possible marker split across chunks is held until it can be told
    apart; the reply's leading space before the first words is dropped."""

    def __init__(self, marks: _Marks) -> None:
        self.pending = ""
        self.started = False
        self.marks = marks

    def _strip(self, text: str) -> str:
        for pattern in (engine._MARKER, _BARE):
            for found in pattern.finditer(text):
                self.marks.add(dict(engine._ATTR.findall(found.group(1))))
            text = pattern.sub("", text)
        return text

    def _out(self, text: str) -> str:
        if not self.started:
            text = text.lstrip()
            self.started = bool(text)
        return text

    def feed(self, text: str) -> str:
        out = self._strip(self.pending + text)
        cut = out.rfind("<")
        if cut != -1:
            tail = out[cut:]
            if _opening(tail) and len(tail) < engine._LOOK:
                self.pending = tail
                return self._out(out[:cut])
        self.pending = ""
        return self._out(out)

    def flush(self) -> str:
        # An unclosed marker at the very end is dropped, never spoken.
        out, self.pending = self.pending, ""
        return "" if _named(out) else self._out(out)


@dataclass
class _Draft:
    turn: Turn
    text: str


@dataclass
class RegisterCall:
    """One call's register. See the module docstring for the steps.

    ``decision_model``: any LiveKit ``llm.DecisionModel``. It is asked once per
    caller message, only when the words mark no moment, and a reply waits for it
    at most ``wait`` seconds. ``tone``: read the voice profile that ``hear`` gets.
    """

    rules: Rules
    decision_model: Any = None
    tone: bool = False
    fire_at: float = engine.MOMENT_AT
    wait: float = engine.MOMENT_WAIT
    # True when something else asks ``questions()`` in its own request and hands
    # the scores to ``answer``.
    shared: bool = False
    replies: list[Reply] = field(default_factory=list)
    _reads: OrderedDict[str, asyncio.Task[_Read]] = field(default_factory=OrderedDict)
    _scores: OrderedDict[str, asyncio.Future[dict[str, float]]] = field(
        default_factory=OrderedDict
    )
    _tasks: set[asyncio.Task[None]] = field(default_factory=set)
    _heard: tuple[str, str] | None = None
    _quiet: bool = False
    _attached: bool = False
    _callbacks: dict[str, list[OnMoment]] = field(default_factory=dict)
    # Caller messages in the conversation whose moment has not been told yet.
    _said: OrderedDict[str, None] = field(default_factory=OrderedDict)
    _drafts: list[_Draft] = field(default_factory=list)

    # The rules.

    def on(self) -> dict[str, Moment]:
        """The moments with a rule, built-in ones first, in the engine's order."""
        found = {m.id: m for m in self.rules.moments if m.sounds.strip()}
        first = {k: found[k] for k in engine.MOMENTS if k in found}
        return first | {k: m for k, m in found.items() if k not in first}

    def _describe(self, moment: Moment) -> str:
        if moment.id in engine.MOMENTS:
            return f"the caller {engine._STATE[moment.id]}"
        ask = moment.ask.strip().rstrip(".")
        if ask:
            return ask[:1].lower() + ask[1:]
        return f'the moment "{moment.id}" is here'

    def note(self, moment: str) -> str:
        """The note one reply gets while its moment is on, or ''."""
        found = self.on().get(moment)
        if found is None:
            return ""
        if moment in engine.MOMENTS:
            return engine.moment_note(moment, found.sounds.strip())
        return (
            f"Right now {self._describe(found)}. For this reply, speak this way:"
            f" {found.sounds.strip()}"
        )

    def instructions(self, *, marker: bool = True, order: bool = True) -> str:
        """The rules as a block for the instructions, or '' when none is set.
        ``marker`` False leaves out the topic marker and puts every moment's
        rule in the block, for a model whose reply cannot be cleaned."""
        rules, on = self.rules, self.on()
        parts: list[str] = []
        rule = rules.callers.get(rules.caller, "").strip()
        if rule:
            who = _WHO.get(rules.caller) or f"a {rules.caller.replace('_', ' ')} caller"
            parts.append(f"This caller is {who}. How to speak to them:\n{rule}")
        topics = [t for t in rules.topics if t.sounds.strip()]
        if topics:
            lines = [
                f'- "{t.id}": when the call is about {t.name}'
                + (f" ({t.when.strip()})" if t.when.strip() else "")
                + f". Speak this way: {t.sounds.strip()}"
                for t in topics
            ]
            tail = (
                '\nStart every reply with <register topic="ID"/>, naming the topic'
                ' that fits, or topic="none" when none does. It is removed before'
                " anyone hears or reads the reply."
                if marker
                else ""
            )
            parts.append(
                "How to speak depends on what the caller's last turn is about. The"
                " topics:\n" + "\n".join(lines) + tail
            )
        hard = on.get("hard_news")
        if hard is not None:
            mark = (
                ' Then add moment="hard_news" to the <register .../> marker that'
                " starts the reply."
                if marker
                else ""
            )
            if marker and not topics:
                mark = (
                    ' Then start the reply with <register moment="hard_news"/>. It is'
                    " removed before anyone hears or reads the reply."
                )
            parts.append(
                "When a reply has to say no, a delay or a loss, speak this way:"
                f" {hard.sounds.strip()}{mark}"
            )
        if not marker:
            # No per-reply note reaches such a model: each rule rides here.
            for key, moment in on.items():
                if key not in ("hard_news", "quiet"):
                    parts.append(
                        f"When {self._describe(moment)}, speak this way:"
                        f" {moment.sounds.strip()}"
                    )
        channel = rules.channels.get(rules.channel, "").strip()
        if channel:
            parts.append(
                f"This call comes in by {rules.channel}. How to speak on it:\n{channel}"
            )
        if not parts:
            return ""
        if order:
            parts.append(ORDER)
        return "\n\nHow you speak:\n" + "\n\n".join(parts)

    def delivery(self) -> str:
        """The same rules as delivery notes, for a voice that takes them, or ''."""
        rules = self.rules
        lines: list[str] = []
        rule = rules.callers.get(rules.caller, "").strip()
        if rule:
            lines.append(f"With this caller: {rule}")
        for t in rules.topics:
            if t.sounds.strip():
                lines.append(f"When the reply is about {t.name}: {t.sounds.strip()}")
        for moment in self.on().values():
            lines.append(f"When {self._describe(moment)}: {moment.sounds.strip()}")
        channel = rules.channels.get(rules.channel, "").strip()
        if channel:
            lines.append(f"On {rules.channel}: {channel}")
        if not lines:
            return ""
        return "Deliver each reply in the register it calls for.\n" + "\n".join(lines)

    # Reading moments.

    def _by_words(self, said: str, earlier: list[str]) -> str:
        on = self.on()
        found = engine.read_moment(said, earlier, on.keys())
        if found:
            return found
        text = said.lower()
        for key, moment in on.items():
            for phrase in moment.phrases:
                if phrase.strip() and re.search(
                    rf"\b{re.escape(phrase.strip().lower())}\b", text
                ):
                    return key
        return ""

    def questions(self) -> dict[str, str]:
        """Each moment's yes/no question for a decision model, by id."""
        found: dict[str, str] = {}
        for key, moment in self.on().items():
            question = moment.ask.strip() or engine.MODEL_MOMENTS.get(key, "")
            if question:
                found[f"moment_{key}"] = question
        return found

    def _future(self, message_id: str) -> asyncio.Future[dict[str, float]]:
        found = self._scores.get(message_id)
        if found is None:
            found = asyncio.get_running_loop().create_future()
            self._scores[message_id] = found
            while len(self._scores) > _KEEP:
                self._scores.popitem(last=False)
        return found

    def answer(self, message_id: str, scores: Mapping[str, float]) -> None:
        """A decision model's scores for one caller message; {} when it failed.
        An answer for one message never marks another."""
        found = self._future(message_id)
        if not found.done():
            found.set_result(dict(scores))

    async def _ask(self, message_id: str, said: str, before: str) -> None:
        lines = [f"agent: {before.strip()}"] if before.strip() else []
        lines.append(f"caller: {said.strip()}")
        try:
            response = await self.decision_model.evaluate(
                input="\n".join(lines),
                decisions={
                    key: llm.Probability(question)
                    for key, question in self.questions().items()
                },
            )
        except Exception as error:
            engine.logger.warning("moments could not be read: %s", error)
            self.answer(message_id, {})
            return
        self.answer(
            message_id,
            {key: float(got.value) for key, got in response.results.items()},
        )

    async def _by_model(self, message_id: str, said: str, before: str) -> str:
        asking = self.decision_model is not None or self.shared
        if not asking or not self.questions():
            return ""
        found = self._future(message_id)
        if not self.shared and not found.done():
            task = asyncio.create_task(self._ask(message_id, said, before))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        try:
            scores = await asyncio.wait_for(asyncio.shield(found), self.wait)
        except TimeoutError:
            engine.logger.info("moment read timed out")
            return ""
        best, top = "", self.fire_at
        for key in self.on():
            score = scores.get(f"moment_{key}", 0.0)
            if score >= top:
                best, top = key, score
        return best

    def hear(self, event: Any) -> None:
        """Reads a final transcript's voice profile for the next reply's moment.
        Takes a LiveKit ``stt.SpeechEvent`` or the transcript's metadata."""
        if not self.tone:
            return
        metadata = event
        alternatives = getattr(event, "alternatives", None)
        if alternatives is not None:
            if getattr(event.type, "value", event.type) != "final_transcript":
                return
            metadata = alternatives[0].metadata if alternatives else None
        heard = engine.read_tone(metadata, self.on().keys())
        if heard is not None:
            self._heard = heard

    async def _read(
        self, message_id: str, said: str, earlier: list[str], before: str
    ) -> _Read:
        tone, self._heard = self._heard, None
        moment = self._by_words(said, earlier)
        if moment:
            return _Read(moment, "words")
        moment = await self._by_model(message_id, said, before)
        if moment:
            return _Read(moment, "model")
        if tone is not None:
            return _Read(tone[0], "tone", tone[1])
        return _Read()

    # Acting on a moment.

    def on_moment(self, name: str, callback: OnMoment) -> None:
        """Calls ``callback`` with the ``Turn`` when a caller message shows this
        moment, once per message. Needs ``attach(session)``, so a guess at what the
        caller is still saying never counts. The callback may be async.

        LiveKit runs an ``AgentTask`` only from an agent's ``on_enter``, ``on_exit``
        or a tool, so hand over with ``session.update_agent(...)`` to an agent that
        awaits it in ``on_enter``."""
        if name == "hard_news":
            raise ValueError(
                "hard_news is about the agent's reply, not the caller's message:"
                " read it from replies"
            )
        if name not in self.on():
            raise ValueError(
                f"no rule for the moment {name!r}; this register has"
                f" {', '.join(self.on()) or 'none'}"
            )
        self._callbacks.setdefault(name, []).append(callback)

    def _after_read(self, message_id: str, _: asyncio.Task[_Read]) -> None:
        self._tell(message_id)

    def _tell(self, message_id: str) -> None:
        """Runs the callbacks once the message is both read and in the conversation."""
        reading = self._reads.get(message_id)
        if reading is None or not reading.done() or reading.cancelled():
            return
        if reading.exception() is not None:
            return
        read = reading.result()
        callbacks = self._callbacks.get(read.moment, [])
        if callbacks and not self._attached:
            engine.logger.warning("on_moment needs attach(session) to run")
        if message_id not in self._said:
            return
        del self._said[message_id]
        for callback in callbacks:
            turn = Turn(message_id, read.moment, read.reason, read.tone)
            task = asyncio.create_task(self._call(callback, turn))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _call(self, callback: OnMoment, turn: Turn) -> None:
        try:
            found = callback(turn)
            if inspect.isawaitable(found):
                await found
        except Exception:
            engine.logger.exception("the %s callback failed", turn.moment)

    # A reply.

    def quiet(self) -> str:
        """Instructions for the reply that checks on a caller who has gone quiet:
        pass them to ``session.generate_reply(instructions=...)``. That reply is
        spoken in the quiet moment."""
        self._quiet = True
        found = self.on().get("quiet")
        note = self.note("quiet") if found is not None else ""
        return (note + " Check whether the caller is still there.").strip()

    async def prepare(self, chat_ctx: llm.ChatContext) -> tuple[llm.ChatContext, Turn]:
        """A copy of the conversation with the rules and this reply's note, and
        the turn it answers. The conversation passed in is not changed."""
        ctx = chat_ctx.copy()
        messages = [i for i in ctx.items if isinstance(i, llm.ChatMessage)]
        users = [m for m in messages if m.role == "user"]
        quiet, self._quiet = self._quiet, False
        last = users[-1] if users else None
        turn = Turn(message_id=last.id if last is not None else "")
        if quiet:
            turn.moment, turn.reason = (
                ("quiet", "silence") if "quiet" in self.on() else ("", "")
            )
        elif last is not None:
            reading = self._reads.get(last.id)
            if reading is None:
                said = last.text_content or ""
                earlier = [m.text_content or "" for m in users[:-1]]
                before = next(
                    (
                        m.text_content or ""
                        for m in reversed(messages[: messages.index(last)])
                        if m.role == "assistant"
                    ),
                    "",
                )
                reading = asyncio.ensure_future(
                    self._read(last.id, said, earlier, before)
                )
                self._reads[last.id] = reading
                reading.add_done_callback(partial(self._after_read, last.id))
                while len(self._reads) > _KEEP:
                    self._reads.popitem(last=False)
            read = await asyncio.shield(reading)
            turn.moment, turn.reason, turn.tone = read.moment, read.reason, read.tone
        block = self.instructions()
        if block:
            at = 0
            while at < len(ctx.items) and getattr(ctx.items[at], "role", "") in (
                "system",
                "developer",
            ):
                at += 1
            ctx.items.insert(
                at, llm.ChatMessage(role="system", content=[block.strip()])
            )
        if turn.moment and turn.moment != "quiet":
            ctx.add_message(role="system", content=self.note(turn.moment))
        return ctx, turn

    async def clean(
        self, stream: AsyncIterable[llm.ChatChunk], turn: Turn
    ) -> AsyncIterator[llm.ChatChunk]:
        """The reply without its markers, wherever they fall. A marker's topic is
        kept on the turn, a late one's too. Tool calls and usage pass through."""
        marks = _Marks()
        cleaner = _Cleaner(marks)
        last: llm.ChatChunk | None = None
        spoken: list[str] = []
        async for chunk in stream:
            text = engine._text_of(chunk)
            if text is None:
                yield chunk
                continue
            last = chunk
            kept = cleaner.feed(text)
            if kept:
                spoken.append(kept)
                yield engine._with_text(chunk, kept)
            elif chunk.delta is not None and chunk.delta.tool_calls:
                yield engine._with_text(chunk, "")
        tail = cleaner.flush()
        if tail and last is not None:
            spoken.append(tail)
            yield engine._with_text(last, tail)
        if marks.topic:
            turn.topic = marks.topic
        if marks.hard_news and "hard_news" in self.on() and turn.reason != "silence":
            turn.moment, turn.reason, turn.tone = "hard_news", "marker", ""
        turn.text = "".join(spoken)
        if turn.text.strip():
            self._drafts.append(_Draft(turn, turn.text))
            del self._drafts[:-_KEEP]

    # What the caller heard.

    def heard(self, message: llm.ChatMessage) -> Reply | None:
        """Records the reply behind an assistant message the session added to
        the conversation: the newest draft whose words it is, or starts with
        when the caller cut it short."""
        said = " ".join((message.text_content or "").split())
        if message.role != "assistant" or not said:
            return None
        match = next(
            (
                d
                for d in reversed(self._drafts)
                if " ".join(d.text.split()).startswith(said)
            ),
            None,
        )
        if match is None:
            return None
        self._drafts = [
            d for d in self._drafts if d.turn.message_id != match.turn.message_id
        ]
        turn = match.turn
        reply = Reply(
            caller=self.rules.caller,
            channel=self.rules.channel,
            topic=turn.topic,
            moment=turn.moment,
            reason=turn.reason,
            tone=turn.tone,
            text=said,
            interrupted=bool(message.interrupted),
            message_id=turn.message_id,
        )
        self.replies.append(reply)
        return reply

    def attach(self, session: Any) -> None:
        """Records each reply the caller hears, from the session's
        ``conversation_item_added`` event, into ``replies``, and lets
        ``on_moment`` run."""
        self._attached = True

        def added(event: Any) -> None:
            item = getattr(event, "item", None)
            if not isinstance(item, llm.ChatMessage):
                return
            if item.role == "user":
                self._said[item.id] = None
                while len(self._said) > _KEEP:
                    self._said.popitem(last=False)
                self._tell(item.id)
            else:
                self.heard(item)

        session.on("conversation_item_added", added)
