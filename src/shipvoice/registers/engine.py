"""The registers engine: how an agent speaks to this caller, about this topic, in
this moment. Plain functions over a rules object, read by attribute, so any object
shaped like ``shipvoice.registers.Rules`` works.

The rules are plain sentences: one for a first-time caller, one for a regular, one
for each topic and one for each moment. ``words`` turns them into a block for the
agent's instructions, and ``sound`` into delivery notes for a voice that takes them.

With topics, the agent starts each reply with a marker naming the topic it chose,
such as ``<register topic="claims"/>``. ``strip_marker`` takes it out of the reply
before the voice or the transcript see it, and hands it to a callback.

Moments are read from the caller's own words with no model call: ``read_moment``
matches English phrases, and a question or complaint said again. The phrases are
English only. Hard news is the one the agent knows first, so the model marks it in
the same marker. Gone quiet is noticed by whatever checks the caller's silence.

Tone is how the caller sounds. A speech-to-text that reports it puts a voice
profile in the transcript's metadata: emotion and vocal style labels, each with a
confidence. ``read_tone`` takes the top label of each, at or above the floor, and
names the moment it marks. The words come first: the tone only marks a moment the
words did not, and never clears one.

An optional decision model (a LiveKit ``llm.DecisionModel``) reads Upset, Confused,
In a hurry and Wants a person too, because the phrase rules miss many of them.
``MomentReader`` asks it once per caller turn, one probability per moment switched
on. Like tone, it only marks a moment the words did not. The reply waits for it at
most ``MOMENT_WAIT``, then goes on with the words alone.

The thresholds here (``TONE_FLOOR``, ``MOMENT_AT``, ``MOMENT_WAIT``) are starting
values, not tuned on real calls.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import (
    AsyncIterable,
    AsyncIterator,
    Callable,
    Collection,
    Mapping,
)
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("shipvoice.registers")

TAG = "<register"
_MARKER = re.compile(r"<register\b([^>]*)/?>")
_ATTR = re.compile(r'(\w+)="([^"]*)"')
# A reply that has not opened a marker by this many characters has none.
_LOOK = 160


# The moments, and how each reads in a note to the model.
MOMENTS = ("upset", "confused", "hurry", "quiet", "hard_news", "wants_person")
_STATE = {
    "upset": "is upset",
    "confused": "is confused",
    "hurry": "is in a hurry",
    "quiet": "has gone quiet",
    "hard_news": "is about to hear hard news",
    "wants_person": "wants a person",
}
# What a caller says in each moment, read in this order. English only.
_SAID = (
    (
        "wants_person",
        r"\b(real|actual|live) (person|human)\b|\bhuman\b|\b(a|your|the) (manager|"
        r"supervisor|representative)\b|\b(speak|talk) (to|with) (someone|"
        r"somebody|a person|an? agent)\b|\bcall me back\b|\bcallback\b|\boperator\b",
    ),
    (
        "upset",
        r"\b(ridiculous|unacceptable|frustrat\w*|furious|angry|annoyed|upset|"
        r"terrible|awful|disgusted|fed up|sick of|waste of (my )?time|"
        r"(second|third|fourth) time)\b",
    ),
    (
        "confused",
        r"\bwhat do you mean\b|\b(i )?(don'?t|do not) (understand|get it|follow)\b|"
        r"\bi'?m (confused|lost)\b|\b(say|repeat) that again\b|\bcome again\b|"
        r"\bpardon\b|^\s*(sorry|what)\s*\?",
    ),
    (
        "hurry",
        r"\b(in a (hurry|rush)|short on time|no time|quick(ly)?|make it fast|"
        r"running late|i'?m busy|hurry)\b",
    ),
)
_WORD = re.compile(r"[a-z0-9']+")

# The tone of voice that marks each moment. Labels the voice
# profile reports that are not here mark nothing.
TONE_MOMENT = {
    "angry": "upset",
    "disgusted": "upset",
    "sad": "upset",
    "fearful": "upset",
    "shouting": "upset",
    "crying": "upset",
    "mumbling": "confused",
    "whispering": "quiet",
}
# A label below this confidence is not trusted.
TONE_FLOOR = 0.6
_TONE_KINDS = ("emotion", "vocal_style", "vocalStyle")


# What the decision model is asked for each moment it reads. Gone quiet and hard
# news are read otherwise.
MODEL_MOMENTS = {
    "upset": "In their last turn the caller is upset: angry, annoyed or frustrated.",
    "confused": "In their last turn the caller is confused or did not understand.",
    "hurry": "In their last turn the caller is in a hurry or short on time.",
    "wants_person": "In their last turn the caller asks to speak with a person.",
}
# A moment the model scores at or above this marks the reply. A starting value,
# not tuned on real calls.
MOMENT_AT = 0.65
# How long a reply waits for the model's read, in seconds.
MOMENT_WAIT = 0.2
# Reads kept for turns not yet replied to.
_KEEP = 16


def moment_id(key: str) -> str:
    """A moment's question id in a decision request."""
    return f"moment_{key}"


class MomentReader:
    """Reads one call's moments with a decision model: any LiveKit
    ``llm.DecisionModel``, or an object with the same ``evaluate``."""

    def __init__(
        self,
        deciding: Any,
        on: Collection[str],
        *,
        fire_at: float = MOMENT_AT,
        wait: float = MOMENT_WAIT,
    ) -> None:
        self._deciding = deciding
        self.on = tuple(key for key in MODEL_MOMENTS if key in on)
        self._fire_at = fire_at
        self._wait = wait
        self._reads: dict[str, asyncio.Future[str]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        # True when something else asks these questions in its own request and
        # hands the scores to 'answer'.
        self.shared = False

    def questions(self) -> dict[str, str]:
        """Each moment's question, by id."""
        return {moment_id(key): MODEL_MOMENTS[key] for key in self.on}

    def _read(self, said: str) -> asyncio.Future[str]:
        said = said.strip()
        found = self._reads.get(said)
        if found is None:
            found = asyncio.get_running_loop().create_future()
            self._reads[said] = found
            while len(self._reads) > _KEEP:
                self._reads.pop(next(iter(self._reads)))
        return found

    def answer(self, said: str, scores: Mapping[str, float]) -> None:
        """The model's scores for one caller turn; {} when it failed."""
        best, top = "", self._fire_at
        for key in self.on:
            score = scores.get(moment_id(key), 0.0)
            if score >= top:
                best, top = key, score
        found = self._read(said)
        if not found.done():
            found.set_result(best)

    def start(self, said: str, before: str = "") -> None:
        """Ask about one caller turn, unless it is asked already."""
        if self.shared or not self.on or said.strip() in self._reads:
            return
        self._read(said)
        task = asyncio.create_task(self._ask(said, before))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _ask(self, said: str, before: str) -> None:
        from livekit.agents import llm

        lines = [f"agent: {before.strip()}"] if before.strip() else []
        lines.append(f"caller: {said.strip()}")
        try:
            response = await self._deciding.evaluate(
                input="\n".join(lines),
                decisions={
                    key: llm.Probability(question)
                    for key, question in self.questions().items()
                },
            )
        except Exception as error:
            logger.warning("moments could not be read: %s", error)
            self.answer(said, {})
            return
        self.answer(
            said, {key: float(got.value) for key, got in response.results.items()}
        )

    async def read(self, said: str, before: str = "") -> str:
        """The moment the model marks on this turn, or '' when it marks none
        or has not answered within the wait."""
        if not self.on:
            return ""
        self.start(said, before)
        found = self._read(said)
        try:
            return await asyncio.wait_for(asyncio.shield(found), self._wait)
        except TimeoutError:
            logger.info("moment read timed out")
            return ""
        finally:
            self._reads.pop(said.strip(), None)


@dataclass
class Notes:
    """One call's register, shared by every agent of the call: who the caller
    is, each reply's register so far, and the moment the next reply is in."""

    caller: str
    turns: list[dict[str, str]] = field(default_factory=list)
    moment: str = ""
    said: list[str] = field(default_factory=list)
    read: set[str] = field(default_factory=set)
    # The newest tone heard, as (moment, label), until a reply reads it; and
    # what marked the next reply's moment besides the words ("model" or a label).
    tone: tuple[str, str] | None = None
    heard: str = ""


def caller_kind(returning: bool) -> str:
    return "returning" if returning else "first_time"


def moments_on(register: Any) -> dict[str, str]:
    """The moments switched on, each with how to speak in it."""
    if register is None:
        return {}
    found: dict[str, str] = {}
    for key in MOMENTS:
        moment = getattr(register.moments, key)
        if moment.on and moment.sounds.strip():
            found[key] = moment.sounds.strip()
    return found


def _again(said: str, earlier: list[str]) -> bool:
    words = set(_WORD.findall(said.lower()))
    if len(words) < 4:
        return False
    for before in earlier:
        seen = set(_WORD.findall(before.lower()))
        if seen and len(words & seen) / len(words | seen) >= 0.6:
            return True
    return False


def read_moment(said: str, earlier: list[str], on: Collection[str]) -> str:
    """The moment the caller's words show, among those switched on, or ''."""
    text = said.strip().lower()
    if not text:
        return ""
    for key, pattern in _SAID:
        if key in on and re.search(pattern, text):
            return key
    if _again(text, earlier):
        key = "confused" if text.rstrip().endswith("?") else "upset"
        if key in on:
            return key
    return ""


def _top(entries: Any) -> tuple[str, float]:
    """The most confident label of one category, as (label, confidence)."""
    best = ("", 0.0)
    if not isinstance(entries, list):
        return best
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        label = entry.get("label", entry.get("value"))
        try:
            confidence = float(entry.get("confidence", 0.0))
        except (TypeError, ValueError):
            continue
        if isinstance(label, str) and confidence > best[1]:
            best = (label.strip().lower(), confidence)
    return best


def read_tone(
    metadata: Any, on: Collection[str], floor: float = TONE_FLOOR
) -> tuple[str, str] | None:
    """The moment a transcript's voice profile marks, among those switched
    on, as (moment, label); None when it marks none."""
    if not isinstance(metadata, dict):
        return None
    profile = metadata.get("voice_profile", metadata.get("voiceProfile", metadata))
    if not isinstance(profile, dict):
        return None
    heard: tuple[str, str, float] | None = None
    for kind in _TONE_KINDS:
        label, confidence = _top(profile.get(kind))
        moment = TONE_MOMENT.get(label, "")
        best = heard is None or confidence > heard[2]
        if moment in on and confidence >= floor and best:
            heard = (moment, label, confidence)
    return (heard[0], heard[1]) if heard else None


def moment_note(moment: str, sounds: str) -> str:
    """The note one reply gets while its moment is on."""
    return (
        f"Right now the caller {_STATE[moment]}. For this reply, speak this"
        f" way: {sounds}"
    )


def words(register: Any, *, returning: bool, marker: bool = True) -> str:
    """The register block for the instructions, or '' when none is set.
    'marker' False leaves out the marker, for a realtime model, which speaks
    without a reply that can be filtered: it gets the words, but no per-reply
    moments."""
    if register is None:
        return ""
    parts: list[str] = []
    rule = (
        register.caller.returning if returning else register.caller.first_time
    ).strip()
    if rule:
        who = (
            "a regular, who has been in touch before"
            if returning
            else "a first-time caller"
        )
        parts.append(f"This caller is {who}. How to speak to them:\n{rule}")
    topics = [t for t in register.topics if t.sounds.strip()]
    if topics:
        lines = [
            f'- "{t.id}": when the call is about {t.name}'
            + (f" ({t.when.strip()})" if t.when.strip() else "")
            + f". Speak this way: {t.sounds.strip()}"
            for t in topics
        ]
        rule = (
            '\nStart every reply with <register topic="ID"/>, naming the topic'
            ' that fits, or topic="none" when none does. It is removed before'
            " anyone hears or reads the reply."
            if marker
            else ""
        )
        parts.append(
            "How to speak depends on what the caller's last turn is about. The"
            " topics:\n" + "\n".join(lines) + rule
        )
    hard = moments_on(register).get("hard_news")
    if hard:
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
            f" {hard}{mark}"
        )
    for key, sounds in moments_on(register).items():
        if key not in ("hard_news", "quiet") and not marker:
            # A realtime model gets no per-reply note: the rule rides here.
            parts.append(f"When the caller {_STATE[key]}, speak this way: {sounds}")
    if not parts:
        return ""
    return "\n\nHow you speak:\n" + "\n\n".join(parts)


def sound(register: Any, *, returning: bool) -> str:
    """The same rules as delivery notes, for a voice that takes them, or ''."""
    if register is None:
        return ""
    lines: list[str] = []
    rule = (
        register.caller.returning if returning else register.caller.first_time
    ).strip()
    if rule:
        lines.append(f"With this caller: {rule}")
    for t in register.topics:
        if t.sounds.strip():
            lines.append(f"When the reply is about {t.name}: {t.sounds.strip()}")
    for key, sounds in moments_on(register).items():
        lines.append(f"When the caller {_STATE[key]}: {sounds}")
    if not lines:
        return ""
    return "Deliver each reply in the register it calls for.\n" + "\n".join(lines)


def read_marker(text: str) -> dict[str, str]:
    """The attributes of a marker, such as {'topic': 'claims'}."""
    found = _MARKER.search(text)
    if found is None:
        return {}
    return dict(_ATTR.findall(found.group(1)))


def _text_of(chunk: Any) -> str | None:
    if isinstance(chunk, str):
        return chunk
    delta = getattr(chunk, "delta", None)
    content = getattr(delta, "content", None) if delta is not None else None
    return content if isinstance(content, str) and content else None


def _with_text(chunk: Any, text: str) -> Any:
    if isinstance(chunk, str):
        return text
    delta = chunk.delta
    return chunk.model_copy(
        update={"delta": delta.model_copy(update={"content": text})}
    )


class _Scrub:
    """Takes out any marker the head check missed: one after other words or
    another tag, or a second one. A possible marker split across chunks is
    held until it can be told apart."""

    def __init__(self) -> None:
        self.pending = ""

    def feed(self, text: str) -> str:
        out = _MARKER.sub("", self.pending + text)
        cut = out.rfind("<")
        if cut != -1:
            tail = out[cut:]
            partial = TAG.startswith(tail) or (tail.startswith(TAG) and ">" not in tail)
            if partial and len(tail) < _LOOK:
                self.pending = tail
                return out[:cut]
        self.pending = ""
        return out

    def flush(self) -> str:
        # An unclosed marker at the very end is dropped, never spoken.
        out, self.pending = self.pending, ""
        return "" if out.startswith(TAG) else out


async def strip_marker(
    stream: AsyncIterable[Any], on_marker: Callable[[dict[str, str]], None]
) -> AsyncIterator[Any]:
    """The reply without its register marker. 'on_marker' gets the leading
    marker's attributes, or {} when a reply with words carried none. A marker
    anywhere else is taken out too, so the caller never hears one. A reply
    that only calls a tool passes through untouched and is not counted."""
    held: list[Any] = []
    seen = ""
    decided = False
    scrub = _Scrub()
    last: Any = None

    def clean(chunk: Any, text: str | None = None) -> Any:
        """The chunk with its text scrubbed, or None when nothing is left."""
        nonlocal last
        words = _text_of(chunk) if text is None else text
        if words is None:
            return chunk
        last = chunk
        kept = scrub.feed(words)
        if kept:
            return _with_text(chunk, kept)
        delta = getattr(chunk, "delta", None)
        if delta is not None and getattr(delta, "tool_calls", None):
            return _with_text(chunk, "")
        return None

    async for chunk in stream:
        if decided:
            out = clean(chunk)
            if out is not None:
                yield out
            continue
        text = _text_of(chunk)
        held.append(chunk)
        if text is None:
            continue
        seen += text
        start = seen.lstrip()
        if not start or (TAG.startswith(start) and start != TAG):
            continue
        if start.startswith(TAG) and ">" not in start and len(start) < _LOOK:
            continue
        decided = True
        if start.startswith(TAG) and ">" in start:
            end = start.index(">") + 1
            on_marker(read_marker(start[:end]))
            for kept in held[:-1]:
                if _text_of(kept) is None:
                    yield kept
            rest = start[end:].lstrip()
            if rest:
                out = clean(chunk, rest)
                if out is not None:
                    yield out
            continue
        on_marker({})
        for kept in held:
            out = clean(kept)
            if out is not None:
                yield out
    if decided:
        tail = scrub.flush()
        if tail and last is not None:
            yield _with_text(last, tail)
        return
    start = seen.lstrip()
    marked = start.startswith(TAG)
    if start:
        on_marker(read_marker(start) if marked else {})
    for kept in held:
        if not marked or _text_of(kept) is None:
            yield kept
