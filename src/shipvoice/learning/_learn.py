"""learn(): one model call reads a finished call and finds what a teammate taught."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from livekit.agents import llm as lk

from shipvoice.redact import Turn

Status = Literal["open", "approved", "rejected"]
Reason = Literal["known", "one_time", "out_of_scope", "no_quote"]

#: At most this many earlier suggestions go to the model, newest first, so the
#: prompt stays small however many there are.
PAST_LIMIT = 50

_REASONS = {"known", "one_time", "out_of_scope"}
_EDGE = set("$€£%+-")
_MASK = re.compile(r"\[[A-Z][A-Z_ ]*\]|<redaction\b")


@dataclass(frozen=True)
class Quote:
    """A teammate's words, exactly as they were said, and the call they came from."""

    text: str
    call: str = ""


@dataclass(frozen=True)
class Suggestion:
    """A question callers ask and the answer a teammate gave, for a person to approve.

    ``needs_person`` is true when the answer holds a mask such as [ADDRESS]:
    a person fills it in, the model never guesses it.
    """

    question: str
    answer: str
    quotes: tuple[Quote, ...] = ()
    id: str = ""
    status: Status = "open"
    needs_person: bool = False


@dataclass(frozen=True)
class LeftOut:
    """A question that was answered but is not worth learning, and why:
    the agent already ``known`` it, it was a ``one_time`` favour, it is
    ``out_of_scope``, or the teammate's words could not be found (``no_quote``)."""

    question: str
    reason: Reason


@dataclass(frozen=True)
class Learned:
    """What one call taught: new suggestions, earlier ones heard again (with the
    new quote added), and what was left out."""

    new: list[Suggestion] = field(default_factory=list)
    repeats: list[Suggestion] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)


PROMPT = """\
You read one finished phone call between a caller, an AI agent and a teammate \
who joined to help. Find each question the caller asked that the agent could not \
answer and a teammate answered.

For each one give:
- question: the question in general words, with no names or details of this caller
- answer: the answer the agent should give next time
- quote: the teammate's words that give the answer, copied exactly from one teammate line
- same_as: the id of an earlier suggestion that asks the same thing, or null

Leave a question out, with a reason, when:
- known: the agent's instructions already answer it
- one_time: the answer only fits this caller, such as a favour, an exception or their own booking
- out_of_scope: it is outside the scope

Never guess a fact the teammate did not say. Keep masks such as [ADDRESS] as they are.
Reply with JSON only:
{"found": [{"question": "", "answer": "", "quote": "", "same_as": null}],
 "left_out": [{"question": "", "reason": ""}]}"""


def _tokens(text: str) -> list[tuple[str, int, int]]:
    return [
        (m.group().casefold(), m.start(), m.end()) for m in re.finditer(r"\w+", text)
    ]


def _runs(turns: Sequence[Turn]) -> list[str]:
    """Each run of teammate turns with no caller or agent turn between them,
    joined with a space: speech-to-text often ends a turn at every sentence."""
    runs: list[str] = []
    joined: list[str] = []
    for t in turns:
        if t.speaker == "teammate":
            joined.append(t.text.strip())
        elif joined:
            runs.append(" ".join(joined))
            joined = []
    if joined:
        runs.append(" ".join(joined))
    return runs


def quoted(quote: str, turns: Sequence[Turn]) -> str | None:
    """The teammate's own words that the quote matches, cut from what they said
    exactly as it was transcribed, or None if no teammate said them. A quote can
    run over several teammate turns in a row, never over a caller or agent turn.
    Case and punctuation are ignored when matching, since speech-to-text varies
    on both, and kept in what is returned."""
    want = [w for w, _, _ in _tokens(quote)]
    if not want:
        return None
    n = len(want)
    for text in _runs(turns):
        got = _tokens(text)
        for i in range(len(got) - n + 1):
            if [w for w, _, _ in got[i : i + n]] == want:
                start, end = got[i][1], got[i + n - 1][2]
                # Keep a symbol that belongs to the first or last word: $15, 5%.
                while start > 0 and text[start - 1] in _EDGE:
                    start -= 1
                while end < len(text) and text[end] in _EDGE:
                    end += 1
                return text[start:end]
    return None


def _payload(
    turns: Sequence[Turn], known: str, scope: str, past: Sequence[Suggestion]
) -> str:
    earlier = "\n".join(f"[{s.id}] {s.question}" for s in past if s.id) or "(none)"
    call = "\n".join(f"{t.speaker}: {t.text}" for t in turns)
    return (
        f"Agent instructions:\n<known>\n{known or '(none)'}\n</known>\n\n"
        f"Scope: {scope or 'anything the agent should know to answer callers'}\n\n"
        f"Earlier suggestions:\n{earlier}\n\n"
        f"Call:\n{call}"
    )


def _parse(text: str) -> dict[str, Any]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("the model did not reply with JSON")
    found = json.loads(text[start : end + 1])
    if not isinstance(found, dict):
        raise ValueError("the model did not reply with a JSON object")
    return found


async def _ask(model: lk.LLM[Any], payload: str) -> str:
    chat = lk.ChatContext()
    chat.add_message(role="system", content=PROMPT)
    chat.add_message(role="user", content=payload)
    parts: list[str] = []
    async with model.chat(chat_ctx=chat) as stream:
        async for chunk in stream:
            if chunk.delta and chunk.delta.content:
                parts.append(chunk.delta.content)
    return "".join(parts)


async def learn(
    turns: Sequence[Turn],
    *,
    llm: lk.LLM[Any],
    known: str = "",
    scope: str = "",
    past: Sequence[Suggestion] = (),
    call: str = "",
) -> Learned:
    """Find what teammates taught in one call.

    turns are the call's turns in order, with speakers "caller", "agent" and
    "teammate". past are earlier suggestions (the newest ``PAST_LIMIT`` are
    used), so a question heard again comes back in ``repeats``. A call with no
    teammate turns costs nothing: no model call is made. Every quote is checked
    word for word against the teammate's turns before it is returned.
    """
    if not any(t.speaker == "teammate" and t.text.strip() for t in turns):
        return Learned()
    past = list(past)[:PAST_LIMIT]
    by_id = {s.id: s for s in past if s.id}
    reply = _parse(await _ask(llm, _payload(turns, known, scope, past)))

    learned = Learned()
    for item in reply.get("left_out") or []:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        reason = str(item.get("reason") or "")
        if question and reason in _REASONS:
            learned.left_out.append(LeftOut(question, reason))  # type: ignore[arg-type]

    for item in reply.get("found") or []:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        answer = str(item.get("answer") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if not question or not answer:
            continue
        words = quoted(quote, turns)
        if words is None:
            learned.left_out.append(LeftOut(question, "no_quote"))
            continue
        heard = Quote(words, call)
        same = str(item.get("same_as") or "").strip().strip("[]").strip()
        earlier = by_id.get(same)
        if earlier is not None:
            learned.repeats.append(replace(earlier, quotes=(*earlier.quotes, heard)))
        else:
            learned.new.append(
                Suggestion(
                    question,
                    answer,
                    (heard,),
                    needs_person=bool(_MASK.search(answer)),
                )
            )
    return learned
