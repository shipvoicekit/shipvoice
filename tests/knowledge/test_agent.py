"""KnowledgeAgent: passages reach the model inside llm_node, never the saved
chat, and a slow or failing database never breaks the reply."""

from __future__ import annotations

import asyncio
import logging

import pytest

pytest.importorskip("livekit.agents")

from livekit.agents import Agent, llm

from shipvoice.knowledge import Knowledge
from shipvoice.knowledge.agent import SEARCH_FAILED, KnowledgeAgent
from tests.knowledge.test_knowledge import HOURS, PRICES, Pages, kb


def synced(pages=None, **kw) -> Knowledge:
    k = kb(pages or Pages({"h": ("1", HOURS), "p": ("1", PRICES)}), **kw)
    asyncio.run(k.sync())
    return k


def chat(*turns: tuple[str, str]) -> llm.ChatContext:
    ctx = llm.ChatContext()
    for role, text in turns:
        ctx.add_message(role=role, content=text)
    return ctx


def seen_by_model(monkeypatch, agent: KnowledgeAgent, ctx: llm.ChatContext):
    """Run the agent's llm_node with the default node replaced, and return the
    chat the model got and what it yielded."""
    got: list[llm.ChatContext] = []

    async def model(self, chat_ctx, tools, model_settings):
        got.append(chat_ctx)
        yield "Sure."

    monkeypatch.setattr(Agent, "llm_node", model)

    async def run():
        return [c async for c in agent.llm_node(ctx, [], None)]

    out = asyncio.run(run())
    return got[0], out


def texts(ctx: llm.ChatContext) -> list[tuple[str, str]]:
    return [(m.role, m.text_content or "") for m in ctx.messages()]


def test_passages_go_right_after_the_callers_words_in_a_copy(monkeypatch):
    agent = KnowledgeAgent(instructions="Help.", knowledge=synced())
    ctx = chat(("assistant", "Hello."), ("user", "When do you open?"))

    model_ctx, out = seen_by_model(monkeypatch, agent, ctx)

    roles = texts(model_ctx)
    assert out == ["Sure."]
    assert [r for r, _ in roles] == ["assistant", "user", "assistant"]
    assert "Reference material from pages" in roles[2][1]
    assert "We open at nine" in roles[2][1]
    assert len(ctx.items) == 2  # the saved chat is untouched


def test_after_a_tool_call_the_same_turn_reuses_the_search(monkeypatch):
    k = synced()
    searches: list[str] = []
    real = k.search

    async def counted(query, limit=None):
        searches.append(query)
        return await real(query, limit)

    monkeypatch.setattr(k, "search", counted)
    agent = KnowledgeAgent(instructions="Help.", knowledge=k)
    ctx = chat(("user", "When do you open?"))
    seen_by_model(monkeypatch, agent, ctx)
    ctx.add_message(role="assistant", content="Let me check.")

    model_ctx, _ = seen_by_model(monkeypatch, agent, ctx)

    assert searches == ["When do you open?"]
    assert [r for r, _ in texts(model_ctx)] == ["user", "assistant", "assistant"]


def test_no_caller_words_means_no_search(monkeypatch):
    agent = KnowledgeAgent(instructions="Help.", knowledge=synced())
    ctx = chat(("assistant", "Hello, how can I help?"))

    model_ctx, _ = seen_by_model(monkeypatch, agent, ctx)

    assert model_ctx is ctx


def test_a_slow_database_is_left_out_of_the_reply(monkeypatch, caplog):
    k = synced()

    async def slow(query, limit=None):
        await asyncio.sleep(1)
        return []

    monkeypatch.setattr(k, "search", slow)
    agent = KnowledgeAgent(instructions="Help.", knowledge=k, knowledge_wait=0.05)

    with caplog.at_level(logging.WARNING, "shipvoice.knowledge"):
        model_ctx, out = seen_by_model(monkeypatch, agent, chat(("user", "Hours?")))

    assert out == ["Sure."]
    _, note = texts(model_ctx)[-1]
    assert note == SEARCH_FAILED  # told, so it does not answer from nothing
    assert "took over" in caplog.text


def test_a_failing_database_never_breaks_the_reply_or_logs_the_callers_words(
    monkeypatch, caplog
):
    k = synced()

    async def broken(query, limit=None):
        raise ConnectionError("down")

    monkeypatch.setattr(k, "search", broken)
    agent = KnowledgeAgent(instructions="Help.", knowledge=k)

    with caplog.at_level(logging.WARNING, "shipvoice.knowledge"):
        model_ctx, out = seen_by_model(
            monkeypatch, agent, chat(("user", "My secret plan"))
        )

    assert out == ["Sure."]
    assert texts(model_ctx)[-1] == ("assistant", SEARCH_FAILED)
    assert "ConnectionError" in caplog.text and "secret" not in caplog.text


def test_a_failed_search_is_tried_again_on_the_next_reply(monkeypatch):
    k = synced()
    real = k.search
    tries: list[str] = []

    async def flaky(query, limit=None):
        tries.append(query)
        if len(tries) == 1:
            raise ConnectionError("down")
        return await real(query, limit)

    monkeypatch.setattr(k, "search", flaky)
    agent = KnowledgeAgent(instructions="Help.", knowledge=k)
    ctx = chat(("user", "When do you open?"))
    seen_by_model(monkeypatch, agent, ctx)

    model_ctx, _ = seen_by_model(monkeypatch, agent, ctx)

    assert len(tries) == 2 and "We open at nine" in texts(model_ctx)[-1][1]


def test_a_load_still_running_does_not_hold_the_first_reply(monkeypatch, caplog):
    import shipvoice.knowledge.agent as ka

    k = synced()

    async def endless():
        await asyncio.sleep(10)

    monkeypatch.setattr(k, "load", endless)
    monkeypatch.setattr(ka, "LOAD_WAIT", 0.05)
    agent = KnowledgeAgent(instructions="Help.", knowledge=k)
    monkeypatch.setattr(Agent, "on_enter", lambda self: asyncio.sleep(0))
    got: list[llm.ChatContext] = []

    async def model(self, chat_ctx, tools, model_settings):
        got.append(chat_ctx)
        yield "Sure."

    monkeypatch.setattr(Agent, "llm_node", model)

    async def run():
        await agent.on_enter()
        out = [c async for c in agent.llm_node(chat(("user", "Hours?")), [], None)]
        for task in agent._loading.values():
            task.cancel()
        return out

    with caplog.at_level(logging.WARNING, "shipvoice.knowledge"):
        assert asyncio.run(run()) == ["Sure."]
    assert texts(got[0])[-1] == ("assistant", SEARCH_FAILED)
    assert "still loading" in caplog.text


def test_the_index_loads_when_the_call_starts_and_that_wait_is_not_the_search_wait(
    monkeypatch,
):
    k = synced()
    loads: list[str] = []

    async def slow_load():
        await asyncio.sleep(0.2)
        loads.append("done")

    monkeypatch.setattr(k, "load", slow_load)
    agent = KnowledgeAgent(instructions="Help.", knowledge=k, knowledge_wait=0.05)
    got: list[llm.ChatContext] = []

    async def model(self, chat_ctx, tools, model_settings):
        got.append(chat_ctx)
        yield "Sure."

    monkeypatch.setattr(Agent, "llm_node", model)
    monkeypatch.setattr(Agent, "on_enter", lambda self: asyncio.sleep(0))

    async def run():
        await agent.on_enter()
        return [
            c
            async for c in agent.llm_node(chat(("user", "When do you open?")), [], None)
        ]

    asyncio.run(run())

    assert loads == ["done"]
    assert "We open at nine" in texts(got[0])[-1][1]


def test_a_load_that_fails_still_lets_the_search_run(monkeypatch, caplog):
    k = synced()

    async def broken():
        raise ConnectionError("down")

    monkeypatch.setattr(k, "load", broken)
    agent = KnowledgeAgent(instructions="Help.", knowledge=k)
    monkeypatch.setattr(Agent, "on_enter", lambda self: asyncio.sleep(0))
    got: list[llm.ChatContext] = []

    async def model(self, chat_ctx, tools, model_settings):
        got.append(chat_ctx)
        yield "Sure."

    monkeypatch.setattr(Agent, "llm_node", model)

    async def run():
        await agent.on_enter()
        return [
            c
            async for c in agent.llm_node(chat(("user", "When do you open?")), [], None)
        ]

    with caplog.at_level(logging.WARNING, "shipvoice.knowledge"):
        asyncio.run(run())

    assert "did not load ahead" in caplog.text
    assert "We open at nine" in texts(got[0])[-1][1]


def test_two_knowledges_are_searched_together(monkeypatch):
    hours = synced(Pages({"h": ("1", HOURS)}))
    prices = synced(Pages({"p": ("1", PRICES)}, key="prices"))
    prices.source.name = "prices"
    agent = KnowledgeAgent(instructions="Help.", knowledge=[hours, prices])

    model_ctx, _ = seen_by_model(
        monkeypatch,
        agent,
        chat(("user", "When do you open and what does a cleaning cost?")),
    )

    added = texts(model_ctx)[1][1]
    assert "from pages" in added and "from prices" in added


def test_the_search_tool_is_added_only_when_asked():
    k = synced()

    plain = KnowledgeAgent(instructions="Help.", knowledge=k)
    both = KnowledgeAgent(instructions="Help.", knowledge=k, knowledge_tool=True)

    assert plain.tools == []
    assert [t.info.name for t in both.tools] == ["search_pages"]


def test_no_knowledge_is_refused():
    with pytest.raises(ValueError, match="at least one"):
        KnowledgeAgent(instructions="Help.", knowledge=[])


def test_in_a_real_session_the_model_sees_the_passages_and_the_history_does_not():
    from livekit.agents import AgentSession
    from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS

    seen: list[list[tuple[str, str]]] = []

    class Stream(llm.LLMStream):
        async def _run(self) -> None:
            seen.append(texts(self._chat_ctx))
            self._event_ch.send_nowait(
                llm.ChatChunk(
                    id="1",
                    delta=llm.ChoiceDelta(role="assistant", content="At nine."),
                )
            )

    class Model(llm.LLM):
        def chat(
            self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, **_
        ):
            return Stream(
                self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options
            )

    agent = KnowledgeAgent(instructions="Help.", knowledge=synced())

    async def run():
        async with AgentSession(llm=Model()) as session:
            await session.start(agent)
            await session.run(user_input="When do you open?")
            return texts(session.history)

    history = asyncio.run(run())

    assert [r for r, _ in seen[-1]] == ["system", "user", "assistant"]
    assert "We open at nine" in seen[-1][2][1]
    assert history == [("user", "When do you open?"), ("assistant", "At nine.")]
