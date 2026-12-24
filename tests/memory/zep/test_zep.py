"""Zep on its real client (zep-cloud 4), against Zep's v4 API served on localhost."""

import asyncio
from types import SimpleNamespace

import pytest

from tests.plugins.service import Service

API = "/api/v4"
NOW = "2026-12-24T00:00:00Z"
USER = {"uuid": "u-7", "graph_uuid": "g-7", "user_id": "phone-14165550142"}
GRAPH = f"{API}/graphs/g-7"


def edge(uuid: str, fact: str, score: float | None = None) -> dict:
    return {
        "uuid": uuid,
        "fact": fact,
        "name": "PREFERS",
        "created_at": NOW,
        "score": score,
    }


@pytest.fixture
def mem(service: Service):
    import shipvoice.memory.zep as zm

    return zm.ZepMemory(SimpleNamespace(key="zep-key", url=service.url))


def test_blank_key_fails_fast():
    import shipvoice.memory.zep as zm

    with pytest.raises(ValueError, match=r"has no key\. Set it in the console, Memory"):
        zm.ZepMemory(SimpleNamespace(key="", url=""))


def test_blank_address_is_zeps_cloud_and_a_set_one_gets_the_v4_path():
    import shipvoice.memory.zep as zm

    cloud = zm.ZepMemory(SimpleNamespace(key="k", url=""))
    own = zm.ZepMemory(SimpleNamespace(key="k", url="https://zep.example/"))
    assert (
        cloud.client._client_wrapper.get_base_url() == "https://api.getzep.com/api/v4"
    )
    assert own.client._client_wrapper.get_base_url() == "https://zep.example/api/v4"


def test_a_first_time_caller_is_made_a_user_and_gets_an_episode(mem, service: Service):
    service.on("POST", f"{API}/users", USER, status=201)
    service.on(
        "POST", f"{GRAPH}/episodes", {"episode": {"uuid": "ep-1", "content": "x"}}
    )

    assert (
        asyncio.run(mem.add("phone-14165550142", "prefers email", {"call": "c1"}))
        == "ep-1"
    )

    (made,) = service.made("POST", f"{API}/users")
    assert made.body == {"user_id": "phone-14165550142"}
    assert made.headers["authorization"] == "Api-Key zep-key"
    (added,) = service.made("POST", f"{GRAPH}/episodes")
    assert added.body == {
        "data": "prefers email",
        "type": "text",
        "metadata": {"call": "c1"},
    }


def test_a_known_caller_is_looked_up_once_and_then_remembered(mem, service: Service):
    service.on("POST", f"{API}/users", {"message": "exists"}, status=409)
    service.on("POST", f"{API}/users/lookup", USER)
    service.on("POST", f"{GRAPH}/episodes", {"episode": {"uuid": "ep-1"}})

    async def twice() -> None:
        await mem.add("phone-14165550142", "one")
        await mem.add("phone-14165550142", "two")

    asyncio.run(twice())
    (looked,) = service.made("POST", f"{API}/users/lookup")
    assert looked.body == {"user_id": "phone-14165550142"}
    assert len(service.made("POST", f"{API}/users")) == 1


def test_two_first_calls_at_once_make_one_user(mem, service: Service):
    service.on("POST", f"{API}/users", USER, status=201)
    service.on("POST", f"{GRAPH}/search/edges", {"items": []})

    async def both() -> None:
        await asyncio.gather(
            mem.search("phone-14165550142", "a"), mem.search("phone-14165550142", "b")
        )

    asyncio.run(both())
    assert len(service.made("POST", f"{API}/users")) == 1


def test_a_known_uuid_skips_the_lookup(mem, service: Service):
    service.on("GET", f"{API}/users/u-7", USER)
    person = asyncio.run(mem.person(user_uuid="u-7"))
    assert (person.user_uuid, person.graph_uuid) == ("u-7", "g-7")
    assert service.made("POST", f"{API}/users/lookup") == []


def test_search_returns_the_callers_facts_from_their_own_graph(mem, service: Service):
    service.on("POST", f"{API}/users", USER, status=201)
    service.on(
        "POST", f"{GRAPH}/search/edges", {"items": [edge("e-1", "prefers email", 0.7)]}
    )

    hits = asyncio.run(mem.search("phone-14165550142", "contact", limit=3))

    assert [(h.id, h.text, h.score) for h in hits] == [("e-1", "prefers email", 0.7)]
    (call,) = service.made("POST", f"{GRAPH}/search/edges")
    assert call.body["query"] == "contact"
    assert call.query["page_size"] == ["3"]


def test_get_all_lists_the_callers_facts(mem, service: Service):
    service.on("POST", f"{API}/users", USER, status=201)
    service.on("POST", f"{GRAPH}/edges/list", {"items": [edge("e-1", "prefers email")]})
    rows = asyncio.run(mem.get_all("phone-14165550142", limit=20))
    assert [(r.id, r.text) for r in rows] == [("e-1", "prefers email")]


def test_delete_finds_a_fact_or_an_episode_in_the_callers_graph(mem, service: Service):
    service.on("POST", f"{API}/users", USER, status=201)
    service.on("GET", f"{GRAPH}/edges/ep-1", {"message": "no"}, status=404)
    service.on("GET", f"{GRAPH}/episodes/ep-1", {"uuid": "ep-1"})
    service.on("DELETE", f"{GRAPH}/episodes/ep-1", {"task_uuid": "t"})
    asyncio.run(mem.delete("phone-14165550142", "ep-1"))
    assert len(service.made("DELETE", f"{GRAPH}/episodes/ep-1")) == 1


def test_delete_never_touches_another_callers_memory(mem, service: Service):
    service.on("POST", f"{API}/users", USER, status=201)
    service.on("GET", f"{GRAPH}/edges/e-9", {"message": "no"}, status=404)
    service.on("GET", f"{GRAPH}/episodes/e-9", {"message": "no"}, status=404)
    with pytest.raises(ValueError, match="not in this caller's graph"):
        asyncio.run(mem.delete("phone-14165550142", "e-9"))
    assert [c for c in service.calls if c.method == "DELETE"] == []


def test_the_remember_and_recall_tools_work_on_zep_v4(service: Service):
    from shipvoice.memory.zep import plugin
    from shipvoice.sdk.tools import Call
    from shipvoice.sdk.tools.memory import memory_tools

    service.on("POST", f"{API}/users", USER, status=201)
    service.on("POST", f"{GRAPH}/episodes", {"episode": {"uuid": "ep-1"}})
    service.on(
        "POST", f"{GRAPH}/search/edges", {"items": [edge("e-1", "prefers email")]}
    )
    remember, recall = memory_tools(plugin, {"key": "zep-key", "url": service.url})
    call = Call(caller="+1 416 555 0142")

    async def both() -> tuple[str, str]:
        kept = await remember.run({"note": "prefers email"}, call)
        found = await recall.run({"about": "contact"}, call)
        return kept, found

    kept, found = asyncio.run(both())
    assert kept.startswith("Noted for next time")
    assert "prefers email" in found
    (added,) = service.made("POST", f"{GRAPH}/episodes")
    assert added.body["data"] == "prefers email"
