"""The LiveKit hook on a real ChatContext, with stand-ins for the job and the redactor."""

from __future__ import annotations

import asyncio
import pickle
from types import SimpleNamespace

import pytest

from shipvoice.redact import Redacted, Redactor, Turn
from shipvoice.redact.livekit import redacted, turns

llm = pytest.importorskip("livekit.agents.llm")


def history():
    chat = llm.ChatContext.empty()
    chat.add_message(role="system", content="You are a receptionist.")
    chat.add_message(role="assistant", content="Hi, how can I help?")
    chat.add_message(role="user", content="My SIN is 046 454 286")
    chat.add_message(role="user", content="   ")
    chat.insert(llm.FunctionCall(call_id="1", name="lookup", arguments="{}"))
    chat.add_message(role="user", content="Thanks")
    return chat


class Masks(Redactor):
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.names: list[str] = []

    async def redact(self, turns, *, names=()):
        if self.fail:
            raise ValueError("caller said 046 454 286")
        self.names = list(names)
        return Redacted(turns=[Turn(t.speaker, "[MASKED]") for t in turns])


def job(chat=None):
    report = SimpleNamespace(chat_history=chat if chat is not None else history())
    return SimpleNamespace(caller=[], make_session_report=lambda: report)


def test_only_spoken_caller_and_agent_turns_are_kept():
    assert turns(history()) == [
        Turn("agent", "Hi, how can I help?"),
        Turn("caller", "My SIN is 046 454 286"),
        Turn("caller", "Thanks"),
    ]


def test_the_masked_transcript_is_saved_when_the_session_ends():
    ctx, saved, redactor = job(), [], Masks()

    async def save(c, done):
        saved.append((c, done))

    end = redacted(save, redactor=redactor, names=lambda c: c.caller)
    ctx.caller.append("John Doe")  # learned during the call
    asyncio.run(end(ctx))
    ((c, done),) = saved
    assert c is ctx
    assert [t.text for t in done.turns] == ["[MASKED]"] * 3
    assert redactor.names == ["John Doe"]


def test_a_failure_saves_nothing_and_shows_no_text(caplog):
    ctx, saved, failed = job(), [], []

    async def save(c, done):
        saved.append(done)

    async def on_failure(c, kind):
        failed.append(kind)

    asyncio.run(redacted(save, redactor=Masks(fail=True), on_failure=on_failure)(ctx))
    assert saved == []
    assert failed == ["ValueError"]
    assert "redaction failed (ValueError)" in caplog.text
    assert "046" not in caplog.text


def test_a_failing_names_function_is_a_failure_too():
    failed = []

    async def save(c, done):
        raise AssertionError("must not save")

    async def on_failure(c, kind):
        failed.append(kind)

    def names(c):
        raise KeyError("crm")

    asyncio.run(
        redacted(save, redactor=Masks(), names=names, on_failure=on_failure)(job())
    )
    assert failed == ["KeyError"]


def test_the_real_redactor_masks_a_livekit_history():
    pytest.importorskip("wasmtime")
    saved = []

    async def save(c, done):
        saved.append(done)

    asyncio.run(redacted(save)(job()))
    ((done,),) = [saved]
    assert done.turns[1] == Turn("caller", "My SIN is [SIN]")
    assert done.counts == {"SIN": 1}


def test_names_as_a_string_or_a_generator_work_for_every_call():
    seen = []

    class Records(Masks):
        async def redact(self, turns, *, names=()):
            seen.append(list(names))
            return await super().redact(turns, names=names)

    async def save(c, done):
        pass

    once = redacted(save, redactor=Records(), names=(n for n in ["John Doe"]))
    asyncio.run(once(job()))
    asyncio.run(once(job()))
    asyncio.run(redacted(save, redactor=Records(), names="John Doe")(job()))
    assert seen == [["John Doe"]] * 3


kept: list[str] = []


async def keep(ctx, done):  # module level, as LiveKit pickles it
    kept.append(done.text())


async def failed(ctx, kind):
    kept.append(kind)


def caller_names(ctx):
    return ctx.caller


def test_the_hook_reaches_the_jobs_process():
    """LiveKit pickles on_session_end to start each job process. If it cannot,
    no job process starts and the worker takes no calls."""
    for names in (["John Doe"], caller_names):
        end = redacted(keep, redactor=Masks(), names=names, on_failure=failed)
        asyncio.run(pickle.loads(pickle.dumps(end))(job()))
        assert "[MASKED]" in kept.pop()


def test_the_hook_with_the_local_redactor_pickles():
    pytest.importorskip("wasmtime")
    from shipvoice.redact.local import LocalRedactor

    end = redacted(keep, redactor=LocalRedactor(tags=True), names="John Doe")
    asyncio.run(pickle.loads(pickle.dumps(end))(job()))
    assert '<redaction type="' in kept.pop()
