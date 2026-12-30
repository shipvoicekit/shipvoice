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
Reason = Literal["answered", "known", "one_time", "out_of_scope", "no_quote"]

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
    #: A different answer a teammate gave after ``answer`` was approved. The
    #: agent keeps ``answer`` until a person decides.
    newer: str = ""

    @property
    def waits(self) -> bool:
        """A person has something to decide: it was never approved or rejected,
        or a teammate has since given another answer."""
        return self.status in ("open", "unanswered") or bool(self.newer)

    @property
    def needs_person(self) -> bool:
        """The answer is missing, or holds a mask such as [ADDRESS]: a person
        fills it in, the model never guesses it."""
        return not self.answer.strip() or bool(_MASK.search(self.answer))


@dataclass(frozen=True)
class LeftOut:
    """A question that is not worth learning, and why:
    the agent ``answered`` it, its instructions say it (``known``), the answer
    only fits this caller (``one_time``), it is ``out_of_scope``, or the words it rests on were never said (``no_quote``)."""

    question: str
    reason: Reason


@dataclass(frozen=True)
class Learned:
    """What one call taught: new suggestions, earlier ones heard again (with the
    new quote added, the answer if a teammate has now given one, and ``newer``
    if they now answer an approved one differently), and what was left out."""

    new: list[Suggestion] = field(default_factory=list)
    repeats: list[Suggestion] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)


PROMPT = """\
You read one finished phone call between a caller and a business's AI agent. A teammate \
from the business may have joined to help. List every question or request the caller \
made. One question said over several lines is one entry. Fill in every field:

- quote: the caller's words that ask it, copied exactly from the caller's lines
- question: the same question in general words, with no names or details of this caller
- same_as: the id of the earlier question that asks the same thing, or null
- answered: did the caller get what they asked for on this call? true if they were told \
the answer, or the request was done. false if all they heard is that someone is not \
sure, has no information, can't say, or will ask or call back. A reply is not an answer.
- answer_quote: the words that gave the answer, copied exactly from one speaker, or ""
- answer: the answer the agent should give the next caller who asks, or ""
- in_scope: false only if it has nothing to do with this business, or is outside the \
scope. Whether the business offers something is always about the business.
- in_instructions: true only if the agent instructions themselves state the answer. \
Earlier questions are not answers.
- private: true only if somebody would have to look up this one caller's own case, \
such as their file, order, bill, booking, visit, results or property. false if it asks \
what the business offers, allows, charges or does, even when the caller says "I" or "my".
- exception: true only if the answer was a favour or an exception for this caller, and \
the next caller would not get it. A rule told to one caller is not an exception.

Never guess a fact nobody said. Keep masks such as [ADDRESS] as they are.
Reply with JSON only:
{"questions": [{"quote": "", "question": "", "same_as": null, "answered": false, \
"answer_quote": "", "answer": "", "in_scope": true, "in_instructions": false, \
"private": false, "exception": false}]}"""


CHANGED = """\
A business approved the answer its AI agent gives to a question. On this later call a \
teammate from the business answered that question again. Compare the two answers and \
fill in every field:

- teammate_answer: what the teammate says the answer is now, in one short sentence for \
the next caller, only from the teammate's own words. Never copy the approved answer.
- only_this_caller: true if the teammate makes a favour or an exception for this one \
caller, such as "just this once", "today" or "for you", or speaks of this caller's own \
case. The next caller would not get it.
- different: go through the approved answer part by part: price, number of days or \
hours, time, place, age, rule. true if the teammate gives another one for any part, or \
says a part has stopped, closed or moved, even when the rest still holds. They need not \
say that it changed. false if they agree, use other words, leave something out, or add \
a detail that goes against nothing.

A mask such as [ADDRESS] hides words the teammate did say. Never count the mask itself \
as another place or number, but do judge the words around it.
Reply with JSON only:
{"teammate_answer": "", "only_this_caller": false, "different": false}"""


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


async def _ask(model: lk.LLM[Any], payload: str, prompt: str = PROMPT) -> str:
    chat = lk.ChatContext()
    chat.add_message(role="system", content=prompt)
    chat.add_message(role="user", content=payload)
    parts: list[str] = []
    async with model.chat(chat_ctx=chat) as stream:
        async for chunk in stream:
            if chunk.delta and chunk.delta.content:
                parts.append(chunk.delta.content)
    return "".join(parts)


async def _newer(
    model: lk.LLM[Any], kept: Suggestion, words: str, turns: Sequence[Turn]
) -> str:
    """The teammate's answer when it goes against the approved one, or "". One
    small model call, only when a teammate answered an approved question. The
    first call can't tell: it reads the approved answer as part of the agent's
    instructions, and often repeats it."""
    call = "\n".join(f"{t.speaker}: {t.text}" for t in turns)
    payload = (
        f"Question: {kept.question}\n"
        f"Approved answer: {kept.answer}\n"
        f"The teammate's words that answer it: {words}\n\n"
        f"Call:\n{call}"
    )
    try:
        found = _parse(await _ask(model, payload, CHANGED))
    except Exception:  # not readable, or the model is down: let a person look
        return words
    if str(found.get("different")).casefold() == "false":
        return ""
    if str(found.get("only_this_caller")).casefold() == "true":
        return ""
    answer = str(found.get("teammate_answer") or "").strip()
    same = [w for w, _, _ in _tokens(answer)] == [w for w, _, _ in _tokens(kept.answer)]
    return words if same or not answer else answer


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
    nothing: no model call is made. When a teammate answers a question that is
    already approved, a second, small call checks if the answer changed. Every
    quote is checked word for word against what its speaker said before it is
    returned.
    """
    spoke = {t.speaker for t in turns if t.text.strip()}
    if "teammate" not in spoke and not {"caller", "agent"} <= spoke:
        return Learned()
    past = list(past)[:PAST_LIMIT]
    by_id = {s.id: s for s in past if s.id}
    by_question = {s.question.casefold(): s for s in past if s.id}
    payload = _payload(turns, known, scope, past)
    try:
        reply = _parse(await _ask(llm, payload))
    except ValueError:  # now and then a model writes broken JSON: ask once more
        reply = _parse(await _ask(llm, payload))

    learned = Learned()
    kept: set[str] = set()  # the same question twice in one reply is one question

    def said(item: dict[str, Any], key: str) -> str:
        return str(item.get(key) or "").strip()

    def before(item: dict[str, Any], question: str) -> Suggestion | None:
        same = said(item, "same_as").strip("[]").strip()
        return by_id.get(same) or by_question.get(question.casefold())

    def keep(item: dict[str, Any], question: str, answer: str, newer: str = "") -> None:
        speaker, key = ("teammate", "answer_quote") if answer else ("caller", "quote")
        words = quoted(said(item, key), turns, speaker)
        if words is None:
            learned.left_out.append(LeftOut(question, "no_quote"))
            return
        heard = Quote(words, call, speaker)
        earlier = before(item, question)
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
        learned.repeats.append(
            replace(
                earlier,
                quotes=(*earlier.quotes, heard),
                newer=newer,
            )
        )

    def yes(item: dict[str, Any], key: str) -> bool:
        return said(item, key).casefold() == "true"  # true, or "true" as a string

    rows = reply.get("questions")
    asked = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    # Answered ones first, so a question asked twice is kept with its answer.
    asked.sort(key=lambda r: not yes(r, "answered"))
    for item in asked:
        if not (question := said(item, "question")):
            continue
        # The model states facts about each question. What to keep is decided here.
        answered = yes(item, "answered")
        words = said(item, "answer_quote")
        by_agent = quoted(words, turns, "agent") is not None
        # Words both of them said, such as "yes", do not show the teammate answered.
        by_teammate = answered and not by_agent and quoted(words, turns) is not None
        answer = said(item, "answer") if by_teammate else ""
        earlier = before(item, question)
        reason: Reason | None = None
        newer = ""
        if str(item.get("in_scope")).casefold() == "false":
            reason = "out_of_scope"
        elif yes(item, "private"):  # one caller's own case never goes further
            reason = "one_time"
        # Before the next two facts: next to the approved answer, which the
        # agent's instructions hold too, a new price can look like an exception
        # or like something already known. The check knows a favour from a change.
        elif (
            by_teammate
            and earlier is not None
            and earlier.status == "approved"
            and (newer := await _newer(llm, earlier, words, turns))
        ):
            answer = newer
        elif yes(item, "exception"):
            reason = "one_time"
        elif yes(item, "in_instructions"):
            reason = "known"
        elif answered and not by_teammate:
            unproven = not by_agent and (words or "teammate" in spoke)
            reason = "no_quote" if unproven else "answered"
        if reason:
            learned.left_out.append(LeftOut(question, reason))
            continue
        keep(item, question, answer, newer)
    return learned
