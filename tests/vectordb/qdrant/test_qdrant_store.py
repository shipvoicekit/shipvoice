"""Qdrant on its real clients (qdrant-client and openai), against Qdrant's
REST API and OpenAI's embeddings API served on localhost."""

import asyncio
import threading
import uuid

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document
from shipvoice.vectordb.qdrant import Qdrant, from_settings
from tests.plugins.service import Service, openai_embeddings

VECTOR = [0.1, 0.2, 0.3, 0.4]


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                qdrant_url="",
                qdrant_api_key="",
                openai_api_key="",
                embedding_model="text-embedding-3-small",
                embedding_dim=1536,
            ),
            **values,
        }
    )


def scroll(pages):
    """Qdrant's scroll, one page per call, then the end."""
    left = list(pages)

    def answer(call):
        points = left.pop(0) if left else []
        nxt = str(uuid.uuid4()) if left else None
        return ok({"points": points, "next_page_offset": nxt})

    return answer


def point(doc_id, **metadata):
    return {
        "id": str(uuid.uuid4()),
        "payload": {"id": doc_id, "text": "t", "metadata": metadata},
    }


def ok(result):
    return 200, {"result": result, "status": "ok", "time": 0.0}


def uuid_ids(call):
    """Qdrant's own rule: a point id is a UUID or a whole number."""
    points = call.body.get("points", []) if call.body else []
    for point in (p["id"] if isinstance(p, dict) else p for p in points):
        if isinstance(point, str):
            try:
                uuid.UUID(point)
            except ValueError:
                return 400, {"status": {"error": f"Unable to parse UUID: {point}"}}
    return ok({"operation_id": 1, "status": "completed"})


@pytest.fixture
def store(service: Service, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OPENAI_BASE_URL", f"{service.url}/v1")
    service.on("GET", "/", {"title": "qdrant", "version": "1.19.0"})
    service.on("POST", "/v1/embeddings", openai_embeddings(VECTOR))
    yield from_settings(
        Settings(qdrant_url=service.url, openai_api_key="sk-test", embedding_dim=4)
    )
    # qdrant-client checks the server's version on a thread of its own; let it
    # finish before the fake server stops.
    for thread in threading.enumerate():
        if "_check_compatibility" in thread.name:
            thread.join(timeout=5)


def test_qdrant_fails_fast_without_embedding_key():
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        from_settings(Settings(qdrant_url="http://localhost:6333", openai_api_key=""))


def test_index_makes_the_collection_and_stores_any_document_id(store, service: Service):
    service.on("GET", "/collections/faq/exists", *ok({"exists": False})[1:])
    service.on("PUT", "/collections/faq", *ok(True)[1:])
    service.on("PUT", "/collections/faq/index", *ok({"status": "completed"})[1:])
    service.on("PUT", "/collections/faq/points", uuid_ids)

    docs = [Document(id="d1", text="hours 9 to 5", metadata={"src": "faq"})]
    assert asyncio.run(store.index("faq", docs)) == 1

    (made,) = service.made("PUT", "/collections/faq")
    assert made.body == {"vectors": {"size": 4, "distance": "Cosine"}}
    (embed,) = service.made("POST", "/v1/embeddings")
    assert embed.body["input"] == ["hours 9 to 5"]
    assert embed.headers["authorization"] == "Bearer sk-test"
    (upsert,) = service.made("PUT", "/collections/faq/points")
    (point,) = upsert.body["points"]
    assert uuid.UUID(point["id"])
    assert point["vector"] == pytest.approx(VECTOR)
    assert point["payload"] == {
        "id": "d1",
        "text": "hours 9 to 5",
        "metadata": {"src": "faq", "embedding": "openai/text-embedding-3-small:4"},
    }


def test_the_keys_a_search_filters_on_are_indexed_once(store, service: Service):
    """Qdrant Cloud refuses a filter on a key with no index."""
    service.on("GET", "/collections/faq/exists", *ok({"exists": True})[1:])
    service.on("PUT", "/collections/faq/index", *ok({"status": "completed"})[1:])
    service.on("PUT", "/collections/faq/points", uuid_ids)
    doc = Document(id="d1", text="hours")

    async def twice():
        await store.upsert("faq", [doc], [VECTOR])
        await store.upsert("faq", [doc], [VECTOR])

    asyncio.run(twice())

    asked = [
        (c.body["field_name"], c.body["field_schema"])
        for c in service.made("PUT", "/collections/faq/index")
    ]
    assert asked == [
        ("metadata.source", "keyword"),
        ("metadata.item", "keyword"),
        ("metadata.parent", "keyword"),
    ]


def test_query_returns_the_documents_own_id(store, service: Service):
    service.on("GET", "/collections/faq/exists", *ok({"exists": True})[1:])
    service.on("POST", "/collections/faq/points/scroll", scroll([]))

    def points(call):
        assert call.body["query"] == {"nearest": pytest.approx(VECTOR)}
        assert call.body["limit"] == 3
        assert call.body["filter"] == {
            "must": [{"key": "metadata.source", "match": {"value": "notion"}}]
        }
        hit = {
            "id": str(uuid.uuid4()),
            "version": 1,
            "score": 0.87,
            "payload": {"id": "d1", "text": "hours 9 to 5", "metadata": {"src": "faq"}},
        }
        return ok({"points": [hit]})

    service.on("POST", "/collections/faq/points/query", points)

    (chunk,) = asyncio.run(
        store.query("faq", "what are the hours", top_k=3, where={"source": "notion"})
    )

    assert (chunk.id, chunk.text, chunk.score) == ("d1", "hours 9 to 5", 0.87)
    assert chunk.metadata == {"src": "faq"}


def test_delete_removes_the_points_index_made(store, service: Service):
    service.on("GET", "/collections/faq/exists", *ok({"exists": True})[1:])
    service.on("PUT", "/collections/faq/index", *ok({"status": "completed"})[1:])
    service.on("PUT", "/collections/faq/points", uuid_ids)
    service.on("POST", "/collections/faq/points/delete", uuid_ids)
    service.on("POST", "/collections/faq/points/scroll", scroll([]))

    asyncio.run(store.index("faq", [Document(id="d1", text="hours 9 to 5")]))
    asyncio.run(store.delete("faq", ["d1"]))

    (upsert,) = service.made("PUT", "/collections/faq/points")
    (delete,) = service.made("POST", "/collections/faq/points/delete")
    assert delete.body == {"points": [upsert.body["points"][0]["id"]]}


def test_stored_reads_every_page_and_an_absent_collection_holds_nothing(store, service):
    service.on("GET", "/collections/faq/exists", *ok({"exists": True})[1:])
    service.on(
        "POST",
        "/collections/faq/points/scroll",
        scroll([[point("a", item="x")], [point("b", item="y")]]),
    )
    service.on("GET", "/collections/none/exists", *ok({"exists": False})[1:])

    assert asyncio.run(store.stored("faq")) == {"a": {"item": "x"}, "b": {"item": "y"}}
    assert asyncio.run(store.stored("none")) == {}
    assert len(service.made("POST", "/collections/faq/points/scroll")) == 2


def test_a_url_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("SHIPVOICE_QDRANT_URL", "http://qdrant:6333")
    assert Qdrant().url == "http://qdrant:6333"
    monkeypatch.delenv("SHIPVOICE_QDRANT_URL")
    with pytest.raises(ValueError, match="SHIPVOICE_QDRANT_URL"):
        Qdrant()


def test_qdrants_own_in_memory_mode_keeps_searches_and_removes():
    """The real client with no server, as a test or a notebook runs it."""
    qdrant_client = pytest.importorskip("qdrant_client")

    async def flow():
        db = Qdrant(
            client=qdrant_client.AsyncQdrantClient(location=":memory:"), embed=object()
        )
        docs = [
            Document(id="a/0", text="Open at nine.", metadata={"source": "a"}),
            Document(id="b/0", text="Anvils cost forty.", metadata={"source": "b"}),
        ]
        await db.upsert("acme", docs, [[1.0, 0.0], [0.0, 1.0]])
        near = await db.search("acme", [1.0, 0.1], 5, {})
        only_b = await db.search("acme", [1.0, 0.1], 5, {"source": "b"})
        await db.delete("acme", ["a/0"])
        return near, only_b, await db.stored("acme")

    near, only_b, left = asyncio.run(flow())
    assert [c.id for c in near] == ["a/0", "b/0"]
    assert [c.text for c in only_b] == ["Anvils cost forty."]
    assert left == {"b/0": {"source": "b"}}
