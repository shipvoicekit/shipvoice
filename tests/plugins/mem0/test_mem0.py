"""Mem0 on its real client (mem0ai), against Mem0's API served on localhost."""

import asyncio
from types import SimpleNamespace

import pytest

from tests.plugins.service import Service


@pytest.fixture
def mem(service: Service, monkeypatch: pytest.MonkeyPatch):
    import mem0.memory.telemetry as telemetry

    import shipvoice.plugins.mem0 as mm

    monkeypatch.setattr(telemetry, "MEM0_TELEMETRY", False)
    service.on("GET", "/v1/ping/", {"org_id": "org-1", "project_id": "proj-1"})
    return mm.Mem0Memory(SimpleNamespace(key="m0-key", url=service.url))


def test_blank_key_fails_fast():
    import shipvoice.plugins.mem0 as mm

    with pytest.raises(ValueError, match=r"has no key\. Set it in the console, Memory"):
        mm.Mem0Memory(SimpleNamespace(key="", url=""))


def test_add_names_the_caller_and_returns_the_event_until_mem0_has_a_memory(
    mem, service: Service
):
    service.on("POST", "/v3/memories/add/", {"event_id": "evt-1", "status": "PENDING"})

    assert asyncio.run(mem.add("user-9", "likes tea", {"call": "c1"})) == "evt-1"

    (call,) = service.made("POST", "/v3/memories/add/")
    assert call.headers["authorization"] == "Token m0-key"
    assert call.body == {
        "messages": [{"role": "user", "content": "likes tea"}],
        "user_id": "user-9",
        "metadata": {"call": "c1"},
    }


def test_add_returns_the_memory_id_when_mem0_gives_one(mem, service: Service):
    service.on("POST", "/v3/memories/add/", {"results": [{"id": "mem-1"}]})

    assert asyncio.run(mem.add("user-9", "likes tea")) == "mem-1"


def test_search_filters_on_the_caller(mem, service: Service):
    service.on(
        "POST",
        "/v3/memories/search/",
        {"results": [{"id": "mem-1", "memory": "likes tea", "score": 0.9}]},
    )

    hits = asyncio.run(mem.search("user-9", "drink", limit=3))

    assert [(h.id, h.text, h.score) for h in hits] == [("mem-1", "likes tea", 0.9)]
    (call,) = service.made("POST", "/v3/memories/search/")
    assert call.body == {"query": "drink", "filters": {"user_id": "user-9"}, "top_k": 3}


def test_get_all_filters_on_the_caller_one_page(mem, service: Service):
    service.on(
        "POST",
        "/v3/memories/",
        {"count": 1, "next": None, "results": [{"id": "mem-1", "memory": "likes tea"}]},
    )

    rows = asyncio.run(mem.get_all("user-9", limit=20))

    assert [r.id for r in rows] == ["mem-1"]
    (call,) = service.made("POST", "/v3/memories/")
    assert call.body == {"filters": {"user_id": "user-9"}}
    assert call.query == {"page": ["1"], "page_size": ["20"]}


def test_delete_removes_the_callers_own_memory(mem, service: Service):
    service.on("GET", "/v1/memories/mem-1/", {"id": "mem-1", "user_id": "user-9"})
    service.on("DELETE", "/v1/memories/mem-1/", {"message": "deleted"})

    asyncio.run(mem.delete("user-9", "mem-1"))

    assert len(service.made("DELETE", "/v1/memories/mem-1/")) == 1


def test_delete_never_touches_another_callers_memory(mem, service: Service):
    service.on("GET", "/v1/memories/mem-2/", {"id": "mem-2", "user_id": "user-1"})

    with pytest.raises(ValueError, match="not this caller's"):
        asyncio.run(mem.delete("user-9", "mem-2"))

    assert service.made("DELETE", "/v1/memories/mem-2/") == []


def test_the_old_top_level_user_id_is_refused_by_the_client(mem):
    # mem0ai 2.x refuses user_id beside query; this is the call the plugin used to make.
    with pytest.raises(ValueError, match="filters"):
        asyncio.run(mem._client.search("drink", user_id="user-9"))
