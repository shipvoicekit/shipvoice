"""Zep on its real client (zep-cloud), against Zep's API served on localhost."""

import asyncio
from types import SimpleNamespace

import pytest

from tests.plugins.service import Service

API = "/api/v2"
NOW = "2026-12-22T00:00:00Z"


def edge(uuid: str, fact: str, score: float | None = None) -> dict:
    return {
        "uuid": uuid,
        "fact": fact,
        "name": "PREFERS",
        "created_at": NOW,
        "source_node_uuid": "n-1",
        "target_node_uuid": "n-2",
        "score": score,
    }


def episode(uuid: str) -> dict:
    return {"uuid": uuid, "content": "prefers email", "created_at": NOW}


@pytest.fixture
def mem(service: Service):
    import shipvoice.plugins.zep as zm

    return zm.ZepMemory(SimpleNamespace(key="zep-key", url=service.url))


def test_blank_key_fails_fast():
    import shipvoice.plugins.zep as zm

    with pytest.raises(ValueError, match=r"has no key\. Set it in the console, Memory"):
        zm.ZepMemory(SimpleNamespace(key="", url=""))


def test_blank_address_is_zeps_cloud_and_a_set_one_gets_the_api_path():
    import shipvoice.plugins.zep as zm

    cloud = zm.ZepMemory(SimpleNamespace(key="k", url=""))
    own = zm.ZepMemory(SimpleNamespace(key="k", url="https://zep.example/"))

    assert (
        cloud._client._client_wrapper.get_base_url() == "https://api.getzep.com/api/v2"
    )
    assert own._client._client_wrapper.get_base_url() == "https://zep.example/api/v2"


def test_first_memory_makes_the_caller_a_user_and_adds_to_their_graph(
    mem, service: Service
):
    service.on("GET", f"{API}/users/user-7", {"message": "not found"}, status=404)
    service.on("POST", f"{API}/users", {"user_id": "user-7"})
    service.on("POST", f"{API}/graph", episode("ep-1"))

    assert asyncio.run(mem.add("user-7", "prefers email", {"call": "c1"})) == "ep-1"
    assert asyncio.run(mem.add("user-7", "prefers mornings")) == "ep-1"

    assert [c.body for c in service.made("POST", f"{API}/users")] == [
        {"user_id": "user-7"}
    ]
    first, second = service.made("POST", f"{API}/graph")
    assert first.body == {
        "user_id": "user-7",
        "type": "text",
        "data": "prefers email",
        "metadata": {"call": "c1"},
    }
    assert second.body == {
        "user_id": "user-7",
        "type": "text",
        "data": "prefers mornings",
    }
    assert first.headers["authorization"] == "Api-Key zep-key"
    assert len(service.made("GET", f"{API}/users/user-7")) == 1


def test_a_known_user_is_not_made_again(mem, service: Service):
    service.on("GET", f"{API}/users/user-7", {"user_id": "user-7"})
    service.on("POST", f"{API}/graph", episode("ep-1"))

    asyncio.run(mem.add("user-7", "prefers email"))

    assert service.made("POST", f"{API}/users") == []


def test_search_returns_the_callers_facts(mem, service: Service):
    service.on(
        "POST", f"{API}/graph/search", {"edges": [edge("e-1", "prefers email", 0.7)]}
    )

    hits = asyncio.run(mem.search("user-7", "contact", limit=3))

    assert [(h.id, h.text, h.score) for h in hits] == [("e-1", "prefers email", 0.7)]
    (call,) = service.made("POST", f"{API}/graph/search")
    assert call.body == {
        "user_id": "user-7",
        "query": "contact",
        "limit": 3,
        "scope": "edges",
    }


def test_get_all_lists_the_callers_facts(mem, service: Service):
    service.on("POST", f"{API}/graph/edge/user/user-7", [edge("e-1", "prefers email")])

    rows = asyncio.run(mem.get_all("user-7", limit=20))

    assert [(r.id, r.text) for r in rows] == [("e-1", "prefers email")]
    (call,) = service.made("POST", f"{API}/graph/edge/user/user-7")
    assert call.body == {"limit": 20}


def test_delete_finds_a_fact_on_a_later_page_of_the_callers_graph(
    mem, service: Service
):
    def edges(call):
        if call.body.get("cursor") == "page-2":
            return 200, [edge("e-2", "likes tea")]
        return 200, [edge("e-1", "prefers email")], {"Zep-Next-Cursor": "page-2"}

    service.on("POST", f"{API}/graph/edge/user/user-7", edges)
    service.on("DELETE", f"{API}/graph/edge/e-2", {"message": "deleted"})

    asyncio.run(mem.delete("user-7", "e-2"))

    assert len(service.made("DELETE", f"{API}/graph/edge/e-2")) == 1


def test_delete_takes_the_episode_id_add_returned(mem, service: Service):
    service.on("POST", f"{API}/graph/edge/user/user-7", [])
    service.on("POST", f"{API}/graph/episodes/user/user-7", [episode("ep-1")])
    service.on("DELETE", f"{API}/graph/episodes/ep-1", {"message": "deleted"})

    asyncio.run(mem.delete("user-7", "ep-1"))

    assert len(service.made("DELETE", f"{API}/graph/episodes/ep-1")) == 1


def test_delete_never_touches_another_callers_memory(mem, service: Service):
    service.on("POST", f"{API}/graph/edge/user/user-7", [edge("e-1", "prefers email")])
    service.on("POST", f"{API}/graph/episodes/user/user-7", [episode("ep-1")])

    with pytest.raises(ValueError, match="not in this caller's graph"):
        asyncio.run(mem.delete("user-7", "e-of-user-8"))

    assert [c for c in service.calls if c.method == "DELETE"] == []
