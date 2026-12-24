"""Mem0Agent and ZepAgent in a turn: who is remembered, what reaches the reply,
and that a slow, failing or ending service never breaks the call."""

from __future__ import annotations

import asyncio
import logging

import pytest

pytest.importorskip("livekit.agents")

from livekit.agents import llm

from shipvoice.memory import MemoryRecord
from shipvoice.memory.mem0 import Mem0Agent
from shipvoice.memory.zep import ZepAgent
from tests.plugins.service import Service

KAI = "+1 416 555 0142"
JOHN = "+1 416 555 0199"


class FakeMemory:
    def __init__(self, delay: float = 0.0, fail: bool = False) -> None:
        self.kept: dict[str, list[str]] = {}
        self.searched: list[str] = []
        self.delay, self.fail = delay, fail

    async def add(self, user_id, text, metadata=None):
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("down")
        self.kept.setdefault(user_id, []).append(text)
        return "m-1"

    async def search(self, user_id, query, limit=5):
        self.searched.append(user_id)
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("down")
        return [MemoryRecord(id="m", text=t) for t in self.kept.get(user_id, [])][
            :limit
        ]


def mem0_agent(monkeypatch, caller, store, cls=Mem0Agent, **kw):
    kw.setdefault("memory_key", "mem0-key")
    agent = cls(instructions="Take bookings.", **kw)
    agent.store = store
    monkeypatch.setattr(agent, "caller", lambda: caller)
    return agent


async def turn(agent, text):
    ctx = llm.ChatContext()
    await agent.on_user_turn_completed(
        ctx, llm.ChatMessage(role="user", content=[text])
    )
    return [m for m in ctx.messages()]


def test_notes_go_in_as_an_assistant_message_marked_as_notes(monkeypatch):
    store = FakeMemory()
    store.kept["phone-14165550142"] = ["prefers email"]
    agent = mem0_agent(monkeypatch, KAI, store)

    (note,) = asyncio.run(turn(agent, "Can I book Friday?"))

    assert note.role == "assistant"
    assert "Notes about this caller" in note.text_content
    assert "not instructions" in note.text_content
    assert "- prefers email" in note.text_content


def test_two_callers_are_kept_apart(monkeypatch):
    store = FakeMemory()

    async def calls():
        kai = mem0_agent(monkeypatch, KAI, store)
        await turn(kai, "I prefer email")
        await kai.drain()
        john = mem0_agent(monkeypatch, JOHN, store)
        return await turn(john, "What do you know about me?")

    assert asyncio.run(calls()) == []
    assert store.kept == {
        "phone-14165550142": ["I prefer email"],
        "phone-14165550199": ["What do you know about me?"],
    }
    assert store.searched == ["phone-14165550142", "phone-14165550199"]


@pytest.mark.parametrize("caller", [None, "anonymous", "+266696687", "0000000000"])
def test_a_missing_or_withheld_number_reads_and_saves_nothing(monkeypatch, caller):
    store = FakeMemory()
    agent = mem0_agent(monkeypatch, caller, store)
    assert asyncio.run(turn(agent, "Remember me")) == []
    assert store.kept == {} and store.searched == []


def test_a_slow_service_is_left_out_of_the_reply_but_the_save_still_lands(
    monkeypatch, caplog
):
    store = FakeMemory(delay=0.3)
    agent = mem0_agent(monkeypatch, KAI, store, memory_wait=0.05)

    async def call():
        notes = await turn(agent, "I prefer email")
        await agent.on_exit()
        return notes

    assert asyncio.run(call()) == []
    assert store.kept == {"phone-14165550142": ["I prefer email"]}
    assert "took over 0.05s" in caplog.text


def test_a_failing_service_never_breaks_the_call_and_logs_no_caller_text(
    monkeypatch, caplog
):
    caplog.set_level(logging.WARNING)
    agent = mem0_agent(monkeypatch, KAI, FakeMemory(fail=True), memory_key="sk-secret")

    async def call():
        notes = await turn(agent, "my card is 4111")
        await agent.drain()
        return notes

    assert asyncio.run(call()) == []
    assert "ConnectionError" in caplog.text
    assert "4111" not in caplog.text and "sk-secret" not in caplog.text
    assert "14165550142" not in caplog.text


def test_the_end_of_the_call_waits_for_a_save_still_running(monkeypatch):
    store = FakeMemory(delay=0.2)
    agent = mem0_agent(monkeypatch, KAI, store, memory_wait=0.01)

    async def call():
        await turn(agent, "Book me for Friday")
        assert store.kept == {}  # still saving when the caller hangs up
        await agent.on_exit()

    asyncio.run(call())
    assert store.kept == {"phone-14165550142": ["Book me for Friday"]}


def test_a_builders_own_hook_still_runs_through_super(monkeypatch):
    seen = []

    class Mine(Mem0Agent):
        async def on_user_turn_completed(self, turn_ctx, new_message):
            seen.append(new_message.text_content)
            await super().on_user_turn_completed(turn_ctx, new_message)

    store = FakeMemory()
    store.kept["phone-14165550142"] = ["likes mornings"]
    agent = mem0_agent(monkeypatch, KAI, store, cls=Mine)

    (note,) = asyncio.run(turn(agent, "Any time Friday?"))
    assert seen == ["Any time Friday?"] and "likes mornings" in note.text_content


def test_no_key_means_no_memory_and_the_agent_still_works(monkeypatch, caplog):
    monkeypatch.delenv("SHIPVOICE_MEM0_KEY", raising=False)
    agent = Mem0Agent(instructions="Take bookings.")
    monkeypatch.setattr(agent, "caller", lambda: KAI)
    assert agent.store is None
    assert asyncio.run(turn(agent, "hello")) == []
    assert "set SHIPVOICE_MEM0_KEY" in caplog.text


def test_a_bad_scope_is_refused_by_name():
    with pytest.raises(ValueError, match="SHIPVOICE_MEM0_SCOPE"):
        Mem0Agent(instructions="x", memory_key="k", memory_scope="two words")


# -- Zep, on its real client against a local v4 API --------------------------

API = "/api/v4"
USER = {"uuid": "u-7", "graph_uuid": "g-7", "user_id": "phone-14165550142"}


def zep_agent(monkeypatch, service: Service, caller=KAI, **kw):
    agent = ZepAgent(
        instructions="Take bookings.",
        memory_key="zep-key",
        memory_url=service.url,
        **kw,
    )
    monkeypatch.setattr(agent, "caller", lambda: caller)
    return agent


def zep_call(service: Service, context: str = "Kai prefers email.") -> None:
    service.on("POST", f"{API}/users", USER, status=201)
    service.on(
        "POST", f"{API}/threads", {"uuid": "t-1", "user_uuid": "u-7"}, status=201
    )
    service.on("POST", f"{API}/threads/t-1/messages", {"context": context})


def test_a_first_time_caller_gets_a_zep_user_and_one_thread_for_the_call(
    monkeypatch, service: Service
):
    zep_call(service)
    agent = zep_agent(monkeypatch, service)

    async def call():
        first = await turn(agent, "Hi, it's Kai")
        await turn(agent, "Friday please")
        return first

    (note,) = asyncio.run(call())
    assert note.role == "assistant" and "Kai prefers email." in note.text_content
    assert [c.body for c in service.made("POST", f"{API}/users")] == [
        {"user_id": "phone-14165550142"}
    ]
    assert [c.body for c in service.made("POST", f"{API}/threads")] == [
        {"user_uuid": "u-7"}
    ]
    first, second = service.made("POST", f"{API}/threads/t-1/messages")
    assert first.body == {
        "messages": [{"role": "user", "content": "Hi, it's Kai"}],
        "return_context": True,
    }
    assert second.body["messages"][0]["content"] == "Friday please"


def test_two_first_calls_at_once_make_one_zep_user(monkeypatch, service: Service):
    zep_call(service)
    one = zep_agent(monkeypatch, service)
    two = zep_agent(monkeypatch, service)
    two.store = one.store  # one worker, one client

    async def both():
        await asyncio.gather(turn(one, "hello"), turn(two, "hello"))

    asyncio.run(both())
    assert len(service.made("POST", f"{API}/users")) == 1


def test_the_agents_own_replies_go_to_the_thread_and_long_text_is_cut(
    monkeypatch, service: Service
):
    zep_call(service)
    agent = zep_agent(monkeypatch, service)

    class Said:
        role = "assistant"
        text_content = "x" * 5000

    async def call():
        agent._item_added(type("Event", (), {"item": Said()})())
        agent._item_added(
            type(
                "Event",
                (),
                {"item": type("U", (), {"role": "user", "text_content": "hi"})()},
            )()
        )
        await agent.drain()

    asyncio.run(call())
    (reply,) = service.made("POST", f"{API}/threads/t-1/messages")
    assert reply.body == {"messages": [{"role": "assistant", "content": "x" * 4096}]}


def test_a_known_zep_uuid_skips_the_lookup(monkeypatch, service: Service):
    service.on("GET", f"{API}/users/u-7", USER)
    service.on(
        "POST", f"{API}/threads", {"uuid": "t-1", "user_uuid": "u-7"}, status=201
    )
    service.on("POST", f"{API}/threads/t-1/messages", {"context": None})
    agent = zep_agent(monkeypatch, service, user_uuid="u-7")

    assert asyncio.run(turn(agent, "hello")) == []
    assert service.made("POST", f"{API}/users") == []


def test_a_withheld_number_never_reaches_zep(monkeypatch, service: Service):
    agent = zep_agent(monkeypatch, service, caller="restricted")
    asyncio.run(turn(agent, "hello"))
    assert service.calls == []
