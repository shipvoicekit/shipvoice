"""The session end hook: your function first, then learning, and nothing that
LiveKit cannot send to the job's process."""

from __future__ import annotations

import asyncio
import json
import pickle
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("livekit.agents")

from livekit.agents import Agent, AgentTask
from livekit.agents.llm import AgentHandoff, RealtimeModel
from livekit.agents.llm.chat_context import Instructions

from shipvoice.learning import (
    Learner,
    SQLiteStore,
    Suggestion,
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
        "questions": [
            {
                "question": "Is there parking?",
                "answered": True,
                "answer": "Free parking behind the building.",
                "answer_quote": "free parking behind the building",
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


async def test_a_call_the_caller_never_spoke_on_makes_no_model_call(tmp_path):
    learner = Learner(store=str(tmp_path / "l.db"))
    model = Replies()
    await learner.at_end()(call(learner, model, ("agent", "Hello?")))
    assert model.seen == []


UNANSWERED = json.dumps(
    {
        "questions": [
            {
                "question": "Is there parking?",
                "answered": False,
                "quote": "is there parking",
            }
        ]
    }
)


async def test_a_question_with_no_teammate_on_the_call_is_kept_and_told(tmp_path):
    told = []
    learner = Learner(
        store=str(tmp_path / "l.db"), on_suggestion=lambda ctx, s: told.append(s)
    )
    turns = ("caller", "Is there parking?"), ("agent", "I'm not sure, sorry.")
    await learner.at_end()(call(learner, Replies(UNANSWERED), *turns))
    await learner.at_end()(call(learner, Replies(UNANSWERED), *turns))
    [kept] = await learner.store.recent(10, "unanswered")
    assert len(kept.quotes) == 2 and [s.id for s in told] == [kept.id, kept.id]

    # Kai answers it on a later call.
    turns = (
        ("caller", "Is there parking?"),
        ("teammate", "free parking behind the building"),
    )
    await learner.at_end()(call(learner, Replies(PARKING), *turns))
    [kept] = await learner.store.recent(10)
    assert (kept.status, kept.answer) == ("open", "Free parking behind the building.")


class Room:
    def __init__(self):
        self.remote_participants = {}

    def on(self, *_):
        pass


async def attached(learner, agent):
    """A call on which the learner is attached to a session with this agent."""
    from livekit import rtc

    session = rtc.EventEmitter()
    session.current_agent, session.room_io, session.llm = agent, None, Replies()
    ctx = SimpleNamespace(
        job=SimpleNamespace(id=f"AJ_{time.monotonic_ns()}"), room=Room()
    )
    learner.attach(ctx, session)
    c = _learner._CALLS.pop(ctx.job.id)
    while c.tasks:
        await asyncio.sleep(0.01)
    return session, c


async def test_an_approved_answer_reaches_the_next_calls_agent_and_one_it_hands_off_to(
    tmp_path,
):
    learner = Learner(store=str(tmp_path / "l.db"))
    await learner.store.add(
        Suggestion("Is there parking?", "Free, out back.", status="approved")
    )
    await learner.store.add(Suggestion("Fees?", "Ten dollars.", status="open"))
    await learner.store.add(Suggestion("Where?", "[ADDRESS]", status="approved"))

    first = Agent(instructions="Front desk.")
    session, c = await attached(learner, first)
    assert first.instructions.startswith("Front desk.")
    assert "Is there parking?\n  Free, out back." in first.instructions
    assert "Fees" not in first.instructions and "Where" not in first.instructions

    billing = Agent(
        instructions=Instructions("Billing.", audio="Be brief.", dynamic="Now")
    )
    session.current_agent = billing
    for _ in range(2):  # handed back and forth: added once
        session.emit(
            "conversation_item_added",
            SimpleNamespace(item=AgentHandoff(new_agent_id="billing")),
        )
        while c.tasks:
            await asyncio.sleep(0.01)
    assert billing.instructions.common.count("Free, out back.") == 1
    assert (billing.instructions.audio, billing.instructions.dynamic) == (
        "Be brief.",
        "Now",
    )


async def test_with_nothing_approved_or_teach_off_the_instructions_are_left_alone(
    tmp_path,
):
    agent = Agent(instructions="Front desk.")
    await attached(Learner(store=str(tmp_path / "l.db")), agent)
    off = Learner(store=str(tmp_path / "l.db"), teach=False)
    await off.store.add(Suggestion("Parking?", "Out back.", status="approved"))
    await attached(off, agent)
    assert agent.instructions == "Front desk."


async def test_a_store_that_is_down_never_stops_the_call(tmp_path, caplog):
    learner = Learner(store="postgresql://kai:secret@127.0.0.1:1/none")
    agent = Agent(instructions="Front desk.")
    await attached(learner, agent)
    assert agent.instructions == "Front desk."
    assert "no approved answers" in caplog.text and "secret" not in caplog.text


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
        call(learner, Replies("not json", "nor this"), ("teammate", "hello"))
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


class Consent(AgentTask[bool]):
    def __init__(self):
        super().__init__(instructions="Ask for consent only.")


class Desk(Agent):
    def __init__(self, first, **kwargs):
        super().__init__(instructions="Open nine to five.", **kwargs)
        self.first = first

    async def on_enter(self):
        if self.first:
            await self.first


@pytest.mark.parametrize("on_agent", [True, False], ids=["agent", "session"])
@pytest.mark.parametrize("starts_with", ["itself", "a task", "a task to the end"])
async def test_it_learns_with_the_agents_model_and_instructions(
    tmp_path, on_agent, starts_with
):
    """The model can be on the agent, as in LiveKit's starter, or on the session,
    and the agent can start with a task that has neither."""
    from livekit.agents import AgentSession

    model = Replies("{}")
    learner = Learner(store=str(tmp_path / "l.db"))
    await learner.store.add(Suggestion("Parking?", "Out back.", status="approved"))
    session = AgentSession() if on_agent else AgentSession(llm=model)
    first = Consent() if starts_with != "itself" else None
    await session.start(Desk(first, **({"llm": model} if on_agent else {})))
    ctx = SimpleNamespace(
        job=SimpleNamespace(id=f"AJ_{time.monotonic_ns()}"), room=Room()
    )
    learner.attach(ctx, session)
    c = _learner._CALLS[ctx.job.id]
    assert (c.agent is None) == (first is not None)
    await asyncio.sleep(0.2)
    if starts_with == "a task":
        first.complete(True)
        await asyncio.sleep(0.2)
        assert isinstance(c.agent, Desk)
    c.heard += [
        _learner._Heard(Turn("caller", "Is it open?"), 1.0),
        _learner._Heard(Turn("agent", "Yes."), 2.0),
    ]
    await session.aclose()
    await learner.at_end()(ctx)
    [seen] = model.seen
    assert "Open nine to five." in seen and "Ask for consent" not in seen
    assert seen.count("Out back.") == 1


def test_a_realtime_model_is_not_used_to_learn():
    agent = Agent(instructions="Hi.")
    session = SimpleNamespace(llm=object(), current_agent=agent)
    c = _learner._Call(Learner(), session=session)
    c.learner._look(c)
    assert c.agent is agent and c.model is None


@pytest.mark.parametrize("instructions", ["Front desk.", Instructions("Front desk.")])
async def test_a_running_agents_next_reply_has_the_approved_answers(
    tmp_path, caplog, instructions
):
    from livekit.agents import AgentSession

    learner = Learner(store=str(tmp_path / "l.db"))
    await learner.store.add(Suggestion("Parking?", "Out back.", status="approved"))
    model = Replies("Hello", "Out back.")
    async with AgentSession(llm=model) as session:
        await session.start(agent=Agent(instructions=instructions))
        c = _learner._Call(learner, session, None, known="")
        await learner._load(c)
        await session.run(user_input="Is there parking?")
    assert "Front desk." in model.seen[-1] and "Out back." in model.seen[-1]
    assert "could not add" not in caplog.text


async def test_a_realtime_model_is_given_plain_text():
    given = []

    async def update(text):
        given.append(text)

    realtime = Mock(spec=RealtimeModel)
    agent = SimpleNamespace(
        instructions=Instructions("Front desk.", dynamic="Noon."),
        llm=None,
        update_instructions=update,
    )
    await _learner._teach(SimpleNamespace(current_agent=agent, llm=realtime), "\nMore")
    assert given == ["Front desk.\nNoon.\nMore"]


async def test_a_changed_answer_is_told_and_the_agent_keeps_the_old_one(tmp_path):
    told = []
    learner = Learner(
        store=str(tmp_path / "l.db"), on_suggestion=lambda ctx, s: told.append(s)
    )
    kept = await learner.store.add(Suggestion("Is there parking?", "Five dollars."))
    await learner.store.decide(kept.id, "approved")
    model = Replies(
        PARKING,
        '{"different": true, "teammate_answer": "Free parking behind the building."}',
    )
    await learner.at_end()(
        call(learner, model, ("teammate", "free parking behind the building"))
    )
    [one] = told
    assert one.newer == "Free parking behind the building."
    now = await learner.store.recent(10, "approved")
    text = _learner.approved_answers(now)
    assert "Five dollars." in text and "Free parking" not in text


async def test_an_answer_approved_while_the_model_reads_is_not_called_changed(tmp_path):
    told = []
    learner = Learner(
        store=str(tmp_path / "l.db"), on_suggestion=lambda ctx, s: told.append(s)
    )
    kept = await learner.store.add(Suggestion("Is there parking?", "Five dollars."))
    read = learner.store.recent

    async def then_approved(*args):
        found = await read(*args)
        await learner.store.decide(kept.id, "approved", "Six dollars.")
        return found

    learner.store.recent = then_approved
    again = PARKING.replace('"same_as": null', f'"same_as": "{kept.id}"')
    await learner.at_end()(
        call(learner, Replies(again), ("teammate", "free parking behind the building"))
    )
    [now] = await read(10)
    assert (now.answer, now.newer, len(now.quotes)) == ("Six dollars.", "", 1)
    assert told == []
