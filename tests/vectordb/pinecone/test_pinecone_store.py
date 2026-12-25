"""Pinecone on its real clients (pinecone and openai), against Pinecone's
control plane and document APIs and OpenAI's embeddings API served on
localhost."""

import asyncio
import json
import uuid

import pytest

from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document, EmbeddingMismatch
from shipvoice.vectordb.pinecone import Pinecone, from_settings
from tests.plugins.service import Service, openai_embeddings

VECTOR = [0.1, 0.2, 0.3, 0.4]
SIGNATURE = "openai/text-embedding-3-small:4"
DOCS = "/namespaces/client-a/documents"


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                pinecone_api_key="",
                pinecone_index="",
                openai_api_key="",
                embedding_model="text-embedding-3-small",
            ),
            **values,
        }
    )


def described(service: Service, dimension: int = 4, vector: str = "vector") -> dict:
    """Pinecone's description of a ready managed index with a schema."""
    return {
        "name": "knowledge",
        "host": service.url,
        "status": {"ready": True, "state": "Ready"},
        "schema": {
            "fields": {
                vector: {
                    "type": "dense_vector",
                    "dimension": dimension,
                    "metric": "cosine",
                },
                "text": {"type": "string", "full_text_search": {}},
            }
        },
        "deployment": {
            "deployment_type": "managed",
            "cloud": "aws",
            "region": "us-east-1",
        },
        "deletion_protection": "disabled",
    }


def held(doc_id: str, **metadata) -> dict:
    return {
        "_id": str(uuid.uuid4()),
        "shipvoice_id": doc_id,
        "shipvoice_metadata": json.dumps(metadata),
    }


def no_documents(call):
    return 200, {"documents": [], "namespace": "client-a", "usage": {"read_units": 1}}


def make(service: Service, **values) -> Pinecone:
    from pinecone import AsyncPinecone

    db = from_settings(
        Settings(
            pinecone_api_key="pc-test",
            pinecone_index="knowledge",
            openai_api_key="sk-test",
            **values,
        )
    )
    db._client_obj = AsyncPinecone(api_key="pc-test", host=service.url)
    return db


@pytest.fixture
def pinecone_service(service: Service, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OPENAI_BASE_URL", f"{service.url}/v1")
    service.on("POST", "/v1/embeddings", openai_embeddings(VECTOR))
    service.on("POST", f"{DOCS}/list", no_documents)
    return service


@pytest.fixture
def store(pinecone_service: Service):
    pinecone_service.on("GET", "/indexes/knowledge", described(pinecone_service))
    return make(pinecone_service)


def test_pinecone_fails_fast_without_its_key_index_or_embedding_key():
    with pytest.raises(ValueError, match="SHIPVOICE_PINECONE_API_KEY"):
        from_settings(Settings(pinecone_index="knowledge", openai_api_key="sk"))
    with pytest.raises(ValueError, match="SHIPVOICE_PINECONE_INDEX"):
        from_settings(Settings(pinecone_api_key="pc", openai_api_key="sk"))
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        from_settings(Settings(pinecone_api_key="pc", pinecone_index="knowledge"))


def test_index_writes_each_document_into_the_collections_namespace(store, service):
    service.on("POST", f"{DOCS}/upsert", {"upserted_count": 1})

    docs = [
        Document(
            id="notion:é/1:0", text="hours 9 to 5", metadata={"src": "faq", "part": 0}
        )
    ]
    assert asyncio.run(store.index("client-a", docs)) == 1

    (embed,) = service.made("POST", "/v1/embeddings")
    assert embed.body["input"] == ["hours 9 to 5"]
    assert embed.headers["authorization"] == "Bearer sk-test"
    (upsert,) = service.made("POST", f"{DOCS}/upsert")
    assert upsert.headers["api-key"] == "pc-test"
    (doc,) = upsert.body["documents"]
    assert uuid.UUID(doc.pop("_id"))
    assert doc.pop("vector") == pytest.approx(VECTOR)
    meta = {"src": "faq", "part": 0, "embedding": SIGNATURE}
    assert doc == {
        **meta,
        "text": "hours 9 to 5",
        "shipvoice_id": "notion:é/1:0",
        "shipvoice_metadata": json.dumps(meta),
    }


def test_the_first_write_makes_a_missing_index_sized_to_the_embedding(
    pinecone_service: Service,
):
    service = pinecone_service
    made: list = []

    def describe(call):
        if not made:
            return 404, {"error": {"code": "NOT_FOUND", "message": "not found"}}
        return 200, described(service)

    def create(call):
        made.append(call.body)
        return 201, described(service)

    service.on("GET", "/indexes/knowledge", describe)
    service.on("POST", "/indexes", create)
    service.on("POST", f"{DOCS}/upsert", {"upserted_count": 1})
    db = make(service)

    assert asyncio.run(db.query("client-a", "hours")) == []
    assert made == []
    asyncio.run(db.index("client-a", [Document(id="d1", text="hours 9 to 5")]))

    (body,) = made
    assert body["name"] == "knowledge"
    assert body["schema"]["fields"] == {
        "vector": {"type": "dense_vector", "dimension": 4, "metric": "cosine"},
        "text": {"type": "string", "full_text_search": {}},
    }
    assert body["deployment"] == {
        "deployment_type": "managed",
        "cloud": "aws",
        "region": "us-east-1",
    }


def test_query_filters_on_metadata_and_returns_the_documents_own_id(store, service):
    def search(call):
        (clause,) = call.body["score_by"]
        assert clause["type"] == "dense_vector"
        assert clause["field"] == "vector"
        assert clause["values"] == pytest.approx(VECTOR)
        assert call.body["top_k"] == 3
        assert call.body["filter"] == {"source": {"$eq": "notion"}}
        hit = {**held("d1", src="faq", part=2), "text": "hours 9 to 5", "_score": 0.87}
        return 200, {
            "matches": [hit],
            "namespace": "client-a",
            "usage": {"read_units": 1},
        }

    service.on("POST", f"{DOCS}/search", search)

    (chunk,) = asyncio.run(
        store.query(
            "client-a", "what are the hours", top_k=3, where={"source": "notion"}
        )
    )

    assert (chunk.id, chunk.text, chunk.score) == ("d1", "hours 9 to 5", 0.87)
    # The whole metadata comes back as written: part stays a whole number.
    assert chunk.metadata == {"src": "faq", "part": 2}


def test_delete_removes_the_documents_index_made(store, service):
    service.on("POST", f"{DOCS}/upsert", {"upserted_count": 1})
    service.on("POST", f"{DOCS}/delete", {})

    asyncio.run(store.index("client-a", [Document(id="d1", text="hours 9 to 5")]))
    asyncio.run(store.delete("client-a", ["d1"]))
    asyncio.run(store.delete("client-a", []))

    (upsert,) = service.made("POST", f"{DOCS}/upsert")
    (delete,) = service.made("POST", f"{DOCS}/delete")
    assert delete.body["ids"] == [upsert.body["documents"][0]["_id"]]


def test_stored_reads_every_page_with_its_metadata(store, service):
    first, second = held("a", item="x"), held("b", item="y")

    def pages(call):
        usage = {"read_units": 1}
        if "pagination_token" not in call.body:
            return 200, {
                "documents": [{"_id": first["_id"]}],
                "pagination": {"next": "page-2"},
                "namespace": "client-a",
                "usage": usage,
            }
        return 200, {
            "documents": [{"_id": second["_id"]}],
            "namespace": "client-a",
            "usage": usage,
        }

    def fetch(call):
        docs = {d["_id"]: d for d in (first, second) if d["_id"] in call.body["ids"]}
        return 200, {
            "documents": docs,
            "namespace": "client-a",
            "usage": {"read_units": 1},
        }

    service.on("POST", f"{DOCS}/list", pages)
    service.on("POST", f"{DOCS}/fetch", fetch)

    assert asyncio.run(store.stored("client-a")) == {
        "a": {"item": "x"},
        "b": {"item": "y"},
    }
    assert len(service.made("POST", f"{DOCS}/list")) == 2


def test_an_index_of_another_dimension_is_refused_before_anything_is_written(
    pinecone_service: Service,
):
    service = pinecone_service
    service.on("GET", "/indexes/knowledge", described(service, dimension=1536))
    db = make(service)

    with pytest.raises(EmbeddingMismatch, match="dimension 4"):
        asyncio.run(db.index("client-a", [Document(id="d1", text="x")]))
    assert service.made("POST", f"{DOCS}/upsert") == []


def test_an_index_made_by_hand_is_used_with_its_own_vector_field(
    pinecone_service: Service,
):
    service = pinecone_service
    service.on("GET", "/indexes/knowledge", described(service, vector="embedding_v"))
    service.on("POST", f"{DOCS}/upsert", {"upserted_count": 1})
    db = make(service)

    asyncio.run(db.index("client-a", [Document(id="d1", text="x")]))

    (upsert,) = service.made("POST", f"{DOCS}/upsert")
    assert upsert.body["documents"][0]["embedding_v"] == pytest.approx(VECTOR)


def test_the_key_and_index_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("SHIPVOICE_PINECONE_API_KEY", "pc-env")
    monkeypatch.setenv("SHIPVOICE_PINECONE_INDEX", "knowledge")
    assert Pinecone().index_name == "knowledge"
    monkeypatch.delenv("SHIPVOICE_PINECONE_INDEX")
    with pytest.raises(ValueError, match="SHIPVOICE_PINECONE_INDEX"):
        Pinecone()
    monkeypatch.delenv("SHIPVOICE_PINECONE_API_KEY")
    monkeypatch.delenv("PINECONE_API_KEY", raising=False)
    with pytest.raises(ValueError, match="SHIPVOICE_PINECONE_API_KEY"):
        Pinecone(index="knowledge")


def test_check_passes_with_a_working_key_and_raises_on_a_refused_one(
    pinecone_service: Service,
):
    service = pinecone_service
    service.on("GET", "/indexes/knowledge", described(service))
    service.on("POST", "/namespaces/shipvoice-check/documents/list", no_documents)
    asyncio.run(make(service).check())
    assert service.made("POST", "/namespaces/shipvoice-check/documents/list")

    service.on(
        "GET",
        "/indexes/knowledge",
        lambda call: (
            401,
            {"error": {"code": "UNAUTHENTICATED", "message": "Invalid API Key"}},
        ),
    )
    with pytest.raises(Exception, match=r"(?i)api key|unauthori"):
        asyncio.run(make(service).check())
    assert service.made("POST", f"{DOCS}/upsert") == []
