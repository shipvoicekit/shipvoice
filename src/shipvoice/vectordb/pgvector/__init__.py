"""pgvector as a VectorDB: your agent's own vector database, in Postgres.

    from shipvoice.vectordb.pgvector import PgVector

    db = PgVector()          # SHIPVOICE_VECTOR_DATABASE_URL
    db = PgVector(dsn="postgresql://...")

Make its table once, before first use:

    python -m shipvoice.vectordb.pgvector.migration

Vectors go to Postgres as text with a ::vector cast, so the pgvector Python
package is not needed; asyncpg is.
"""

from __future__ import annotations

import json
import os
from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.secrets import reveal
from shipvoice.vectordb import (
    Document,
    Embed,
    OpenAIEmbedding,
    RetrievedChunk,
    VectorDB,
)

TABLE = "rag_chunks"

_NEEDS_URL = (
    "pgvector needs its database: pass dsn=, or set SHIPVOICE_VECTOR_DATABASE_URL, "
    "then run python -m shipvoice.vectordb.pgvector.migration once."
)


async def _connect(dsn: str) -> Any:
    require("pgvector", "pgvector", "asyncpg")
    import asyncpg

    return await asyncpg.connect(dsn)


def _metadata(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else json.loads(value)


class PgVector(VectorDB):
    def __init__(self, dsn: str | None = None, *, embed: Embed | None = None) -> None:
        super().__init__(embed=embed)
        self._dsn = dsn or os.environ.get("SHIPVOICE_VECTOR_DATABASE_URL", "")
        if not self._dsn:
            raise ValueError(_NEEDS_URL)

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        rows = [
            (d.id, collection, d.text, json.dumps(d.metadata), str(v))
            for d, v in zip(docs, vectors, strict=True)
        ]
        conn = await _connect(self._dsn)
        try:
            await conn.executemany(
                f"INSERT INTO {TABLE} (id, collection, content, metadata, embedding) "
                "VALUES ($1, $2, $3, $4, $5::vector) "
                "ON CONFLICT (collection, id) DO UPDATE SET "
                "content = EXCLUDED.content, metadata = EXCLUDED.metadata, "
                "embedding = EXCLUDED.embedding",
                rows,
            )
        finally:
            await conn.close()

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        conn = await _connect(self._dsn)
        try:
            records = await conn.fetch(
                "SELECT id, content, metadata, "
                "1 - (embedding <=> $1::vector) AS score "
                f"FROM {TABLE} WHERE collection = $2 AND metadata @> $4::jsonb "
                "ORDER BY embedding <=> $1::vector LIMIT $3",
                str(vector),
                collection,
                top_k,
                json.dumps(where),
            )
        finally:
            await conn.close()
        return [
            RetrievedChunk(
                id=r["id"],
                text=r["content"],
                score=float(r["score"]),
                metadata=_metadata(r["metadata"]),
            )
            for r in records
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        if not ids:
            return
        conn = await _connect(self._dsn)
        try:
            await conn.execute(
                f"DELETE FROM {TABLE} WHERE collection = $1 AND id = ANY($2)",
                collection,
                ids,
            )
        finally:
            await conn.close()

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        conn = await _connect(self._dsn)
        try:
            records = await conn.fetch(
                f"SELECT id, metadata FROM {TABLE} WHERE collection = $1", collection
            )
        finally:
            await conn.close()
        return {r["id"]: _metadata(r["metadata"]) for r in records}


def from_settings(settings: Any) -> PgVector:
    """The knowledge.pgvector plugin: pgvector from a ShipVoice install's
    settings (vector_database_url, openai_api_key, embedding_model)."""
    dsn = reveal(settings.vector_database_url)
    if not dsn:
        raise ValueError(
            "Problem: pgvector selected but SHIPVOICE_VECTOR_DATABASE_URL is blank.\n"
            "Cause: the agent's vector database is separate from the backend "
            "Postgres and needs its own connection string.\n"
            "Fix: provision a Postgres with pgvector, set "
            "SHIPVOICE_VECTOR_DATABASE_URL, and run "
            "python -m shipvoice.vectordb.pgvector.migration."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: pgvector selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return PgVector(
        dsn=dsn, embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key)
    )


plugin = Feature(
    "knowledge",
    "pgvector",
    from_settings,
    credentials=("SHIPVOICE_VECTOR_DATABASE_URL", "OPENAI_API_KEY"),
)

__all__ = ["TABLE", "PgVector", "from_settings", "plugin"]
