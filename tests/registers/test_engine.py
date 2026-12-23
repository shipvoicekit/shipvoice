"""The engine: the rules reach the instructions, the marker never reaches the caller,
and moments are read from the caller's words and tone."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from livekit.agents.llm import ChatChunk, ChoiceDelta

from shipvoice.registers import (
    Callers,
    Moment,
    Moments,
    Rules,
    Topic,
    read_moment,
    read_tone,
    strip_marker,
)
from shipvoice.registers.engine import sound, words

RULES = Rules(
    caller=Callers(
        first_time="Welcome them warmly and say who you are.",
        returning="Greet them as someone you know. Skip the introduction.",
    ),
    topics=(
        Topic(
            id="claims",
            name="a claim",
            when="an accident or a claim number",
            sounds="Gently and slower. No small talk.",
        ),
        Topic(id="booking", name="a booking", sounds="Brisk and cheerful."),
    ),
)
ALL = {"upset", "confused", "hurry", "wants_person"}


def test_a_regular_gets_the_regular_rule_and_a_new_caller_the_first_time_rule():
    regular = words(RULES, returning=True)
    new = words(RULES, returning=False)
    assert "Skip the introduction" in regular and "Welcome them warmly" not in regular
    assert "Welcome them warmly" in new and "Skip the introduction" not in new


def test_every_topic_is_in_the_instructions_with_the_marker_rule():
    said = words(RULES, returning=False)
    assert '"claims": when the call is about a claim (an accident' in said
    assert '"booking": when the call is about a booking' in said
    assert '<register topic="ID"/>' in said


def test_a_realtime_model_gets_the_rules_but_never_a_marker_it_would_speak():
    rules = RULES.model_copy(
        update={"moments": Moments(upset=Moment(on=True, sounds="Lower and slower."))}
    )
    said = words(rules, returning=False, marker=False)
    assert "Gently and slower" in said and "<register" not in said
    assert "When the caller is upset, speak this way: Lower and slower." in said


def test_no_rules_add_nothing():
    assert words(Rules(), returning=False) == ""
    assert sound(Rules(), returning=False) == ""


def test_the_delivery_notes_carry_every_rule():
    notes = sound(RULES, returning=False)
    assert (
        "Gently and slower" in notes
        and "Brisk and cheerful" in notes
        and "Welcome them" in notes
    )


async def _stream(*parts: Any):
    for part in parts:
        yield part


def _run(*parts: Any) -> tuple[str, list[dict[str, str]]]:
    seen: list[dict[str, str]] = []

    async def go() -> str:
        out = []
        async for chunk in strip_marker(_stream(*parts), seen.append):
            out.append(chunk if isinstance(chunk, str) else chunk.delta.content)
        return "".join(out)

    return asyncio.run(go()), seen


def test_the_marker_is_never_spoken_even_split_across_chunks():
    said, seen = _run("<regi", 'ster topic="cla', 'ims"/> I am sorry', " to hear that.")
    assert said == "I am sorry to hear that."
    assert seen == [{"topic": "claims"}]


def test_a_reply_without_a_marker_is_spoken_as_it_came():
    said, seen = _run("<emotion value", '="calm"/>Sure.')
    assert said == '<emotion value="calm"/>Sure.'
    assert seen == [{}]


def test_a_marker_after_other_words_or_a_second_one_is_never_spoken():
    said, _ = _run("Sure. ", '<register topic="claims"/>', " Let's look.")
    assert said.replace("  ", " ") == "Sure. Let's look."
    said, seen = _run(
        '<register topic="claims"/>Hi ', "<regis", 'ter topic="booking"/>', " there."
    )
    assert said.replace("  ", " ") == "Hi there."
    assert seen == [{"topic": "claims"}]


def test_the_marker_is_taken_from_a_model_chunk_too():
    chunk = ChatChunk(
        id="1",
        delta=ChoiceDelta(
            role="assistant", content='<register topic="booking"/>Great!'
        ),
    )
    said, seen = _run(chunk)
    assert said == "Great!"
    assert seen == [{"topic": "booking"}]


@pytest.mark.parametrize(
    ("said", "moment"),
    [
        ("Can I speak to a real person please?", "wants_person"),
        ("Just get me your manager.", "wants_person"),
        ("This is ridiculous, I am really frustrated.", "upset"),
        ("Sorry, what do you mean?", "confused"),
        ("I don't understand.", "confused"),
        ("I'm in a hurry, make it quick.", "hurry"),
        ("Yes, Tuesday at ten works for me.", ""),
    ],
)
def test_a_moment_is_read_from_the_callers_words(said: str, moment: str) -> None:
    assert read_moment(said, [], ALL) == moment


def test_the_same_complaint_again_is_upset_and_the_same_question_again_confused():
    complaint = "My order came late and nobody called me back."
    question = "When is the office open on Saturday?"
    assert read_moment(complaint, [complaint], ALL) == "upset"
    assert read_moment(question, [question], ALL) == "confused"


def test_a_moment_switched_off_is_never_noticed():
    assert read_moment("Let me talk to a human.", [], {"upset"}) == ""


def _profile(emotion: str = "neutral", style: str = "normal", confidence: float = 0.8):
    return {
        "voice_profile": {
            "emotion": [{"label": emotion, "confidence": confidence}],
            "vocal_style": [{"label": style, "confidence": confidence}],
        }
    }


@pytest.mark.parametrize(
    ("emotion", "style", "moment"),
    [
        ("angry", "normal", "upset"),
        ("sad", "normal", "upset"),
        ("neutral", "shouting", "upset"),
        ("neutral", "mumbling", "confused"),
        ("neutral", "whispering", "quiet"),
        ("happy", "laughing", ""),
    ],
)
def test_each_tone_marks_its_moment(emotion: str, style: str, moment: str) -> None:
    heard = read_tone(_profile(emotion, style), {"upset", "confused", "quiet"})
    assert (heard[0] if heard else "") == moment


def test_a_tone_below_the_floor_or_switched_off_marks_nothing() -> None:
    assert read_tone(_profile("angry", confidence=0.59), {"upset"}) is None
    assert read_tone(_profile("angry", confidence=0.6), {"upset"}) == ("upset", "angry")
    assert read_tone(_profile("angry"), {"confused"}) is None
