"""MemantoAgent on a call: it loads the caller's notes once at the start, so a
turn adds no wait, saves no raw turn, and has Memanto read the call at the end,
told what the caller already has."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("livekit.agents")

from livekit.agents import llm

from shipvoice.memory.memanto.agent import MemantoAgent
from tests.memory.memanto.test_memanto import KAI, A, memory, tag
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
    """One caller turn; returns the notes the reply's llm_node adds."""
    ctx = llm.ChatContext()
    message = llm.ChatMessage(role="user", content=[text])
    await agent.on_user_turn_completed(ctx.copy(), message)
    ctx.items.append(message)
    built = await agent._with_notes(ctx)
    return [m for m in built.items if m not in ctx.items]


def a_known_caller(service: Service) -> None:
    service.on(
        "POST", f"{A}/recall/recent", {"memories": [memory("m-2", "Has a dog", KAI)]}
    )
    service.on(
        "POST",
        f"{A}/recall",
        {
            "memories": [
                memory("m-1", "Prefers email", KAI),
                memory("m-2", "Has a dog", KAI),
            ]
        },
    )


def test_notes_load_once_at_the_start_and_every_turn_reuses_them(
    monkeypatch, service: Service
):
    a_known_caller(service)
    agent = agent_on(monkeypatch, service)

    async def call():
        await agent.on_enter()
        first = await turn(agent, "My dog Rex needs a groom")
        second = await turn(agent, "Friday works")
        return first, second

    (first,), (second,) = asyncio.run(call())

    assert "- [fact] Prefers email" in first.text_content
    assert first.text_content.count("Has a dog") == 1  # both lookups, kept once
    assert second.text_content == first.text_content
    assert len(service.made("POST", f"{A}/recall")) == 1
    assert len(service.made("POST", f"{A}/recall/recent")) == 1
    (start,) = service.made("POST", f"{A}/recall")
    assert start.body["tags"] == [tag(KAI)] and "profile" in start.body["query"]


def test_per_turn_search_adds_what_the_start_did_not_have(
    monkeypatch, service: Service
):
    a_known_caller(service)
    agent = agent_on(monkeypatch, service, memory_per_turn=True)

    async def call():
        await agent.on_enter()
        return await turn(agent, "What do you know about me?")

    (note,) = asyncio.run(call())
    assert note.text_content.count("Prefers email") == 1
    assert len(service.made("POST", f"{A}/recall")) == 2  # start, then the turn


def test_the_call_end_extracts_once_told_what_the_caller_has(
    monkeypatch, service: Service
):
    a_known_caller(service)
    service.on(
        "POST",
        f"{A}/remember/extract",
        {"candidates": [{"type": "fact", "content": "Has a dog named Rex."}]},
    )
    service.on("POST", f"{A}/batch-remember", {"successful": 1})
    agent = agent_on(monkeypatch, service)

    async def call():
        await agent.on_enter()
        await turn(agent, "My dog Rex needs a groom")
        await agent._reply(agent.memory_user(), "Sure, Friday at ten?")
        await agent.on_exit()
        await agent.on_exit()

    asyncio.run(call())

    assert service.made("POST", f"{A}/remember") == []  # no turn saved raw
    (extract,) = service.made("POST", f"{A}/remember/extract")
    said = extract.body["messages"]
    assert said[1] == {"role": "user", "content": "My dog Rex needs a groom"}
    assert "- Prefers email" in said[-1]["content"]
    (batch,) = service.made("POST", f"{A}/batch-remember")
    tags = batch.body["memories"][0]["tags"]
    assert tags[:3] == [tag(KAI), "shipvoice", f"call-{agent.call_id}"]


def test_a_withheld_number_reads_and_keeps_nothing(monkeypatch, service: Service):
    agent = agent_on(monkeypatch, service, caller="anonymous")

    async def call():
        await agent.on_enter()
        notes = await turn(agent, "Remember me, my name is Kai")
        await agent.on_exit()
        return notes

    assert asyncio.run(call()) == []
    assert service.calls == []


def test_a_call_with_next_to_nothing_said_keeps_nothing(monkeypatch, service: Service):
    a_known_caller(service)
    agent = agent_on(monkeypatch, service)

    async def call():
        await agent.on_enter()
        await turn(agent, "ok bye")
        await agent.on_exit()

    asyncio.run(call())
    assert service.made("POST", f"{A}/remember/extract") == []


def test_a_long_call_sends_its_last_turns_where_the_agreements_are(
    monkeypatch, service: Service
):
    import shipvoice.memory.memanto.agent as ma

    a_known_caller(service)
    service.on("POST", f"{A}/remember/extract", {"candidates": []})
    monkeypatch.setattr(ma, "TURNS", 4)
    agent = agent_on(monkeypatch, service)

    async def call():
        await agent.on_enter()
        for i in range(6):
            await turn(agent, f"Turn number {i} of a long call")
        await agent.on_exit()

    asyncio.run(call())
    (extract,) = service.made("POST", f"{A}/remember/extract")
    said = [m["content"] for m in extract.body["messages"] if m["role"] == "user"]
    assert said == [f"Turn number {i} of a long call" for i in (2, 3, 4, 5)]
