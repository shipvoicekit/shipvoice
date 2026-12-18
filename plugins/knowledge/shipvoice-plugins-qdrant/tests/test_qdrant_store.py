"""QdrantStore creates its collection at the fixed vector size, upserts
embedded documents and returns scored chunks. The client and the embedder are
stubbed."""

import asyncio
from typing import ClassVar

import shipvoice_plugins.knowledge.qdrant as qs
from shipvoice_plugins.knowledge.qdrant import QdrantStore
from shipvoice_sdk.features.knowledge import Document
from shipvoice_sdk.testing import settings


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


def _settings():
    return Settings(
        knowledge_provider="qdrant",
        qdrant_url="http://localhost:6333",
        embedding_dim=4,
        openai_api_key="sk-test",
    )


def test_qdrant_fails_fast_without_embedding_key():
    import pytest

    # A blank key fails at construction, not at the first embed.
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        QdrantStore(
            Settings(
                knowledge_provider="qdrant",
                qdrant_url="http://localhost:6333",
                openai_api_key="",
            )
        )


def _patch_embedder(monkeypatch):
    async def fake_embed(self, texts):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]

    monkeypatch.setattr(QdrantStore, "_embed", fake_embed)


def test_index_creates_collection_with_fixed_dim_and_upserts(monkeypatch):
    _patch_embedder(monkeypatch)
    seen = {"created": None, "upserts": []}

    class FakeClient:
        def __init__(self, *a, **k):
            seen["init"] = k

        async def collection_exists(self, collection):
            return False

        async def create_collection(self, collection_name, vectors_config):
            seen["created"] = (collection_name, vectors_config)

        async def upsert(self, collection_name, points):
            seen["upserts"].append((collection_name, points))

    monkeypatch.setattr(qs, "_client_factory", lambda s: FakeClient())
    store = QdrantStore(_settings())
    n = asyncio.run(store.index("faq", [Document(id="d1", text="hours 9 to 5")]))

    assert n == 1
    assert seen["created"][0] == "faq"
    assert seen["created"][1]["size"] == 4  # fixed embedding_dim, not guessed
    assert seen["upserts"][0][0] == "faq"


def test_query_embeds_text_and_returns_scored_chunks(monkeypatch):
    _patch_embedder(monkeypatch)

    class Hit:
        def __init__(self):
            self.id = "d1"
            self.score = 0.87
            self.payload = {"text": "hours 9 to 5", "metadata": {"src": "faq"}}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def query_points(self, collection_name, query, limit, with_payload):
            assert collection_name == "faq"
            assert len(query) == 4  # the embedded query vector
            assert limit == 3

            class R:
                points: ClassVar[list] = [Hit()]

            return R()

    monkeypatch.setattr(qs, "_client_factory", lambda s: FakeClient())
    store = QdrantStore(_settings())
    chunks = asyncio.run(store.query("faq", "what are the hours", top_k=3))

    assert len(chunks) == 1
    assert chunks[0].id == "d1"
    assert chunks[0].score == 0.87
    assert chunks[0].text == "hours 9 to 5"
    assert chunks[0].metadata == {"src": "faq"}
