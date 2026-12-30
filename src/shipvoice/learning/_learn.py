"""learn(): one model call reads a finished call and finds what the agent could not answer."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from livekit.agents import llm as lk

from shipvoice.redact import Turn

Status = Literal["unanswered", "open", "approved", "rejected"]
Reason = Literal["known", "one_time", "out_of_scope", "no_quote"]

#: At most this many earlier suggestions go to the model, newest first, so the
#: prompt stays small however many there are.
PAST_LIMIT = 50

_EDGE = set("$€£%+-")
_MASK = re.compile(r"\[[A-Z][A-Z_ ]*\]|<redaction\b")


@dataclass(frozen=True)
class Quote:
    """Words exactly as they were said, the call they came from, and who said
    them: a "teammate" who answered, or a "caller" whose question nobody did."""

    text: str
    call: str = ""
    speaker: str = "teammate"


@dataclass(frozen=True)
class Suggestion:
    """A question callers ask and the answer to it, for a person to approve.

    ``unanswered`` means nobody answered it yet, so ``answer`` is empty.
    ``open`` means a teammate did, and a person has not looked at it yet.
    """

    question: str
    answer: str
    quotes: tuple[Quote, ...] = ()
    id: str = ""
    status: Status = "open"

    @property
    def needs_person(self) -> bool:
        """The answer is missing, or holds a mask such as [ADDRESS]: a person
        fills it in, the model never guesses it."""
        return not self.answer.strip() or bool(_MASK.search(self.answer))


@dataclass(frozen=True)
class LeftOut:
    """A question that is not worth learning, and why:
    the agent already ``known`` it, it was a ``one_time`` favour, it is
    ``out_of_scope``, or the words it rests on were never said (``no_quote``)."""

    question: str
    reason: Reason


@dataclass(frozen=True)
class Learned:
    """What one call taught: new suggestions, earlier ones heard again (with the
    new quote added, and the answer if a teammate has now given one), and what
    was left out."""

    new: list[Suggestion] = field(default_factory=list)
    repeats: list[Suggestion] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)


PROMPT = """\
You read one finished phone call between a caller and a business's AI agent. A teammate \
from the business may have joined to help. List every question or request the caller \
made, one entry each, and fill in every field:

- quote: the caller's words that ask it, copied exactly from the caller's lines
- question: the same question in general words, with no names or details of this caller
- same_as: the id of the earlier question that asks the same thing, or null
- answered_by: "teammate" if a teammate gave the answer. "agent" if the agent gave the \
answer or carried out the request. "nobody" if they did not know, could not say, or \
said someone would get back to the caller.
- answer_quote: the teammate's words that give the answer, copied exactly from the \
teammate's lines, or ""
- in_scope: false if it has nothing to do with this business, or is outside the scope
- in_instructions: true only if the agent instructions themselves state the answer. \
Earlier questions are not answers.
- answer_is_for: "this caller" if the answer needs their own file, order, bill, visit, \
booking or results, or if the teammate made a favour or an exception for them. \
"every caller" if the business would tell any caller the same thing, even when it was \
said to this one.
- answer: if a teammate answered, the answer the agent should give next time, or ""

Never guess a fact nobody said. Keep masks such as [ADDRESS] as they are.
Reply with JSON only:
{"questions": [{"quote": "", "question": "", "same_as": null, "answered_by": "", \
"answer_quote": "", "in_scope": true, "in_instructions": false, "answer_is_for": "", \
"answer": ""}]}"""


def _tokens(text: str) -> list[tuple[str, int, int]]:
    return [
        (m.group().casefold(), m.start(), m.end()) for m in re.finditer(r"\w+", text)
    ]


def _runs(turns: Sequence[Turn], speaker: str) -> list[str]:
    """Each run of one speaker's turns with nobody else's between them, joined
    with a space: speech-to-text often ends a turn at every sentence."""
    runs: list[str] = []
    joined: list[str] = []
    for t in turns:
        if t.speaker == speaker:
            joined.append(t.text.strip())
        elif joined:
            runs.append(" ".join(joined))
            joined = []
    if joined:
        runs.append(" ".join(joined))
    return runs


def quoted(quote: str, turns: Sequence[Turn], speaker: str = "teammate") -> str | None:
    """The speaker's own words that the quote matches, cut from what they said
    exactly as it was transcribed, or None if they never said them. A quote can
    run over several of their turns in a row, never over somebody else's.
    Case and punctuation are ignored when matching, since speech-to-text varies
    on both, and kept in what is returned."""
    want = [w for w, _, _ in _tokens(quote)]
    if not want:
        return None
    n = len(want)
    for text in _runs(turns, speaker):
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
        f"Scope: {scope or 'this business and what it offers'}\n\n"
        f"Earlier questions, for same_as only:\n{earlier}\n\n"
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
    """Find what one call can teach the agent.

    turns are the call's turns in order, with speakers "caller", "agent" and
    "teammate". past are earlier suggestions (the newest ``PAST_LIMIT`` are
    used), so a question heard again comes back in ``repeats``. A call in which
    the caller and the agent did not both speak, and no teammate did, costs
    nothing: no model call is made. Every quote is checked word for word against
    what its speaker said before it is returned.
    """
    spoke = {t.speaker for t in turns if t.text.strip()}
    if "teammate" not in spoke and not {"caller", "agent"} <= spoke:
        return Learned()
    past = list(past)[:PAST_LIMIT]
    by_id = {s.id: s for s in past if s.id}
    by_question = {s.question.casefold(): s for s in past if s.id}
    reply = _parse(await _ask(llm, _payload(turns, known, scope, past)))

    learned = Learned()
    kept: set[str] = set()  # the same question twice in one reply is one question

    def said(item: dict[str, Any], key: str) -> str:
        return str(item.get(key) or "").strip()

    def keep(item: dict[str, Any], question: str, answer: str) -> None:
        speaker, key = ("teammate", "answer_quote") if answer else ("caller", "quote")
        words = quoted(said(item, key), turns, speaker)
        if words is None:
            learned.left_out.append(LeftOut(question, "no_quote"))
            return
        heard = Quote(words, call, speaker)
        same = said(item, "same_as").strip("[]").strip()
        earlier = by_id.get(same) or by_question.get(question.casefold())
        one = earlier.id if earlier else question.casefold()
        if one in kept:
            return
        kept.add(one)
        if earlier is None:
            learned.new.append(
                Suggestion(
                    question,
                    answer,
                    (heard,),
                    status="open" if answer else "unanswered",
                )
            )
            return
        if answer and earlier.status == "unanswered":
            earlier = replace(earlier, answer=answer, status="open")
        learned.repeats.append(replace(earlier, quotes=(*earlier.quotes, heard)))

    rows = reply.get("questions")
    asked = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    # Answered ones first, so a question asked twice is kept with its answer.
    asked.sort(key=lambda r: said(r, "answered_by") != "teammate")
    for item in asked:
        question, by = said(item, "question"), said(item, "answered_by")
        if not question or by not in ("teammate", "nobody"):
            continue
        # The model states facts about each question. What to keep is decided here.
        reason: Reason | None = None
        if item.get("in_scope") is False:
            reason = "out_of_scope"
        elif said(item, "answer_is_for") == "this caller":
            reason = "one_time"
        elif item.get("in_instructions") is True:
            reason = "known"
        if reason:
            learned.left_out.append(LeftOut(question, reason))
            continue
        keep(item, question, said(item, "answer") if by == "teammate" else "")
    return learned
