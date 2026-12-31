"""MemantoAgent in a turn: it recalls the caller's memories before the reply,
saves no raw turn, and has Memanto read the call when it ends."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("livekit.agents")

from livekit.agents import llm

from shipvoice.memory.memanto import AGENT, caller_tag
from shipvoice.memory.memanto.agent import MemantoAgent
from tests.memory.memanto.test_memanto import KAI, A, memory
from tests.plugins.service import Service


def agent_on(monkeypatch, service: Service, caller="+1 416 555 0142", **kw):
    agent = MemantoAgent(
        instructions="Take bookings.",
        memory_key="mk_test",
        memory_url=service.url,
        **kw,
    )
    monkeypatch.setattr(agent, "caller", lambda: caller)
    return agent


async def turn(agent, text):
    ctx = llm.ChatContext()
    await agent.on_user_turn_completed(
        ctx, llm.ChatMessage(role="user", content=[text])
    )
    return list(ctx.messages())


def test_the_agent_recalls_before_the_reply_and_learns_when_the_call_ends(
    monkeypatch, service: Service
):
    service.on("GET", A, {"agent_id": AGENT})
    service.on(
        "POST", f"{A}/recall", {"memories": [memory("m-1", "Prefers email", KAI)]}
    )
    service.on(
        "POST",
        f"{A}/remember/extract",
        {"candidates": [{"type": "fact", "content": "Has a dog named Rex."}]},
    )
    service.on("POST", f"{A}/batch-remember", {"successful": 1})
    agent = agent_on(monkeypatch, service)

    async def call():
        notes = await turn(agent, "My dog Rex needs a groom")
        await agent._reply(agent.memory_user(), "Sure, Friday at ten?")
        await agent.on_exit()
        return notes

    (note,) = asyncio.run(call())

    assert "- Prefers email" in note.text_content
    assert service.made("POST", f"{A}/remember") == []  # no turn saved raw
    (extract,) = service.made("POST", f"{A}/remember/extract")
    assert extract.body["messages"][0] == {
        "role": "user",
        "content": "My dog Rex needs a groom",
    }
    (batch,) = service.made("POST", f"{A}/batch-remember")
    assert batch.body["memories"][0]["tags"] == [caller_tag(KAI)]


def test_a_withheld_number_reads_and_keeps_nothing(monkeypatch, service: Service):
    agent = agent_on(monkeypatch, service, caller="anonymous")

    async def call():
        notes = await turn(agent, "Remember me")
        await agent.on_exit()
        return notes

    assert asyncio.run(call()) == []
    assert service.calls == []


def test_a_call_with_nothing_said_keeps_nothing(monkeypatch, service: Service):
    agent = agent_on(monkeypatch, service)
    asyncio.run(agent.on_exit())
    assert service.calls == []
