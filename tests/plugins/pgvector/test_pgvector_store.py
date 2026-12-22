"""PgvectorStore embeds text, writes to the agent's own database and reads the
closest matches. asyncpg and the embedder are stubbed: no database, no network."""

import asyncio

import shipvoice.plugins.pgvector as ps
from shipvoice.plugins.pgvector import PgvectorStore
from shipvoice.sdk.features.knowledge import Document
from shipvoice.sdk.testing import settings


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(
        **{
            **dict(
                vector_database_url="",
                openai_api_key="",
                embedding_model="text-embedding-3-small",
                embedding_dim=1536,
            ),
            **values,
        }
    )


def _settings():
    return Settings(
        knowledge_provider="pgvector",
        vector_database_url="postgresql://u:p@h:5432/rag",
        embedding_dim=4,
        openai_api_key="sk-test",
    )


def test_pgvector_fails_fast_without_embedding_key():
    import pytest

    # A blank key fails at construction, not at the first embed.
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        PgvectorStore(
            Settings(
                knowledge_provider="pgvector",
                vector_database_url="postgresql://u:p@h:5432/rag",
                openai_api_key="",
            )
        )


def _patch_embedder(monkeypatch):
    async def fake_embed(self, texts):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]

    monkeypatch.setattr(PgvectorStore, "_embed", fake_embed)


def test_index_writes_embedded_rows(monkeypatch):
    _patch_embedder(monkeypatch)
    calls = {"execmany": [], "closed": False}

    class FakeConn:
        async def executemany(self, sql, rows):
            calls["execmany"].append((sql, rows))

        async def close(self):
            calls["closed"] = True

    async def fake_connect(dsn):
        assert dsn == "postgresql://u:p@h:5432/rag"
        return FakeConn()

    monkeypatch.setattr(ps, "_connect", fake_connect)
    store = PgvectorStore(_settings())
    n = asyncio.run(store.index("faq", [Document(id="d1", text="hours 9 to 5")]))

    assert n == 1
    sql = calls["execmany"][0][0]
    assert "INSERT INTO rag_chunks" in sql
    # The ::vector cast lets asyncpg send the value as text. Without it a real
    # database raises.
    assert "$5::vector" in sql
    assert calls["execmany"][0][1][0][0] == "d1"  # id bound
    assert calls["closed"] is True


def test_query_orders_by_cosine_distance(monkeypatch):
    _patch_embedder(monkeypatch)

    class FakeConn:
        async def fetch(self, sql, *args):
            assert "ORDER BY embedding <=>" in sql  # cosine distance ANN scan
            assert "LIMIT" in sql
            # The query vector is cast the same way.
            assert "$1::vector" in sql
            return [
                {
                    "id": "d1",
                    "content": "hours 9 to 5",
                    "metadata": {"src": "faq"},
                    "score": 0.92,
                }
            ]

        async def close(self):
            pass

    async def fake_connect(dsn):
        return FakeConn()

    monkeypatch.setattr(ps, "_connect", fake_connect)
    store = PgvectorStore(_settings())
    chunks = asyncio.run(store.query("faq", "what are the hours", top_k=3))

    assert len(chunks) == 1
    assert chunks[0].id == "d1"
    assert chunks[0].text == "hours 9 to 5"
    assert chunks[0].score == 0.92
    assert chunks[0].metadata == {"src": "faq"}


def test_embed_calls_openai_through_its_real_client(service, monkeypatch):
    # The real openai client, against OpenAI's embeddings API on localhost.
    import pytest

    from tests.plugins.service import openai_embeddings

    monkeypatch.setenv("OPENAI_BASE_URL", f"{service.url}/v1")
    service.on("POST", "/v1/embeddings", openai_embeddings([0.1, 0.2, 0.3, 0.4]))

    vectors = asyncio.run(PgvectorStore(_settings())._embed(["hours", "prices"]))

    assert [v == pytest.approx([0.1, 0.2, 0.3, 0.4]) for v in vectors] == [True, True]
    (call,) = service.made("POST", "/v1/embeddings")
    assert call.body["model"] == "text-embedding-3-small"
    assert call.body["input"] == ["hours", "prices"]
    assert call.headers["authorization"] == "Bearer sk-test"
