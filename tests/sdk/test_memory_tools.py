"""Agent tools for a caller's memory: remember a note for next time, recall
what is kept. The memory belongs to the caller's number and nothing else, so
two callers never see each other's notes. A fake stands in for the service."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest

from shipvoice.memory import MemoryRecord
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.tools import AgentTool, Call, agent_tools
from shipvoice.sdk.tools.memory import NOTES_PER_CALL, memory_user

ADA = "+14165550142"
BOB = "+16475550199"


class FakeMemory:
    """A memory service: notes per user id, searched by a shared word."""

    def __init__(self, settings: Any = None) -> None:
        self.settings = settings
        self.notes: dict[str, list[str]] = {}
        self.fail = False
        self.slow = 0.0

    async def _wait(self) -> None:
        if self.slow:
            await asyncio.sleep(self.slow)
        if self.fail:
            raise RuntimeError("the service said no: key sk-secret is wrong")

    async def add(
        self, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> str:
        await self._wait()
        self.notes.setdefault(user_id, []).append(text)
        return f"m{len(self.notes[user_id])}"

    async def search(
        self, user_id: str, query: str, limit: int = 5
    ) -> list[MemoryRecord]:
        await self._wait()
        words = set(query.lower().split())
        found = [
            MemoryRecord(id=f"m{i}", text=t)
            for i, t in enumerate(self.notes.get(user_id, []))
            if words & set(t.lower().split()) or not words
        ]
        return found[:limit]

    async def get_all(self, user_id: str, limit: int = 50) -> list[MemoryRecord]:
        return []

    async def delete(self, user_id: str, memory_id: str) -> None:
        raise AssertionError("the tools never delete")


def _plugin(store: FakeMemory, slot: str = "memory") -> Feature:
    def make(settings: Any) -> FakeMemory:
        store.settings = settings
        return store

    return Feature(slot, "mem0", make)


def _tools(store: FakeMemory, **values: str) -> dict[str, AgentTool]:
    values.setdefault("key", "good")
    return {t.name: t for t in agent_tools(_plugin(store), values)}


def _say(tool: AgentTool, caller: str | None, **args: Any) -> str:
    return asyncio.run(tool.run(args, Call(caller=caller)))


def test_a_caller_gets_remember_and_recall():
    found = _tools(FakeMemory())
    assert set(found) == {"mem0_remember", "mem0_recall"}
    remember = found["mem0_remember"]
    assert remember.parameters["required"] == ["note"]
    assert "card numbers" in remember.description
    assert "health" in remember.description
    assert "passwords" in remember.description
    assert found["mem0_recall"].parameters["required"] == ["about"]


def test_what_one_caller_keeps_comes_back_on_their_next_call():
    store = FakeMemory()
    said = _say(_tools(store)["mem0_remember"], ADA, note="Prefers morning slots")
    assert "next time" in said
    later = _tools(store)["mem0_recall"]
    assert "Prefers morning slots" in _say(later, ADA, about="morning slots")


def test_two_callers_never_see_each_others_notes():
    store = FakeMemory()
    found = _tools(store)
    _say(found["mem0_remember"], ADA, note="Allergic to latex gloves")
    heard = _say(found["mem0_recall"], BOB, about="latex gloves")
    assert "latex" not in heard
    assert "Nothing" in heard
    assert len(store.notes) == 1


def test_the_tools_take_no_argument_that_names_a_person():
    for tool in _tools(FakeMemory()).values():
        assert set(tool.parameters["properties"]) <= {"note", "about"}


def test_the_same_number_is_one_memory_however_it_is_written():
    one = memory_user("+1 (416) 555-0142")
    assert one == memory_user("+14165550142")
    assert one == memory_user("tel:+14165550142")
    assert one == memory_user("sip:+14165550142@pstn.example.com")
    assert one is not None and "416" in one


@pytest.mark.parametrize(
    "caller",
    [
        None,
        "",
        "anonymous",
        "Anonymous",
        "restricted",
        "unavailable",
        "unknown",
        "private",
        "blocked",
        "withheld",
        "sip:anonymous@anonymous.invalid",
        "+266696687",
        "+7378742833",
        "+2562533",
        "+8656696",
        "0000000000",
        "12",
    ],
)
def test_no_number_or_a_withheld_one_keeps_and_reads_nothing(caller):
    store = FakeMemory()
    store.notes["phone-266696687"] = ["someone else's"]
    found = _tools(store)
    kept = _say(found["mem0_remember"], caller, note="Wants a callback")
    heard = _say(found["mem0_recall"], caller, about="callback")
    assert "Memory is off" in kept and "Memory is off" in heard
    assert "Noted" not in kept
    assert "someone else" not in heard
    assert store.notes == {"phone-266696687": ["someone else's"]}
    assert memory_user(caller) is None


def test_a_scope_keeps_two_businesses_on_one_account_apart():
    store = FakeMemory()
    dental = _tools(store, scope="dental")
    salon = _tools(store, scope="salon")
    _say(dental["mem0_remember"], ADA, note="Due for a cleaning")
    assert "Nothing" in _say(salon["mem0_recall"], ADA, about="cleaning")
    assert "cleaning" in _say(dental["mem0_recall"], ADA, about="cleaning")
    (user,) = store.notes
    assert user.startswith("dental-")


def test_a_scope_the_services_may_not_take_is_refused():
    with pytest.raises(ValueError, match="SCOPE"):
        _tools(FakeMemory(), scope="dental clinic/1")


def test_at_most_five_notes_a_call_even_in_parallel():
    store = FakeMemory()
    store.slow = 0.01
    remember = _tools(store)["mem0_remember"]

    async def many() -> list[str]:
        return await asyncio.gather(
            *(
                remember.run({"note": f"Note {i}"}, Call(caller=ADA))
                for i in range(NOTES_PER_CALL + 3)
            )
        )

    said = asyncio.run(many())
    assert NOTES_PER_CALL == 5
    assert len(next(iter(store.notes.values()))) == NOTES_PER_CALL
    assert sum("next time" in s and "not kept" not in s for s in said) == 5
    assert sum("not kept" in s for s in said) == 3


def test_a_long_note_is_turned_back():
    store = FakeMemory()
    said = _say(_tools(store)["mem0_remember"], ADA, note="word " * 200)
    assert "not kept" in said
    assert store.notes == {}


def test_recall_gives_at_most_five():
    store = FakeMemory()
    store.notes[memory_user(ADA) or ""] = [f"visit {i}" for i in range(9)]
    heard = _say(_tools(store)["mem0_recall"], ADA, about="visit")
    assert heard.count("visit ") == 5


def test_a_slow_service_gives_up_with_a_sentence(monkeypatch):
    monkeypatch.setattr("shipvoice.sdk.tools.memory.WAIT", 0.05)
    store = FakeMemory()
    store.slow = 1.0
    found = _tools(store)
    heard = _say(found["mem0_recall"], ADA, about="anything")
    kept = _say(found["mem0_remember"], ADA, note="Likes Fridays")
    assert "can't be reached" in heard
    assert "not kept" in kept or "could not" in kept
    assert "Noted" not in kept


def test_a_service_error_never_reaches_the_call(caplog):
    store = FakeMemory()
    store.fail = True
    found = _tools(store)
    with caplog.at_level(logging.WARNING):
        heard = _say(found["mem0_recall"], ADA, about="anything")
        kept = _say(found["mem0_remember"], ADA, note="Likes Fridays")
    assert "can't be reached" in heard
    assert "Noted" not in kept and "sk-secret" not in kept + heard
    assert "mem0" in caplog.text


def test_no_key_gives_no_tools_and_says_which_variable(caplog, monkeypatch):
    monkeypatch.delenv("SHIPVOICE_MEM0_KEY", raising=False)
    with caplog.at_level(logging.WARNING):
        assert agent_tools(_plugin(FakeMemory()), {}) == []
    assert "SHIPVOICE_MEM0_KEY" in caplog.text


def test_the_key_and_address_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("SHIPVOICE_MEM0_KEY", "from-env")
    monkeypatch.setenv("SHIPVOICE_MEM0_URL", "https://mem0.example.com")
    store = FakeMemory()
    assert len(agent_tools(_plugin(store))) == 2
    assert store.settings.key.get_secret_value() == "from-env"
    assert store.settings.url == "https://mem0.example.com"


def test_another_feature_slot_says_it_gives_no_tools():
    with pytest.raises(ValueError, match="knowledge"):
        agent_tools(_plugin(FakeMemory(), slot="knowledge"), {"key": "good"})


def test_the_real_mem0_and_zep_plugins_give_the_two_tools():
    from shipvoice.memory.mem0 import plugin as mem0
    from shipvoice.memory.zep import plugin as zep

    for plugin in (mem0, zep):
        names = {t.name for t in agent_tools(plugin, {"key": "good"})}
        assert names == {f"{plugin.id}_remember", f"{plugin.id}_recall"}


def test_a_livekit_agent_gets_them_as_function_tools():
    pytest.importorskip("livekit.agents")
    from livekit.agents.llm.utils import prepare_function_arguments

    from shipvoice.sdk.livekit import tools

    store = FakeMemory()
    found = {
        t.info.name: t
        for t in tools(
            _plugin(store), {"key": "good"}, call=lambda _c: Call(caller=ADA)
        )
    }
    assert set(found) == {"mem0_remember", "mem0_recall"}
    schema = found["mem0_remember"].info.raw_schema
    assert schema["parameters"]["properties"]["note"]["type"] == "string"

    async def go() -> str:
        tool = found["mem0_remember"]
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps({"note": "Parks at the back"})
        )
        said: str = await tool(*args, **kwargs)
        return said

    assert "next time" in asyncio.run(go())
    assert store.notes == {memory_user(ADA): ["Parks at the back"]}
