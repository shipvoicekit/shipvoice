"""Register in real LiveKit sessions, with fake models only: the note reaches the
model, the marker never reaches the caller, and each heard reply is recorded once."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest
from livekit.agents import (
    Agent,
    AgentSession,
    AgentTask,
    APIConnectionError,
    APIConnectOptions,
    function_tool,
    llm,
)
from livekit.agents.llm import FunctionToolCall

from shipvoice.registers import (
    Moment,
    Register,
    RegisterCall,
    Rules,
    Topic,
    Turn,
    written_rules,
)
from tests.registers.fakes import FailingLLM, Recorded, ScriptedLLM

UPSET = "Slow down. Say what went wrong before you fix it."
TOPICS = [Topic(id="billing", name="a bill", sounds="Calm and exact.")]


def _system(ctx: llm.ChatContext) -> list[str]:
    return [m.text_content or "" for m in ctx.messages() if m.role == "system"]


def _noted(ctx: llm.ChatContext, sounds: str = UPSET) -> bool:
    return any(t.startswith("Right now") and sounds in t for t in _system(ctx))


class Kai(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions="You are Kai, the receptionist of a small clinic."
        )

    @function_tool()
    async def look_up(self) -> str:
        """Look up the caller's order."""
        return "Shipped yesterday."


async def _talk(
    register: Register, *lines: str, agent: Agent | None = None
) -> AgentSession:
    session: AgentSession = AgentSession(llm=register)
    register.attach(session)
    await session.start(agent or Kai())
    for line in lines:
        await session.run(user_input=line)
    return session


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


# The three bugs of the agent-based version, written first.


def test_a_after_a_tool_call_the_note_is_kept_and_the_reply_recorded_once() -> None:
    model = ScriptedLLM(
        [FunctionToolCall(name="look_up", arguments="{}", call_id="c1")],
        ["It shipped yesterday."],
    )
    register = Register(model)

    async def go() -> None:
        session = await _talk(register, "This is unacceptable, where is my order?")
        await session.aclose()

    _run(go())
    assert len(model.seen) == 2
    assert _noted(model.seen[0]) and _noted(model.seen[1])
    assert [(r.moment, r.reason, r.text) for r in register.replies] == [
        ("upset", "words", "It shipped yesterday.")
    ]


def test_b_the_same_turn_generated_twice_keeps_the_note_and_one_record() -> None:
    model = ScriptedLLM(["I hear you."], ["I hear you."])
    register = Register(model)

    async def go() -> None:
        session: AgentSession = AgentSession(llm=register)
        register.attach(session)
        await session.start(Kai())
        # A generation the session drops, such as a preemptive one, then the real one.
        ctx = llm.ChatContext()
        ctx.add_message(role="user", content="This is unacceptable.")
        async with register.chat(chat_ctx=ctx) as stream:
            async for _ in stream:
                pass
        await session.run(user_input="This is unacceptable.")
        await session.aclose()

    _run(go())
    assert _noted(model.seen[0]) and _noted(model.seen[1])
    assert len(register.replies) == 1


def test_c_a_late_answer_for_one_yes_never_marks_the_next_yes() -> None:
    class SlowFirst(Recorded):
        def __init__(self) -> None:
            super().__init__({"moment_upset": 0.9})
            self.calls = 0

        async def _evaluate_impl(self, **kwargs: Any) -> Any:
            self.calls += 1
            if self.calls == 1:
                await asyncio.sleep(0.4)
                self.results = {"moment_upset": 0.9}
            else:
                self.results = {"moment_upset": 0.1}
            return await super()._evaluate_impl(**kwargs)

    model = ScriptedLLM(["Okay."], ["Okay."])
    register = Register(model, decision_model=SlowFirst())

    async def go() -> None:
        session = await _talk(register, "yes")
        await asyncio.sleep(0.5)
        await session.run(user_input="yes")
        await session.aclose()

    _run(go())
    assert [r.moment for r in register.replies] == ["", ""]
    assert not _noted(model.seen[1])


# The marker.


@pytest.mark.parametrize(
    "parts",
    [
        ['<register topic="billing"/>', " It is due Friday."],
        ["<reg", 'ister topic="bil', 'ling"/> It is', " due Friday."],
        ["<", "register", ' topic="billing"/>', "It is due Friday."],
    ],
)
def test_the_marker_is_never_spoken_even_split_across_chunks(parts: list[str]) -> None:
    register = Register(ScriptedLLM(parts), topics=TOPICS)

    async def go() -> list[str]:
        session = await _talk(register, "When is my bill due?")
        said = [
            i.text_content or ""
            for i in session.history.items
            if getattr(i, "role", "") == "assistant"
        ]
        await session.aclose()
        return said

    assert _run(go()) == ["It is due Friday."]
    assert register.replies[0].topic == "billing"


def test_a_late_marker_is_taken_out_and_its_topic_kept() -> None:
    register = Register(
        ScriptedLLM(["Sure. ", '<register topic="billing"/>', "It is due Friday."]),
        topics=TOPICS,
    )

    async def go() -> None:
        session = await _talk(register, "When is my bill due?")
        await session.aclose()

    _run(go())
    assert register.replies[0].text == "Sure. It is due Friday."
    assert register.replies[0].topic == "billing"


def test_hard_news_is_marked_by_the_model_and_recorded() -> None:
    register = Register(
        ScriptedLLM(
            ['<register topic="none" moment="hard_news"/>', "We cannot refund that."]
        )
    )

    async def go() -> None:
        session = await _talk(register, "Can I get a refund?")
        await session.aclose()

    _run(go())
    reply = register.replies[0]
    assert (reply.moment, reply.reason, reply.text) == (
        "hard_news",
        "marker",
        "We cannot refund that.",
    )


# The conversation and the wrapped model.


def test_the_stored_history_is_never_changed() -> None:
    model = ScriptedLLM(["I hear you."])
    register = Register(model)

    async def go() -> list[str]:
        session = await _talk(register, "This is ridiculous.")
        kept = [m.text_content or "" for m in session.history.messages()]
        await session.aclose()
        return kept

    kept = _run(go())
    assert not any("How you speak" in t or t.startswith("Right now") for t in kept)
    assert any("How you speak" in t for t in _system(model.seen[0]))


def test_options_pass_through_and_metrics_count_once() -> None:
    model = ScriptedLLM(["Okay."])
    register = Register(model)
    metrics: list[Any] = []
    register.on("metrics_collected", metrics.append)
    tool = function_tool(lambda: "x", name="noop", description="Does nothing.")
    options = APIConnectOptions(max_retry=1, timeout=3.0)

    async def go() -> None:
        ctx = llm.ChatContext()
        ctx.add_message(role="user", content="hi")
        async with register.chat(
            chat_ctx=ctx,
            tools=[tool],
            conn_options=options,
            tool_choice="auto",
            parallel_tool_calls=False,
            extra_kwargs={"temperature": 0.2},
            response_format={"type": "json_object"},
        ) as stream:
            async for _ in stream:
                pass
        await asyncio.sleep(0)

    _run(go())
    sent = model.sent[0]
    assert sent["tools"] == [tool] and sent["conn_options"] == options
    assert sent["tool_choice"] == "auto" and sent["parallel_tool_calls"] is False
    assert sent["extra_kwargs"] == {"temperature": 0.2}
    assert sent["response_format"] == {"type": "json_object"}
    assert len(metrics) == 1
    assert register.model == "scripted"
    register.prewarm()
    _run(register.aclose())
    assert (model.prewarmed, model.closed) == (1, 1)


def test_a_failing_model_is_retried_once_by_its_own_options_and_errors_once() -> None:
    model = FailingLLM()
    register = Register(model)
    errors: list[Any] = []
    register.on("error", errors.append)

    async def go() -> None:
        ctx = llm.ChatContext()
        ctx.add_message(role="user", content="hi")
        options = APIConnectOptions(max_retry=2, retry_interval=0.0, timeout=1.0)
        with pytest.raises(APIConnectionError):
            async with register.chat(chat_ctx=ctx, conn_options=options) as stream:
                async for _ in stream:
                    pass

    _run(go())
    assert model.tries == 3
    assert len(errors) == 1


# Moments.


def test_a_slow_decision_model_never_holds_the_reply() -> None:
    model = ScriptedLLM(["Okay."])
    register = Register(model, decision_model=Recorded({"moment_upset": 0.9}, wait=2.0))

    async def go() -> float:
        session: AgentSession = AgentSession(llm=register)
        await session.start(Kai())
        start = time.monotonic()
        await session.run(user_input="Fine, whatever you say.")
        took = time.monotonic() - start
        await session.aclose()
        return took

    assert _run(go()) < 1.0
    assert not _noted(model.seen[0])


def test_a_custom_moment_is_noticed_by_its_phrases_or_its_question() -> None:
    price = Moment(
        id="price_objection",
        sounds="Acknowledge it, then show the value.",
        phrases=("too expensive",),
        ask="The caller pushes back on price.",
    )
    by_words = Register(ScriptedLLM(["I see."]), moments=[price])
    deciding = Recorded({"moment_price_objection": 0.9})
    by_model = Register(
        ScriptedLLM(["I see."]), moments=[price], decision_model=deciding
    )

    async def go() -> None:
        for register, line in (
            (by_words, "That is too expensive."),
            (by_model, "Hmm, that much?"),
        ):
            session = await _talk(register, line)
            await session.aclose()

    _run(go())
    assert [(r.moment, r.reason) for r in by_words.replies] == [
        ("price_objection", "words")
    ]
    assert [(r.moment, r.reason) for r in by_model.replies] == [
        ("price_objection", "model")
    ]
    assert "moment_price_objection" in deciding.asked[0][1]
    assert _noted(by_model.wrapped.seen[0], "Acknowledge it, then show the value.")  # type: ignore[attr-defined]


def test_tone_marks_the_next_reply_when_the_words_do_not() -> None:
    from livekit.agents import stt

    register = Register(ScriptedLLM(["Okay."]), tone=True)
    register.hear(
        stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[
                stt.SpeechData(
                    language="en",
                    text="fine",
                    metadata={
                        "voice_profile": {
                            "emotion": [{"label": "angry", "confidence": 0.9}]
                        }
                    },
                )
            ],
        )
    )

    async def go() -> None:
        session = await _talk(register, "Fine.")
        await session.aclose()

    _run(go())
    reply = register.replies[0]
    assert (reply.moment, reply.reason, reply.tone) == ("upset", "tone", "angry")


def test_a_quiet_caller_gets_one_check_in() -> None:
    register = Register(ScriptedLLM(["Okay."], ["Are you still there?"]))

    async def go() -> None:
        session = await _talk(register, "Okay.")
        await session.generate_reply(instructions=register.quiet())
        await asyncio.sleep(0.2)
        await session.aclose()

    _run(go())
    assert [(r.moment, r.reason) for r in register.replies] == [
        ("", ""),
        ("quiet", "silence"),
    ]


# Handoff, the front door and its limits.


def test_a_handoff_keeps_one_calls_register() -> None:
    class Billing(Agent):
        def __init__(self) -> None:
            super().__init__(instructions="You handle bills.")

    class Desk(Agent):
        def __init__(self) -> None:
            super().__init__(instructions="You are the front desk.")

        @function_tool()
        async def to_billing(self) -> Agent:
            """Hand the caller to billing."""
            return Billing()

    model = ScriptedLLM(
        [FunctionToolCall(name="to_billing", arguments="{}", call_id="c1")],
        ["Billing here."],
        ["I hear you."],
    )
    register = Register(model, caller="returning")

    async def go() -> None:
        session = await _talk(
            register, "My bill please.", "This is ridiculous.", agent=Desk()
        )
        await session.aclose()

    _run(go())
    assert "You handle bills." in (model.seen[-1].messages()[0].text_content or "")
    assert _noted(model.seen[-1])
    assert all(r.caller == "returning" for r in register.replies)
    assert register.replies[-1].moment == "upset"


def test_a_model_string_alone_uses_livekit_inference_and_the_starter_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from livekit.agents import inference

    monkeypatch.setenv("LIVEKIT_API_KEY", "test-key-that-is-long-enough-for-jwt")
    monkeypatch.setenv(
        "LIVEKIT_API_SECRET", "test-secret-that-is-long-enough-for-jwt-signing"
    )
    register = Register("openai/gpt-4.1-mini")
    assert isinstance(register.wrapped, inference.LLM)
    assert register.model == "openai/gpt-4.1-mini"
    assert "Say who you are and what you can help with." in register.instructions()
    assert set(m.id for m in register.call.rules.moments) == {
        "upset",
        "confused",
        "hurry",
        "quiet",
        "hard_news",
        "wants_person",
    }


def test_a_speech_to_speech_model_is_refused_with_the_way_out() -> None:
    from livekit.plugins import openai

    with pytest.raises(TypeError, match=r"STT, LLM and TTS pipeline.*written_rules"):
        Register(openai.realtime.RealtimeModel(api_key="test"))  # type: ignore[arg-type]
    text = written_rules(topics=TOPICS)
    assert "<register" not in text
    assert "When the caller is upset, speak this way:" in text


def test_the_steps_work_without_register() -> None:
    call = RegisterCall(
        Rules.build(
            caller="returning", channel="phone", channels={"phone": "Short sentences."}
        )
    )

    async def go() -> tuple[llm.ChatContext, Any]:
        ctx = llm.ChatContext()
        ctx.add_message(role="system", content="You are Kai.")
        ctx.add_message(role="user", content="I'm in a hurry.")
        return await call.prepare(ctx)

    ctx, turn = _run(go())
    first = _system(ctx)
    assert first[0] == "You are Kai." and "This call comes in by phone" in first[1]
    assert turn.moment == "hurry" and call.questions()
    assert "With this caller: Greet them as someone you know." in call.delivery()


# Found on a real call: the model dropped the word "register" from its markers.


@pytest.mark.parametrize(
    "parts",
    [
        ['<moment="hard_news" topic="billing"/>', "We can refund one charge."],
        ['<topic="billing"/>We can', " refund one charge."],
        ["<top", 'ic="billing"', " />We can refund one charge."],
        ["We can refund one charge.", ' <topic="billing"/>'],
    ],
)
def test_a_marker_without_its_name_is_never_spoken_and_still_read(
    parts: list[str],
) -> None:
    register = Register(ScriptedLLM(parts), topics=TOPICS)

    async def go() -> None:
        session = await _talk(register, "Can I get a refund?")
        await session.aclose()

    _run(go())
    reply = register.replies[0]
    assert reply.text.strip() == "We can refund one charge."
    assert reply.topic == "billing"
    if "hard_news" in parts[0]:
        assert (reply.moment, reply.reason) == ("hard_news", "marker")


def test_a_lone_angle_bracket_is_still_spoken() -> None:
    register = Register(ScriptedLLM(["Two <", " three."]), topics=TOPICS)

    async def go() -> None:
        session = await _talk(register, "Is two less than three?")
        await session.aclose()

    _run(go())
    assert register.replies[0].text == "Two < three."


# Acting on a moment.


def test_on_moment_runs_once_per_caller_message_even_when_generated_twice() -> None:
    model = ScriptedLLM(
        [FunctionToolCall(name="look_up", arguments="{}", call_id="c1")],
        ["It shipped yesterday."],
        ["Sure."],
        ["Of course."],
    )
    register = Register(model)
    told: list[tuple[str, str]] = []

    async def note(turn: Turn) -> None:
        told.append((turn.moment, turn.reason))

    register.on_moment("upset", note)
    register.on_moment("wants_person", lambda turn: told.append((turn.moment, "sync")))

    async def go() -> None:
        session = await _talk(
            register,
            "This is unacceptable, where is my order?",
            "Thank you, that helps.",
            "Can I talk to a real person?",
        )
        await session.aclose()

    _run(go())
    assert told == [("upset", "words"), ("wants_person", "sync")]


def test_on_moment_ignores_a_guess_that_never_joins_the_conversation() -> None:
    register = Register(ScriptedLLM(["Okay."], ["Okay."]))
    told: list[str] = []
    register.on_moment("upset", lambda turn: told.append(turn.message_id))

    async def go() -> None:
        session = await _talk(register)
        # A preemptive generation the session drops.
        ctx = llm.ChatContext()
        ctx.add_message(role="user", content="This is unacceptable.")
        async with register.chat(chat_ctx=ctx) as stream:
            async for _ in stream:
                pass
        await session.run(user_input="Yes, Tuesday works.")
        await session.aclose()

    _run(go())
    assert told == []


def test_on_moment_hears_a_moment_the_decision_model_reads() -> None:
    model = Recorded({"moment_wants_person": 0.9}, wait=0.05)
    register = Register(ScriptedLLM(["Okay."]), decision_model=model)
    told: list[str] = []
    register.on_moment("wants_person", lambda turn: told.append(turn.reason))

    async def go() -> None:
        session = await _talk(register, "Is anyone there with you?")
        await session.aclose()

    _run(go())
    assert told == ["model"]


def test_on_moment_can_hand_over_to_an_agent_that_awaits_a_task() -> None:
    done: list[str] = []

    class Message(AgentTask[str]):
        def __init__(self) -> None:
            super().__init__(instructions="Take a message.")

        async def on_enter(self) -> None:
            self.complete("John Doe: a refund")

    class Desk(Agent):
        def __init__(self) -> None:
            super().__init__(instructions="You are the team desk.")

        async def on_enter(self) -> None:
            done.append(await Message())

    register = Register(ScriptedLLM(["I will pass you on."], ["Anything else?"]))

    async def go() -> list[str]:
        session = await _talk(register)
        register.on_moment("wants_person", lambda turn: session.update_agent(Desk()))
        await session.run(user_input="Let me talk to a human.")
        for _ in range(100):
            if done and isinstance(session.current_agent, Desk):
                break
            await asyncio.sleep(0.02)
        await session.run(user_input="Thanks.")
        await session.aclose()
        return [m.text_content or "" for m in session.history.messages()]

    said = _run(go())
    assert done == ["John Doe: a refund"]
    assert "I will pass you on." in said and "Anything else?" in said


def test_a_failing_callback_is_logged_and_the_call_goes_on(caplog) -> None:
    register = Register(ScriptedLLM(["Okay."]))

    async def broken(turn: Turn) -> None:
        raise RuntimeError("the desk is closed")

    register.on_moment("upset", broken)

    async def go() -> None:
        session = await _talk(register, "This is unacceptable.")
        await session.aclose()

    _run(go())
    assert register.replies[0].text == "Okay."
    assert "the upset callback failed" in caplog.text


def test_on_moment_names_the_moments_it_knows() -> None:
    register = Register(ScriptedLLM(), moments={"upset": UPSET})
    with pytest.raises(ValueError, match=r"'wants_person'; this register has upset"):
        register.on_moment("wants_person", print)
    with pytest.raises(ValueError, match="read it from replies"):
        register.on_moment("hard_news", print)
