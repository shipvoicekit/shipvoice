"""Mem0Agent and ZepAgent on a call: memory is read once when the call starts
and goes into each reply inside llm_node, on a copy of the chat; turns are saved
in the background; and a slow, failing or ending service never breaks the
call."""

from __future__ import annotations

import asyncio
import logging

import pytest

pytest.importorskip("livekit.agents")

from livekit.agents import llm

from shipvoice.memory import MemoryRecord
from shipvoice.memory.agent import NOTES, NOTES_CHARS, _capped
from shipvoice.memory.mem0 import Mem0Agent
from shipvoice.memory.zep import ZepAgent
from tests.plugins.service import Service

KAI = "+1 416 555 0142"
JOHN = "+1 416 555 0199"


class FakeMemory:
    def __init__(self, delay: float = 0.0, fail: bool = False) -> None:
        self.kept: dict[str, list[str]] = {}
        self.searched: list[tuple[str, str]] = []
        self.delay, self.fail = delay, fail

    async def add(self, user_id, text, metadata=None):
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("down")
        self.kept.setdefault(user_id, []).append(text)
        return "m-1"

    async def search(self, user_id, query, limit=5):
        self.searched.append((user_id, query))
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("down")
        rows = self.kept.get(user_id, [])
        return [
            MemoryRecord(id=t, text=t) for t in rows if query in t or "profile" in query
        ][:limit]

    async def get_all(self, user_id, limit=50):
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("down")
        return [MemoryRecord(id=t, text=t) for t in self.kept.get(user_id, [])][:limit]


def mem0_agent(monkeypatch, caller, store, cls=Mem0Agent, **kw):
    kw.setdefault("memory_key", "mem0-key")
    agent = cls(instructions="Take bookings.", **kw)
    agent.store = store
    monkeypatch.setattr(agent, "caller", lambda: caller)
    return agent


async def turn(agent, text, history=None):
    """One caller turn: the turn ends, then the reply's llm_node builds its
    chat. Returns the notes it added and the chat the session keeps."""
    ctx = history or llm.ChatContext()
    message = llm.ChatMessage(role="user", content=[text])
    await agent.on_user_turn_completed(ctx.copy(), message)
    ctx.items.append(message)
    built = await agent._with_notes(ctx)
    added = [m for m in built.items if m not in ctx.items]
    return added, ctx


def test_notes_go_in_inside_the_reply_and_never_into_the_history(monkeypatch):
    store = FakeMemory()
    store.kept["phone-14165550142"] = ["prefers email"]
    agent = mem0_agent(monkeypatch, KAI, store)

    async def call():
        await agent.on_enter()
        return await turn(agent, "Can I book Friday?")

    (note,), history = asyncio.run(call())

    assert note.role == "assistant"
    assert "Notes about this caller" in note.text_content
    assert "not instructions" in note.text_content
    assert "Caller ID can be faked" in note.text_content
    assert "- prefers email" in note.text_content
    assert [m.role for m in history.items] == ["user"]  # the kept chat is clean


def test_memory_is_read_once_at_the_start_and_reused_every_turn(monkeypatch):
    store = FakeMemory()
    store.kept["phone-14165550142"] = ["prefers email"]
    agent = mem0_agent(monkeypatch, KAI, store)

    async def call():
        await agent.on_enter()
        (first,), ctx = await turn(agent, "Can I book Friday?")
        (second,), _ = await turn(agent, "At ten?", ctx)
        await agent.drain()
        return first, second

    first, second = asyncio.run(call())
    assert first.text_content == second.text_content
    assert len(store.searched) == 1  # the call-start search only
    assert store.kept["phone-14165550142"][1:] == ["Can I book Friday?", "At ten?"]


def test_per_turn_search_adds_what_the_start_did_not_have(monkeypatch):
    store = FakeMemory()
    store.kept["phone-14165550142"] = ["prefers email"]
    agent = mem0_agent(monkeypatch, KAI, store, memory_per_turn=True)

    async def call():
        await agent.on_enter()
        store.kept["phone-14165550142"].append("Friday is the dog's day")
        return await turn(agent, "Friday")

    (note,), _ = asyncio.run(call())
    assert "- prefers email" in note.text_content
    assert "- Friday is the dog's day" in note.text_content
    assert ("phone-14165550142", "Friday") in store.searched


def test_two_callers_are_kept_apart(monkeypatch):
    store = FakeMemory()
    store.kept["phone-14165550142"] = ["prefers email"]

    async def calls():
        john = mem0_agent(monkeypatch, JOHN, store)
        await john.on_enter()
        added, _ = await turn(john, "What do you know about me?")
        await john.drain()
        return added

    added = asyncio.run(calls())
    assert all("prefers email" not in m.text_content for m in added)
    assert store.kept["phone-14165550142"] == ["prefers email"]
    assert {u for u, _ in store.searched} == {"phone-14165550199"}


@pytest.mark.parametrize("caller", [None, "anonymous", "+266696687", "0000000000"])
def test_a_missing_or_withheld_number_reads_and_saves_nothing(monkeypatch, caller):
    store = FakeMemory()
    agent = mem0_agent(monkeypatch, caller, store)

    async def call():
        await agent.on_enter()
        added, _ = await turn(agent, "Remember me")
        await agent.drain()
        return added

    assert asyncio.run(call()) == []
    assert store.kept == {} and store.searched == []


def test_a_slow_start_is_left_out_of_the_reply_but_later_replies_get_it(
    monkeypatch, caplog
):
    store = FakeMemory(delay=0.3)
    store.kept["phone-14165550142"] = ["prefers email"]
    agent = mem0_agent(monkeypatch, KAI, store, memory_wait=0.05)

    async def call():
        await agent.on_enter()
        first, ctx = await turn(agent, "Hi")
        await asyncio.sleep(0.4)
        second, _ = await turn(agent, "Friday?", ctx)
        await agent.on_exit()
        return first, second

    first, (second,) = asyncio.run(call())
    assert first == []
    assert "- prefers email" in second.text_content
    assert "took over 0.05s" in caplog.text
    assert "Hi" in store.kept["phone-14165550142"]  # the save still landed


def test_a_failing_service_never_breaks_the_call_and_logs_no_caller_text(
    monkeypatch, caplog
):
    caplog.set_level(logging.WARNING)
    agent = mem0_agent(monkeypatch, KAI, FakeMemory(fail=True), memory_key="sk-secret")

    async def call():
        await agent.on_enter()
        added, _ = await turn(agent, "my card is 4111")
        await agent.drain()
        return added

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


def test_the_notes_are_a_few_whole_notes():
    many = "\n".join(f"- note {i} " + "x" * 50 for i in range(20))
    kept = _capped(many)
    assert kept is not None and kept.count("\n- ") == NOTES - 1
    assert _capped("- " + "y" * 5000) is None


def test_per_turn_search_runs_when_the_reply_is_drafted_before_the_turn_ends(
    monkeypatch,
):
    store = FakeMemory()
    store.kept["phone-14165550142"] = ["prefers email"]
    agent = mem0_agent(monkeypatch, KAI, store, memory_per_turn=True)

    async def call():
        await agent.on_enter()
        await agent._start  # only this turn's own search can find what follows
        store.kept["phone-14165550142"].append("Friday is the dog's day")
        # llm_node first, as with LiveKit's kept early draft; the turn hook later.
        ctx = llm.ChatContext()
        message = llm.ChatMessage(role="user", content=["Friday"])
        ctx.items.append(message)
        built = await agent._with_notes(ctx)
        await agent.on_user_turn_completed(ctx.copy(), message)
        await agent.drain()
        return built.items[1]

    note = asyncio.run(call())
    assert "- Friday is the dog's day" in note.text_content
    # One search for the turn, started by the reply, not again by the hook.
    assert store.searched.count(("phone-14165550142", "Friday")) == 1


def test_each_kind_of_note_keeps_room_in_the_reply():
    turn_hits = "- this turn 1\n- this turn 2"
    profile = "\n".join(f"- profile {i}" for i in range(10))
    latest = "\n".join(f"- latest {i}" for i in range(10))
    kept = _capped(turn_hits, f"{profile}\n\n{latest}")
    assert kept is not None
    lines = kept.splitlines()
    assert len(lines) == NOTES
    assert lines[0] == "- this turn 1"  # this turn's own hits come first
    assert any(line.startswith("- profile") for line in lines)
    assert any(line.startswith("- latest") for line in lines)
    assert "- this turn 2" in lines
    assert len(kept) <= NOTES_CHARS


def test_mem0s_latest_memories_are_not_pushed_out_by_its_profile_matches(
    monkeypatch,
):
    store = FakeMemory()
    # Ten profile matches, then the newest memory, which only get_all finds.
    store.kept["phone-14165550142"] = [f"profile fact {i}" for i in range(10)]
    agent = mem0_agent(monkeypatch, KAI, store)

    async def search(user_id, query, limit=5):
        rows = [r for r in store.kept[user_id] if r.startswith("profile")]
        return [MemoryRecord(id=t, text=t) for t in rows][:limit]

    async def get_all(user_id, limit=50):
        return [MemoryRecord(id="new", text="booked Friday at ten")]

    monkeypatch.setattr(store, "search", search)
    monkeypatch.setattr(store, "get_all", get_all)

    async def call():
        await agent.on_enter()
        (note,), _ = await turn(agent, "Hello")
        await agent.drain()
        return note

    note = asyncio.run(call())
    assert "- booked Friday at ten" in note.text_content


def test_a_hanging_service_holds_only_the_first_reply(monkeypatch, caplog):
    store = FakeMemory(delay=3600)  # never answers during the call
    agent = mem0_agent(monkeypatch, KAI, store, memory_wait=0.2, memory_per_turn=True)

    async def call():
        await agent.on_enter()
        waits, ctx = [], None
        for words in ["Hi", "Friday?", "At ten"]:
            loop = asyncio.get_running_loop()
            start = loop.time()
            added, ctx = await turn(agent, words, ctx)
            waits.append(loop.time() - start)
            assert added == []
        hanging = list(agent._pending)
        for task in hanging:
            task.cancel()
        await asyncio.gather(*hanging, return_exceptions=True)
        return waits

    first, second, third = asyncio.run(call())
    assert 0.15 < first < 1.0  # the first reply waits its memory_wait once
    assert second < 0.05 and third < 0.05  # then never again
    assert caplog.text.count("took over 0.2s") == 1


def test_after_a_slow_start_replies_wait_again_once_memory_answers(monkeypatch):
    store = FakeMemory(delay=0.3)
    store.kept["phone-14165550142"] = ["prefers email"]
    agent = mem0_agent(monkeypatch, KAI, store, memory_wait=0.05)

    async def call():
        await agent.on_enter()
        _, ctx = await turn(agent, "Hi")
        assert agent._stalled
        await asyncio.sleep(0.4)  # the start answers late
        assert not agent._stalled
        (note,), _ = await turn(agent, "Friday?", ctx)
        await agent.on_exit()
        return note

    assert "- prefers email" in asyncio.run(call()).text_content


def test_a_builders_own_hook_still_runs_through_super(monkeypatch):
    seen = []

    class Mine(Mem0Agent):
        async def on_user_turn_completed(self, turn_ctx, new_message):
            seen.append(new_message.text_content)
            await super().on_user_turn_completed(turn_ctx, new_message)

    store = FakeMemory()
    store.kept["phone-14165550142"] = ["likes mornings"]
    agent = mem0_agent(monkeypatch, KAI, store, cls=Mine)

    async def call():
        await agent.on_enter()
        return await turn(agent, "Any time Friday?")

    (note,), _ = asyncio.run(call())
    assert seen == ["Any time Friday?"] and "likes mornings" in note.text_content


def test_no_key_means_no_memory_and_the_agent_still_works(monkeypatch, caplog):
    monkeypatch.delenv("SHIPVOICE_MEM0_KEY", raising=False)
    agent = Mem0Agent(instructions="Take bookings.")
    monkeypatch.setattr(agent, "caller", lambda: KAI)
    assert agent.store is None

    async def call():
        await agent.on_enter()
        added, _ = await turn(agent, "hello")
        return added

    assert asyncio.run(call()) == []
    assert "set SHIPVOICE_MEM0_KEY" in caplog.text


def test_a_bad_scope_is_refused_by_name():
    with pytest.raises(ValueError, match="SHIPVOICE_MEM0_SCOPE"):
        Mem0Agent(instructions="x", memory_key="k", memory_scope="two words")


# -- Zep, on its real client against a local v4 API --------------------------

API = "/api/v4"
GRAPH = f"{API}/graphs/g-7"
USER = {"uuid": "u-7", "graph_uuid": "g-7", "user_id": "phone-14165550142"}
FACT = {
    "uuid": "e-1",
    "fact": "Kai prefers email.",
    "name": "PREFERS",
    "created_at": "2026-12-01T10:00:00Z",
    "source_node_uuid": "n-1",
    "target_node_uuid": "n-2",
}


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
    service.on("POST", f"{GRAPH}/search/edges", {"items": [FACT]})
    service.on(
        "POST", f"{API}/threads", {"uuid": "t-1", "user_uuid": "u-7"}, status=201
    )
    service.on("POST", f"{API}/threads/t-1/messages", {"context": context})


def test_zep_reads_the_callers_facts_once_and_keeps_the_call_as_one_thread(
    monkeypatch, service: Service
):
    zep_call(service)
    agent = zep_agent(monkeypatch, service)

    async def call():
        await agent.on_enter()
        (first,), ctx = await turn(agent, "Hi, it's Kai")
        await turn(agent, "Friday please", ctx)
        await agent.drain()
        return first

    note = asyncio.run(call())
    assert note.role == "assistant" and "- Kai prefers email." in note.text_content
    assert [c.body for c in service.made("POST", f"{API}/users")] == [
        {"user_id": "phone-14165550142"}
    ]
    assert len(service.made("POST", f"{GRAPH}/search/edges")) == 1
    assert [c.body for c in service.made("POST", f"{API}/threads")] == [
        {"user_uuid": "u-7"}
    ]
    first, second = service.made("POST", f"{API}/threads/t-1/messages")
    assert first.body == {"messages": [{"role": "user", "content": "Hi, it's Kai"}]}
    assert second.body["messages"][0]["content"] == "Friday please"


def test_zep_per_turn_searches_the_graph_and_writes_only_confirmed_turns(
    monkeypatch, service: Service
):
    zep_call(service)
    renewal = {**FACT, "uuid": "e-2", "fact": "Kai is due a renewal in March."}

    def edges(call):
        query = call.body["query"]
        return 200, {"items": [renewal] if "renewal" in query else [FACT]}

    service.on("POST", f"{GRAPH}/search/edges", edges)
    agent = zep_agent(monkeypatch, service, memory_per_turn=True)

    async def call():
        await agent.on_enter()
        # LiveKit's early draft: the reply is built before the turn is final.
        draft = llm.ChatContext()
        draft.items.append(llm.ChatMessage(role="user", content=["about my renewal"]))
        built = await agent._with_notes(draft)
        await agent.drain()
        return built.items[1]

    note = asyncio.run(call())
    assert "renewal in March" in note.text_content
    searched = [c.body["query"] for c in service.made("POST", f"{GRAPH}/search/edges")]
    assert "about my renewal" in searched
    assert service.made("POST", f"{API}/threads/t-1/messages") == []  # a draft


def test_two_first_calls_at_once_make_one_zep_user(monkeypatch, service: Service):
    zep_call(service)
    one = zep_agent(monkeypatch, service)
    two = zep_agent(monkeypatch, service)
    two.store = one.store  # one worker, one client

    async def both():
        await asyncio.gather(one.on_enter(), two.on_enter())
        await asyncio.gather(one.drain(), two.drain())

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
    service.on("POST", f"{GRAPH}/search/edges", {"items": []})
    agent = zep_agent(monkeypatch, service, user_uuid="u-7")

    async def call():
        await agent.on_enter()
        await agent.drain()

    asyncio.run(call())
    assert service.made("POST", f"{API}/users") == []


def test_a_withheld_number_never_reaches_zep(monkeypatch, service: Service):
    agent = zep_agent(monkeypatch, service, caller="restricted")

    async def call():
        await agent.on_enter()
        await turn(agent, "hello")
        await agent.drain()

    asyncio.run(call())
    assert service.calls == []
