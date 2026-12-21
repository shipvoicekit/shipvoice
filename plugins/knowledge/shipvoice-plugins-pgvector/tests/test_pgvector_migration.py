"""The vector migration creates the extension, the table and the index, and
can run more than once."""

import asyncio

import shipvoice.plugins.knowledge.pgvector.migration as mig
from shipvoice.sdk.testing import settings


def Settings(**values):
    """The install's settings a ShipVoice worker passes, with its defaults."""
    return settings(**{**dict(vector_database_url="", embedding_dim=1536), **values})


def test_migration_emits_extension_table_and_ann_index_with_fixed_dim(monkeypatch):
    executed = []

    class FakeConn:
        async def execute(self, sql, *args):
            executed.append(sql)

        async def close(self):
            executed.append("CLOSED")

    async def fake_connect(dsn):
        assert dsn == "postgresql://u:p@h:5432/rag"
        return FakeConn()

    monkeypatch.setattr(mig, "_connect", fake_connect)
    settings = Settings(
        vector_database_url="postgresql://u:p@h:5432/rag", embedding_dim=1536
    )
    asyncio.run(mig.migrate(settings))

    joined = "\n".join(executed)
    assert "CREATE EXTENSION IF NOT EXISTS vector" in joined
    assert "vector(1536)" in joined  # fixed SHIPVOICE_EMBEDDING_DIM
    assert "CREATE TABLE IF NOT EXISTS" in joined
    assert "USING hnsw" in joined  # ANN index, idempotent
    assert "CREATE INDEX IF NOT EXISTS" in joined
    assert "CLOSED" in executed  # connection is always closed


def test_migration_refuses_blank_url():
    import pytest

    with pytest.raises(ValueError) as exc:
        asyncio.run(mig.migrate(Settings(vector_database_url="")))
    assert "SHIPVOICE_VECTOR_DATABASE_URL" in str(exc.value)
