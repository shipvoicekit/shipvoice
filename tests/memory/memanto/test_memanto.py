"""Memanto against Memanto Cloud's API served on localhost: every call names the
caller by their tag, reads keep only that caller's memories, and the agent
recalls before each reply and has Memanto read the call when it ends."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from shipvoice.memory.memanto import AGENT, MemantoMemory, _plain, caller_tag
from tests.memory.memanto.conftest import SALT
from tests.plugins.service import Service

KAI = "phone-14165550142"
JOHN = "phone-14165550199"
A = f"/agents/{AGENT}"


def tag(who: str) -> str:
    return caller_tag(who, SALT)


def card(text: str, tags: list[str], kind: str = "FACT") -> str:
    return f"[{kind}] {text[:20]}\n\n{text}\n\nTags: {', '.join(tags)}"


def memory(id_: str, text: str, who: str, score: float | None = None) -> dict:
    tags = [tag(who)]
    return {
        "id": id_,
        "type": "fact",
        "title": text[:20],
        "content": card(text, tags),
        "tags": tags,
        "score": score,
    }


@pytest.fixture
def mem(service: Service) -> MemantoMemory:
    return MemantoMemory(SimpleNamespace(key="mk_test", url=service.url))


def test_blank_key_fails_fast():
    with pytest.raises(ValueError, match=r"has no key\. Set it in the console, Memory"):
        MemantoMemory(SimpleNamespace(key="", url=""))


def test_a_bad_agent_name_is_refused(monkeypatch):
    monkeypatch.setenv("SHIPVOICE_MEMANTO_AGENT", "two words")
    with pytest.raises(ValueError, match="SHIPVOICE_MEMANTO_AGENT"):
        MemantoMemory(SimpleNamespace(key="k", url=""))


def test_the_tag_hides_the_number_and_is_the_same_every_call():
    kai = tag(KAI)
    assert kai == tag(KAI) != tag(JOHN)
    assert "14165550142" not in kai and len(kai) <= 64


def test_the_tag_is_keyed_by_the_salt_so_a_number_cannot_be_guessed_back():
    import hashlib

    plain = "caller-" + hashlib.sha256(KAI.encode()).hexdigest()[:40]
    assert tag(KAI) != plain
    assert caller_tag(KAI, "another-salt") != tag(KAI)


def test_no_salt_is_refused_by_name(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_MEMANTO_SALT")
    with pytest.raises(ValueError, match="SHIPVOICE_MEMANTO_SALT"):
        MemantoMemory(SimpleNamespace(key="k", url=""))


def test_a_card_reads_back_as_its_own_text():
    assert _plain(card("Prefers email", ["caller-x"])) == "Prefers email"
    assert _plain("plain text") == "plain text"


def missing_until_made(service: Service, path: str, answer: dict, status=403):
    """Answer as Memanto does for a missing agent (404 on reads, 403 on
    writes) at `path` until the agent has been made."""

    def reply(_call):
        made = service.made("POST", "/agents")
        return (200, answer) if made else (status, {"message": "not found"})

    service.on("POST", path, reply)


def test_an_existing_agent_costs_no_extra_request(mem, service: Service):
    service.on("POST", f"{A}/recall", {"memories": []})

    asyncio.run(mem.search(KAI, "likes mornings"))

    assert [c.path for c in service.calls] == [f"{A}/recall"]


def test_the_shared_agent_is_made_once_when_missing(service: Service):
    service.on("POST", "/agents", {"agent_id": AGENT, "status": "ready"})
    missing_until_made(service, f"{A}/recall", {"memories": []}, status=404)
    missing_until_made(service, f"{A}/remember", {"memory_id": "m-1"})
    mem = MemantoMemory(SimpleNamespace(key="mk_test", url=service.url))

    async def two():
        return [await mem.add(KAI, "likes mornings"), await mem.add(KAI, "a dog")]

    assert asyncio.run(two()) == ["m-1", "m-1"]

    (made,) = service.made("POST", "/agents")
    assert made.body["agent_id"] == AGENT
    assert len(service.made("POST", f"{A}/recall")) == 3  # 404, retry, second
    assert len(service.made("POST", f"{A}/remember")) == 2


def test_a_read_from_a_missing_agent_makes_it_too(service: Service):
    service.on("POST", "/agents", {"agent_id": AGENT})
    missing_until_made(service, f"{A}/recall", {"memories": []}, status=404)
    mem = MemantoMemory(SimpleNamespace(key="mk_test", url=service.url))

    assert asyncio.run(mem.search(KAI, "anything")) == []
    assert len(service.made("POST", "/agents")) == 1


def test_a_key_that_cannot_make_agents_is_tried_once(service: Service):
    service.on("POST", "/agents", {"detail": "admins only"}, status=403)
    service.on("POST", f"{A}/batch-remember", {"message": "not found"}, status=403)
    mem = MemantoMemory(SimpleNamespace(key="mk_test", url=service.url))

    async def twice():
        for _ in range(2):
            with pytest.raises(Exception, match="403"):
                await mem.remember_many(KAI, [{"content": "likes mornings"}])

    asyncio.run(twice())
    assert len(service.made("POST", "/agents")) == 1


def test_an_agent_another_worker_just_made_is_fine(service: Service):
    service.on("POST", "/agents", {"detail": "exists"}, status=409)
    missing_until_made(service, f"{A}/recall", {"memories": []}, status=404)
    mem = MemantoMemory(SimpleNamespace(key="mk_test", url=service.url))

    assert asyncio.run(mem.search(KAI, "likes mornings")) == []


def test_add_keeps_a_typed_tagged_note_as_the_callers(mem, service: Service):
    service.on("POST", f"{A}/recall", {"memories": []})
    service.on("POST", f"{A}/remember", {"memory_id": "m-1", "status": "queued"})

    assert asyncio.run(mem.add(KAI, "prefers email", {"call": "c1"})) == "m-1"

    (call,) = service.made("POST", f"{A}/remember")
    assert call.headers["x-api-key"] == "mk_test"
    assert call.body == {
        "content": "prefers email",
        "type": "fact",
        "confidence": 1.0,
        "provenance": "explicit_statement",
        "tags": [tag(KAI), "shipvoice", "call-c1"],
        "source": "shipvoice",
    }
    assert "14165550142" not in str(call.body)


def test_add_skips_a_note_the_caller_already_has(mem, service: Service):
    service.on(
        "POST", f"{A}/recall", {"memories": [memory("m-9", "Prefers  Email", KAI)]}
    )

    assert asyncio.run(mem.add(KAI, "prefers email")) == "m-9"
    assert service.made("POST", f"{A}/remember") == []


def test_search_filters_on_the_callers_tag_and_drops_anyone_elses(
    mem, service: Service
):
    service.on(
        "POST",
        f"{A}/recall",
        {
            "memories": [
                memory("m-1", "Prefers email", KAI, 0.6),
                memory("m-2", "John's secret", JOHN, 0.5),
            ]
        },
    )

    found = asyncio.run(mem.search(KAI, "how to reach me", limit=3))

    assert [(r.id, r.text, r.score) for r in found] == [("m-1", "Prefers email", 0.6)]
    (call,) = service.made("POST", f"{A}/recall")
    assert call.body == {
        "query": "how to reach me",
        "limit": 3,
        "tags": [tag(KAI)],
        "status": "active",
        "source": "shipvoice",
    }


def test_get_all_is_the_callers_newest_first(mem, service: Service):
    service.on(
        "POST", f"{A}/recall/recent", {"memories": [memory("m-2", "Has a dog", KAI)]}
    )

    assert [r.text for r in asyncio.run(mem.get_all(KAI, limit=500))] == ["Has a dog"]
    (call,) = service.made("POST", f"{A}/recall/recent")
    assert call.body["limit"] == 100 and call.body["tags"] == [tag(KAI)]


def test_delete_refuses_another_callers_memory(mem, service: Service):
    service.on(
        "POST",
        f"{A}/memories/get",
        {"items": [{"id": "m-2", "tags": [tag(JOHN)]}]},
    )

    with pytest.raises(ValueError, match="not this caller's"):
        asyncio.run(mem.delete(KAI, "m-2"))
    assert service.made("DELETE", f"{A}/memories/m-2") == []


def test_delete_removes_the_callers_own(mem, service: Service):
    service.on(
        "POST",
        f"{A}/memories/get",
        {"items": [{"id": "m-1", "tags": [tag(KAI)]}]},
    )
    service.on("DELETE", f"{A}/memories/m-1", {"status": "deleted"})

    asyncio.run(mem.delete(KAI, "m-1"))

    assert len(service.made("DELETE", f"{A}/memories/m-1")) == 1


def test_extracted_memories_are_stored_as_the_callers_own(mem, service: Service):
    service.on(
        "POST",
        f"{A}/remember/extract",
        {
            "candidates": [
                {"type": "preference", "title": "Email", "content": "Prefers email."}
            ]
        },
    )
    service.on("POST", f"{A}/batch-remember", {"successful": 1, "failed": 0})

    async def run():
        said = [{"role": "user", "content": "Email me, please."}]
        found = await mem.extract(said, already=["Has a dog"])
        found.append({"content": "Might like cats", "confidence": 0.4})
        return await mem.remember_many(KAI, found, call="c1")

    assert asyncio.run(run()) == 1
    (extract,) = service.made("POST", f"{A}/remember/extract")
    assert extract.body["dry_run"] is True and extract.body["max_memories"] == 10
    first, said, already = extract.body["messages"]
    assert first["role"] == "system" and "this specific caller" in first["content"]
    assert said == {"role": "user", "content": "Email me, please."}
    assert already["role"] == "system" and "- Has a dog" in already["content"]
    (batch,) = service.made("POST", f"{A}/batch-remember")
    assert batch.body["memories"] == [  # the unsure one is left out
        {
            "type": "preference",
            "title": "Email",
            "content": "Prefers email.",
            "tags": [tag(KAI), "shipvoice", "call-c1", "retained-c1"],
            "source": "shipvoice",
        }
    ]


def test_an_extract_that_finds_nothing_keeps_nothing(mem, service: Service):
    service.on("POST", f"{A}/remember/extract", {"detail": "Memory extraction"}, 502)

    said = [{"role": "user", "content": "ok bye"}]
    assert asyncio.run(mem.extract(said)) == []


def test_a_refused_key_raises_for_the_caller_to_log(mem, service: Service):
    service.on("POST", f"{A}/recall", {"detail": "invalid key"}, status=401)

    with pytest.raises(Exception, match="401"):
        asyncio.run(mem.search(KAI, "anything"))
