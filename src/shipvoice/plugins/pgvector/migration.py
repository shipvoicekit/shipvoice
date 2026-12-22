"""The migration for the agent's own vector database.

Creates the vector extension, the table and its index. Safe to run on every boot.
"""

from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.secrets import reveal

_TABLE = "rag_chunks"


async def _connect(dsn: str):
    require("pgvector", "pgvector", "asyncpg")
    import asyncpg  # lazy: optional dep

    return await asyncpg.connect(dsn)


async def migrate(settings: Any) -> None:
    if not reveal(settings.vector_database_url):
        raise ValueError(
            "Problem: the vector migration needs SHIPVOICE_VECTOR_DATABASE_URL.\n"
            "Cause: the agent's vector DB is separate from the backend Postgres.\n"
            "Fix: set SHIPVOICE_VECTOR_DATABASE_URL to the agent-owned Postgres DSN."
        )
    dim = settings.embedding_dim
    conn = await _connect(reveal(settings.vector_database_url))
    try:
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await conn.execute(
            f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
            "  id text NOT NULL,"
            "  collection text NOT NULL,"
            "  content text NOT NULL,"
            "  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,"
            f"  embedding vector({dim}) NOT NULL,"
            "  PRIMARY KEY (collection, id)"
            ")"
        )
        await conn.execute(
            f"CREATE INDEX IF NOT EXISTS {_TABLE}_embedding_hnsw "
            f"ON {_TABLE} USING hnsw (embedding vector_cosine_ops)"
        )
    finally:
        await conn.close()


def main() -> int:
    """'uv run python -m shipvoice.plugins.pgvector.migration', once before use."""
    import asyncio
    import os
    from types import SimpleNamespace

    # The worker's own environment names, read without the worker's settings.
    settings = SimpleNamespace(
        vector_database_url=os.environ.get("SHIPVOICE_VECTOR_DATABASE_URL", ""),
        embedding_dim=int(os.environ.get("SHIPVOICE_EMBEDDING_DIM", "1536")),
    )
    asyncio.run(migrate(settings))
    print("Vector DB migration complete: extension, table, and ANN index are in place.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
