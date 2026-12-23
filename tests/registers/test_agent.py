"""RegisterAgent in a real LiveKit AgentSession, with scripted and recorded models."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from livekit.agents import AgentSession, stt
from livekit.agents.voice import Agent

from shipvoice.registers import (
    MOMENT_WAIT,
    Moment,
    Moments,
    RegisterAgent,
    Rules,
    Topic,
)
from tests.registers.fakes import Recorded, ScriptedLLM

RULES = Rules(
    topics=(Topic(id="claims", name="a claim", sounds="Gently and slower."),),
    moments=Moments(
        upset=Moment(on=True, sounds="Slow down. Name what went wrong."),
        confused=Moment(on=True, sounds="One step at a time."),
        quiet=Moment(on=True, sounds="Check in once, gently."),
        hard_news=Moment(on=True, sounds="Say it plainly, then what comes next."),
    ),
)


class Receptionist(RegisterAgent):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(
            instructions="You answer calls for a small office.", rules=RULES, **kwargs
        )


def _spoken(result: Any) -> str:
    return " ".join(
        e.item.text_content or ""
        for e in result.events
        if e.type == "message" and e.item.role == "assistant"
    )


def _notes(model: ScriptedLLM) -> list[str]:
    return [
        m.text_content or "" for m in model.seen[-1].messages() if m.role == "system"
    ]


async def _talk(agent: RegisterAgent, model: ScriptedLLM, *turns: str) -> list[str]:
    said = []
    async with AgentSession(llm=model) as session:
        await session.start(agent)
        for turn in turns:
            said.append(_spoken(await session.run(user_input=turn)))
    return said


def test_the_rules_are_in_the_instructions():
    agent = Receptionist()
    assert agent.instructions.startswith("You answer calls for a small office.")
    assert '"claims": when the call is about a claim' in agent.instructions


def test_the_marker_is_never_spoken_and_each_reply_is_noted():
    model = ScriptedLLM(
        ['<register topic="cla', 'ims"/>I am sorry ', "to hear that."], ["Sure."]
    )
    agent = Receptionist(returning=True)
    said = asyncio.run(_talk(agent, model, "I had an accident.", "Thanks."))
    assert said == ["I am sorry to hear that.", "Sure."]
    assert agent.register_turns == [
        {"caller": "returning", "topic": "claims", "topic_name": "a claim"},
        {"caller": "returning"},
    ]


def test_an_upset_caller_gets_one_reply_in_the_upset_register():
    model = ScriptedLLM(["I hear you."], ["Okay."])
    agent = Receptionist()
    asyncio.run(_talk(agent, model, "This is unacceptable, I'm so angry.", "Fine."))
    assert any("Slow down. Name what went wrong." in n for n in _first(model))
    assert not any("Slow down" in n for n in _notes(model))
    assert agent.register_turns == [
        {"caller": "first_time", "moment": "upset"},
        {"caller": "first_time"},
    ]


def _first(model: ScriptedLLM) -> list[str]:
    return [
        m.text_content or "" for m in model.seen[0].messages() if m.role == "system"
    ]


def test_hard_news_is_marked_by_the_model():
    model = ScriptedLLM(['<register moment="hard_news"/>That date is gone.'])
    agent = Receptionist()
    said = asyncio.run(_talk(agent, model, "Can I come in Friday?"))
    assert said == ["That date is gone."]
    assert agent.register_turns == [{"caller": "first_time", "moment": "hard_news"}]


def test_the_decision_model_marks_a_moment_the_words_missed():
    deciding = Recorded({"moment_upset": 0.9, "moment_confused": 0.1})
    model = ScriptedLLM(["I am sorry."])
    agent = Receptionist(moment_model=deciding)
    asyncio.run(_talk(agent, model, "I can't believe I'm still dealing with this."))
    assert any("Slow down. Name what went wrong." in n for n in _notes(model))
    assert agent.register_turns == [
        {"caller": "first_time", "moment": "upset", "heard": "model"}
    ]
    assert deciding.asked[0][1] == ["moment_confused", "moment_upset"]


def test_the_words_stand_when_the_decision_model_disagrees():
    deciding = Recorded({"moment_upset": 0.1, "moment_confused": 0.95})
    model = ScriptedLLM(["I am sorry."])
    agent = Receptionist(moment_model=deciding)
    asyncio.run(_talk(agent, model, "This is ridiculous."))
    assert agent.register_turns == [{"caller": "first_time", "moment": "upset"}]
    assert deciding.asked == []  # the words marked it, so the model was not asked


@pytest.mark.parametrize("slow", [{"wait": 1.0}, {"fail": True}])
def test_a_slow_or_failing_decision_model_never_holds_the_reply(slow: dict[str, Any]):
    deciding = Recorded({"moment_upset": 0.9}, **slow)
    model = ScriptedLLM(["Okay."])
    agent = Receptionist(moment_model=deciding)

    async def go() -> float:
        start = asyncio.get_running_loop().time()
        await _talk(agent, model, "I can't believe I'm still dealing with this.")
        return asyncio.get_running_loop().time() - start

    took = asyncio.run(go())
    assert took < MOMENT_WAIT + 0.8
    assert agent.register_turns == [{"caller": "first_time"}]


def test_gone_quiet_gives_instructions_and_notes_the_reply():
    agent = Receptionist()
    asked = agent.quiet_reply()
    assert "Check in once, gently." in asked
    agent._note_register({})
    assert agent.register_turns == [{"caller": "first_time", "moment": "quiet"}]


def test_the_tone_in_a_transcript_marks_the_next_reply(monkeypatch: pytest.MonkeyPatch):
    event = stt.SpeechEvent(
        type=stt.SpeechEventType.FINAL_TRANSCRIPT,
        alternatives=[
            stt.SpeechData(
                language="en",
                text="Okay.",
                metadata={
                    "voice_profile": {
                        "emotion": [{"label": "angry", "confidence": 0.9}]
                    }
                },
            )
        ],
    )

    async def default(_agent: Any, _audio: Any, _settings: Any):
        yield event

    monkeypatch.setattr(Agent.default, "stt_node", default)
    agent = Receptionist(tone=True)

    async def hear() -> list[Any]:
        async def frames():
            if False:
                yield

        return [e async for e in agent.stt_node(frames(), None)]

    assert asyncio.run(hear()) == [event]
    model = ScriptedLLM(["I hear you."])
    asyncio.run(_talk(agent, model, "Okay."))
    assert any("Slow down." in n for n in _notes(model))
    assert agent.register_turns == [
        {"caller": "first_time", "moment": "upset", "heard": "angry"}
    ]


def test_a_realtime_agent_gets_no_marker_rule():
    agent = Receptionist(realtime=True)
    assert "<register" not in agent.instructions
    assert "Gently and slower." in agent.instructions
