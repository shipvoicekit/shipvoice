"""The engine: moments are read from the caller's words and tone, and the
instruction text is the same as ShipVoice Pro's engine gives today."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from shipvoice.registers import Moment, RegisterCall, Rules, Topic
from shipvoice.registers.engine import read_moment, read_tone, words

ALL = {"upset", "confused", "hurry", "wants_person"}
BUILT = {
    "upset": "Slow down. Say what went wrong before you fix it.",
    "confused": "One step at a time, in plain words.",
    "hurry": "Short answers. Skip the small talk.",
    "quiet": "Check in once, gently.",
    "hard_news": "Say it plainly and kindly, then what comes next.",
    "wants_person": "Say you will pass them to a person.",
}
# Pro's words() at its main 9c7afe16, run on the same three rule sets.
PRO = json.loads((Path(__file__).parent / "pro_words.json").read_text())
CASES = {
    "starter": (
        {
            "first_time": "Say who you are and what you can help with.",
            "returning": "Greet them as someone you know. Skip the introduction.",
        },
        (),
        set(BUILT),
    ),
    "topics": (
        {"first_time": "Say who you are."},
        (
            Topic(id="booking", name="a booking", sounds="Brisk and cheerful."),
            Topic(
                id="billing", name="a bill", sounds="Calm and exact.", when="money owed"
            ),
        ),
        {"upset", "hard_news"},
    ),
    "hard_only": ({}, (), {"hard_news"}),
}


def _rules(case: str, returning: bool) -> Rules:
    callers, topics, on = CASES[case]
    return Rules(
        caller="returning" if returning else "first_time",
        callers=callers,
        topics=topics,
        moments=tuple(Moment(id=k, sounds=v) for k, v in BUILT.items() if k in on),
    )


def _pro_shaped(rules: Rules) -> NS:
    on = {m.id: m.sounds for m in rules.moments}
    return NS(
        caller=NS(
            first_time=rules.callers.get("first_time", ""),
            returning=rules.callers.get("returning", ""),
        ),
        topics=rules.topics,
        moments=NS(**{k: NS(on=k in on, sounds=on.get(k, "")) for k in BUILT}),
    )


@pytest.mark.parametrize("key", sorted(PRO))
def test_without_the_order_line_the_text_is_pros(key: str) -> None:
    case, returning, marker = key.split("|")
    rules = _rules(case, returning == "1")
    text = RegisterCall(rules).instructions(marker=marker == "1", order=False)
    assert text == PRO[key]
    assert text == words(
        _pro_shaped(rules), returning=returning == "1", marker=marker == "1"
    )


def test_the_order_line_closes_the_block_once() -> None:
    text = RegisterCall(_rules("topics", False)).instructions()
    assert text.endswith(
        "When these pull different ways, the moment comes first, then the topic,"
        " then the caller, then the channel."
    )
    assert text.count("pull different ways") == 1
    assert RegisterCall(Rules()).instructions() == ""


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
