"""The session end hook: your function first, then learning, and nothing that
LiveKit cannot send to the job's process."""

from __future__ import annotations

import json
import pickle
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("livekit.agents")

from shipvoice.learning import (
    Learner,
    SQLiteStore,
    _learner,
)
from shipvoice.redact import Redacted, Redactor, Turn
from tests.learning.fakes import Replies

saved: list[str] = []


def save(ctx):  # module level, as LiveKit pickles it
    saved.append(ctx.job.id)


def broken(ctx):
    raise RuntimeError("the caller's number is 416 555 0100")


PARKING = json.dumps(
    {
        "found": [
            {
                "question": "Is there parking?",
                "answer": "Free parking behind the building.",
                "quote": "free parking behind the building",
                "same_as": None,
            }
        ]
    }
)


def call(learner, model, *turns):
    ctx = SimpleNamespace(job=SimpleNamespace(id=f"AJ_{time.monotonic_ns()}"))
    c = _learner._Call(
        learner,
        session=None,
        model=model,
        known="We open at nine.",
        caller_name="John Doe",
    )
    for i, (speaker, text) in enumerate(turns):
        c.heard.append(_learner._Heard(Turn(speaker, text), 100.0 + i))
    _learner._CALLS[ctx.job.id] = c
    return ctx


def test_the_session_end_function_pickles_even_with_a_model_on_the_learner(tmp_path):
    learner = Learner(llm=Replies(), store=SQLiteStore(str(tmp_path / "l.db")))
    end = pickle.loads(pickle.dumps(learner.at_end(save)))
    assert end.then is save


async def saved_redacted(ctx, transcript):  # module level, as LiveKit pickles it
    saved.append(transcript.text())


def test_it_pickles_with_the_redact_hook_too(tmp_path):
    from shipvoice.redact.livekit import redacted

    learner = Learner(store=str(tmp_path / "l.db"))
    pickle.loads(
        pickle.dumps(learner.at_end(redacted(saved_redacted, names=["John Doe"])))
    )


def test_final_transcripts_are_kept_as_soon_as_they_are_heard():
    # LiveKit skips on_user_turn_completed while a session closes, so a teammate
    # who answers and hangs up at once is kept only from the transcript.
    c = _learner._Call(None, session=None, model=None, known="")
    keep = _learner._keeper(c, "teammate", lambda: "Kai")
    keep(SimpleNamespace(transcript="free park", is_final=False))
    keep(SimpleNamespace(transcript="Free parking out back.", is_final=True))
    keep(SimpleNamespace(transcript="  ", is_final=True))
    assert [(h.turn, h.name) for h in c.heard] == [
        (Turn("teammate", "Free parking out back."), "Kai")
    ]


def test_only_people_are_listened_to():
    from livekit import rtc

    kinds = rtc.ParticipantKind
    assert kinds.PARTICIPANT_KIND_SIP in _learner._PEOPLE
    assert kinds.PARTICIPANT_KIND_STANDARD in _learner._PEOPLE
    assert kinds.PARTICIPANT_KIND_AGENT not in _learner._PEOPLE
    assert kinds.PARTICIPANT_KIND_EGRESS not in _learner._PEOPLE


async def test_your_function_runs_then_the_suggestion_is_kept_and_told(tmp_path):
    told = []
    learner = Learner(
        store=str(tmp_path / "l.db"), on_suggestion=lambda ctx, s: told.append(s)
    )
    model = Replies(PARKING)
    ctx = call(
        learner,
        model,
        ("caller", "Is there parking?"),
        ("teammate", "Yes, free parking behind the building."),
    )
    await learner.at_end(save)(ctx)
    assert saved[-1] == ctx.job.id
    assert [s.question for s in told] == ["Is there parking?"]
    assert told[0].id and told[0].quotes[0].call == ctx.job.id
    assert "We open at nine." in model.seen[0]
    assert ctx.job.id not in _learner._CALLS


async def test_the_same_question_next_call_is_merged_not_added(tmp_path):
    learner = Learner(store=str(tmp_path / "l.db"))
    first = Replies(PARKING)
    await learner.at_end()(
        call(learner, first, ("teammate", "free parking behind the building"))
    )
    kept = (await learner.store.recent(10))[0]
    again = Replies(PARKING.replace('"same_as": null', f'"same_as": "{kept.id}"'))
    await learner.at_end()(
        call(learner, again, ("teammate", "yes, free parking behind the building"))
    )
    [only] = await learner.store.recent(10)
    assert only.id == kept.id and len(only.quotes) == 2


async def test_a_rejected_suggestion_heard_again_is_not_told_again(tmp_path):
    told = []
    learner = Learner(
        store=str(tmp_path / "l.db"), on_suggestion=lambda ctx, s: told.append(s)
    )
    await learner.at_end()(
        call(
            learner, Replies(PARKING), ("teammate", "free parking behind the building")
        )
    )
    kept = told.pop()
    await learner.store.decide(kept.id, "rejected")
    again = Replies(PARKING.replace('"same_as": null', f'"same_as": "{kept.id}"'))
    await learner.at_end()(
        call(learner, again, ("teammate", "free parking behind the building"))
    )
    assert told == []


async def test_a_call_without_a_teammate_makes_no_model_call(tmp_path):
    learner = Learner(store=str(tmp_path / "l.db"))
    model = Replies()
    await learner.at_end()(call(learner, model, ("caller", "Hi"), ("agent", "Hello")))
    assert model.seen == []


async def test_learning_still_runs_when_your_function_fails_and_your_error_reaches_livekit(
    tmp_path,
):
    learner = Learner(store=str(tmp_path / "l.db"))
    model = Replies(PARKING)
    with pytest.raises(RuntimeError):
        await learner.at_end(broken)(
            call(learner, model, ("teammate", "free parking behind the building"))
        )
    assert len(await learner.store.recent(10)) == 1


async def test_a_failing_model_never_raises_out_of_session_end(tmp_path, caplog):
    learner = Learner(store=str(tmp_path / "l.db"))
    await learner.at_end(save)(
        call(learner, Replies("not json"), ("teammate", "hello"))
    )
    assert "learning: failed (ValueError)" in caplog.text


class Masks(Redactor):
    def __init__(self):
        self.names = []

    async def redact(self, turns, *, names=()):
        self.names = list(names)
        return Redacted(
            turns=[Turn(t.speaker, t.text.replace("John Doe", "[NAME]")) for t in turns]
        )


async def test_the_call_is_redacted_before_the_model_sees_it(tmp_path):
    redactor = Masks()
    learner = Learner(store=str(tmp_path / "l.db"), redactor=redactor)
    model = Replies("{}")
    ctx = call(learner, model, ("caller", "I'm John Doe"), ("teammate", "Hi John Doe"))
    _learner._CALLS[ctx.job.id].teammate_names.append("Kai")
    await learner.at_end()(ctx)
    assert redactor.names == ["John Doe", "Kai"]
    assert "John Doe" not in model.seen[0].split("Call:")[1]


def test_by_default_it_uses_the_sessions_own_model_and_the_agents_instructions():
    model = Replies()
    session = SimpleNamespace(
        llm=model, current_agent=SimpleNamespace(instructions="Open nine to five.")
    )
    assert Learner()._model(session) is model
    assert _learner._instructions(session) == "Open nine to five."
    realtime = SimpleNamespace(llm=object())  # a realtime model is not an LLM
    assert Learner()._model(realtime) is None
