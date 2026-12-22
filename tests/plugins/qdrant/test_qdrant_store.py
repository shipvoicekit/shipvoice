"""QdrantStore on its real clients (qdrant-client and openai), against Qdrant's
REST API and OpenAI's embeddings API served on localhost."""

import asyncio
import threading
import uuid

import pytest

from shipvoice.plugins.qdrant import QdrantStore
from shipvoice.sdk.features.knowledge import Document
from shipvoice.sdk.testing import settings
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
    yield QdrantStore(
        Settings(qdrant_url=service.url, openai_api_key="sk-test", embedding_dim=4)
    )
    # qdrant-client checks the server's version on a thread of its own; let it
    # finish before the fake server stops.
    for thread in threading.enumerate():
        if "_check_compatibility" in thread.name:
            thread.join(timeout=5)


def test_qdrant_fails_fast_without_embedding_key():
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        QdrantStore(Settings(qdrant_url="http://localhost:6333", openai_api_key=""))


def test_index_makes_the_collection_and_stores_any_document_id(store, service: Service):
    service.on("GET", "/collections/faq/exists", *ok({"exists": False})[1:])
    service.on("PUT", "/collections/faq", *ok(True)[1:])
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
        "metadata": {"src": "faq"},
    }


def test_query_returns_the_documents_own_id(store, service: Service):
    def points(call):
        assert call.body["query"] == {"nearest": pytest.approx(VECTOR)}
        assert call.body["limit"] == 3
        hit = {
            "id": str(uuid.uuid4()),
            "version": 1,
            "score": 0.87,
            "payload": {"id": "d1", "text": "hours 9 to 5", "metadata": {"src": "faq"}},
        }
        return ok({"points": [hit]})

    service.on("POST", "/collections/faq/points/query", points)

    (chunk,) = asyncio.run(store.query("faq", "what are the hours", top_k=3))

    assert (chunk.id, chunk.text, chunk.score) == ("d1", "hours 9 to 5", 0.87)
    assert chunk.metadata == {"src": "faq"}


def test_delete_removes_the_points_index_made(store, service: Service):
    service.on("GET", "/collections/faq/exists", *ok({"exists": True})[1:])
    service.on("PUT", "/collections/faq/points", uuid_ids)
    service.on("POST", "/collections/faq/points/delete", uuid_ids)

    asyncio.run(store.index("faq", [Document(id="d1", text="hours 9 to 5")]))
    asyncio.run(store.delete("faq", ["d1"]))

    (upsert,) = service.made("PUT", "/collections/faq/points")
    (delete,) = service.made("POST", "/collections/faq/points/delete")
    assert delete.body == {"points": [upsert.body["points"][0]["id"]]}
