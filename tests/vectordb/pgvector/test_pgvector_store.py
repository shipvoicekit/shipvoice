"""PgVector embeds text, writes to the agent's own database and reads the
closest matches. asyncpg and the embedder are stubbed: no database, no network,
but for the one test that runs on a real Postgres."""

import asyncio
import os

import pytest

import shipvoice.vectordb.pgvector as ps
from shipvoice.sdk.testing import settings
from shipvoice.vectordb import Document
from shipvoice.vectordb.pgvector import PgVector, from_settings

# A Postgres with pgvector, such as postgresql://postgres:postgres@127.0.0.1:5432.
SERVER = os.environ.get("SHIPVOICE_TEST_POSTGRES", "")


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
        from_settings(
            Settings(
                knowledge_provider="pgvector",
                vector_database_url="postgresql://u:p@h:5432/rag",
                openai_api_key="",
            )
        )


async def fake_embed(texts):
    return [[0.1, 0.2, 0.3, 0.4] for _ in texts]


def _store():
    store = from_settings(_settings())
    store.embed = fake_embed
    return store


def test_index_writes_embedded_rows(monkeypatch):
    calls = {"execmany": [], "closed": False}

    class FakeConn:
        async def fetch(self, sql, *args):
            return []  # nothing stored yet

        async def executemany(self, sql, rows):
            calls["execmany"].append((sql, rows))

        async def close(self):
            calls["closed"] = True

    async def fake_connect(dsn):
        assert dsn == "postgresql://u:p@h:5432/rag"
        return FakeConn()

    monkeypatch.setattr(ps, "_connect", fake_connect)
    store = _store()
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

    class FakeConn:
        async def fetch(self, sql, *args):
            if sql.startswith("SELECT id, metadata FROM"):
                return []  # the embedding check: nothing stored yet
            assert "ORDER BY embedding::vector <=>" in sql  # cosine distance ANN scan
            assert "LIMIT" in sql
            # The query vector is cast the same way.
            assert "$1::vector" in sql
            assert args[3] == '{"source": "notion"}'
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
    store = _store()
    chunks = asyncio.run(
        store.query("faq", "what are the hours", top_k=3, where={"source": "notion"})
    )

    assert len(chunks) == 1
    assert chunks[0].id == "d1"
    assert chunks[0].text == "hours 9 to 5"
    assert chunks[0].score == 0.92
    assert chunks[0].metadata == {"src": "faq"}


def test_embed_calls_openai_through_its_real_client(service, monkeypatch):
    # The real openai client, against OpenAI's embeddings API on localhost.
    from tests.plugins.service import openai_embeddings

    monkeypatch.setenv("OPENAI_BASE_URL", f"{service.url}/v1")
    service.on("POST", "/v1/embeddings", openai_embeddings([0.1, 0.2, 0.3, 0.4]))

    vectors = asyncio.run(from_settings(_settings()).embed(["hours", "prices"]))

    assert [v == pytest.approx([0.1, 0.2, 0.3, 0.4]) for v in vectors] == [True, True]
    (call,) = service.made("POST", "/v1/embeddings")
    assert call.body["model"] == "text-embedding-3-small"
    assert call.body["input"] == ["hours", "prices"]
    assert call.headers["authorization"] == "Bearer sk-test"


def test_stored_reads_this_collections_ids_and_metadata(monkeypatch):
    class FakeConn:
        async def fetch(self, sql, *args):
            assert "WHERE collection = $1" in sql and args == ("faq",)
            return [{"id": "a", "metadata": '{"item": "x"}'}]

        async def close(self):
            pass

    async def fake_connect(dsn):
        return FakeConn()

    monkeypatch.setattr(ps, "_connect", fake_connect)
    assert asyncio.run(_store().stored("faq")) == {"a": {"item": "x"}}


def test_a_lent_connection_is_used_one_call_at_a_time_and_left_open(monkeypatch):
    async def never(dsn):
        raise AssertionError("opened a connection of its own")

    class Lent:
        def __init__(self):
            self.busy = False
            self.tables = []

        async def fetch(self, sql, *args):
            assert not self.busy, "two queries at once on one connection"
            self.busy = True
            await asyncio.sleep(0)
            self.busy = False
            self.tables.append(sql.split("FROM ")[1].split()[0])
            return []

    monkeypatch.setattr(ps, "_connect", never)
    monkeypatch.delenv("SHIPVOICE_VECTOR_DATABASE_URL", raising=False)
    lent = Lent()
    db = PgVector(connection=lent, table="chunks", embed=fake_embed)

    async def both():
        await asyncio.gather(
            db.search("faq", [0.1], 3, {}), db.search("faq", [0.1], 3, {})
        )

    asyncio.run(both())
    assert lent.tables == ["chunks", "chunks"]


@pytest.mark.skipif(not SERVER, reason="set SHIPVOICE_TEST_POSTGRES=url")
@pytest.mark.parametrize("column", ["vector(2)", "real[]"])
def test_a_lent_connections_transaction_holds_every_write(column):
    """On a real Postgres, in a table of the app's own."""
    import asyncpg

    async def work():
        conn = await asyncpg.connect(SERVER)
        db = PgVector(connection=conn, table="own_chunks", embed=fake_embed)
        docs = [
            Document(id="a", text="hours", metadata={"source": "s1"}),
            Document(id="b", text="prices", metadata={"source": "s2"}),
        ]
        try:
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            await conn.execute(
                "CREATE TEMP TABLE own_chunks (id text, collection text, content text,"
                f" metadata jsonb, embedding {column}, PRIMARY KEY (collection, id))"
            )
            await db.upsert("faq", docs, [[1.0, 0.0], [0.0, 1.0]])
            hits = await db.search("faq", [1.0, 0.1], 5, {})
            assert [h.text for h in hits] == ["hours", "prices"]
            (hit,) = await db.search("faq", [1.0, 0.1], 5, {"source": "s2"})
            assert (hit.id, hit.metadata) == ("b", {"source": "s2"})
            assert await db.search("other", [1.0, 0.1], 5, {}) == []

            undone = conn.transaction()
            await undone.start()
            await db.delete("faq", ["a", "b"])
            assert await db.stored("faq") == {}
            await undone.rollback()
            assert set(await db.stored("faq")) == {"a", "b"}
        finally:
            await conn.close()

    asyncio.run(work())


def test_a_table_name_cannot_carry_sql():
    with pytest.raises(ValueError, match="not a table name"):
        PgVector(dsn="postgresql://h/rag", table="t; DROP TABLE x")


def test_a_dsn_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("SHIPVOICE_VECTOR_DATABASE_URL", "postgresql://h/rag")
    assert PgVector()._dsn == "postgresql://h/rag"
    monkeypatch.delenv("SHIPVOICE_VECTOR_DATABASE_URL")
    with pytest.raises(ValueError, match="migration"):
        PgVector()
