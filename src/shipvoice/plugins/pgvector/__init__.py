"""PgvectorStore: the agent's own vector database, in Postgres.

The agent owns this database and its migration. The adapter owns embedding.
"""

import json
from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.features.knowledge import Document, RetrievedChunk
from shipvoice.sdk.secrets import reveal

_TABLE = "rag_chunks"


async def _connect(dsn: str):
    require("pgvector", "pgvector", "asyncpg")
    import asyncpg  # lazy: optional dep

    return await asyncpg.connect(dsn)


class PgvectorStore:
    def __init__(self, settings: Any) -> None:
        self._settings = settings
        if not reveal(settings.vector_database_url):
            raise ValueError(
                "Problem: PgvectorStore selected but SHIPVOICE_VECTOR_DATABASE_URL "
                "is blank.\n"
                "Cause: the agent's vector DB is separate from the backend Postgres "
                "and needs its own connection string.\n"
                "Fix: provision a Postgres with pgvector, set "
                "SHIPVOICE_VECTOR_DATABASE_URL, and run scripts/migrate_vector_db.py."
            )
        if not reveal(settings.openai_api_key):
            raise ValueError(
                "Problem: PgvectorStore selected but OPENAI_API_KEY is blank.\n"
                "Cause: the adapter embeds via OpenAI, so without a key it fails "
                "opaquely on the first index or query.\n"
                "Fix: set OPENAI_API_KEY (the embedding client key)."
            )

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        require("pgvector", "pgvector", "openai")
        from openai import AsyncOpenAI  # lazy: optional dep

        client = AsyncOpenAI(api_key=reveal(self._settings.openai_api_key))
        resp = await client.embeddings.create(
            model=self._settings.embedding_model, input=texts
        )
        return [d.embedding for d in resp.data]

    async def index(self, collection: str, docs: list[Document]) -> int:
        vectors = await self._embed([d.text for d in docs])
        rows = [
            (d.id, collection, d.text, json.dumps(d.metadata), str(v))
            for d, v in zip(docs, vectors, strict=True)
        ]
        conn = await _connect(reveal(self._settings.vector_database_url))
        try:
            # The ::vector cast lets asyncpg send plain text, so no pgvector
            # Python package is needed.
            await conn.executemany(
                f"INSERT INTO {_TABLE} (id, collection, content, metadata, embedding) "
                "VALUES ($1, $2, $3, $4, $5::vector) "
                "ON CONFLICT (collection, id) DO UPDATE SET "
                "content = EXCLUDED.content, metadata = EXCLUDED.metadata, "
                "embedding = EXCLUDED.embedding",
                rows,
            )
        finally:
            await conn.close()
        return len(rows)

    async def query(
        self, collection: str, text: str, top_k: int = 5
    ) -> list[RetrievedChunk]:
        query_vector = str((await self._embed([text]))[0])
        conn = await _connect(reveal(self._settings.vector_database_url))
        try:
            records = await conn.fetch(
                "SELECT id, content, metadata, "
                "1 - (embedding <=> $1::vector) AS score "
                f"FROM {_TABLE} WHERE collection = $2 "
                "ORDER BY embedding <=> $1::vector LIMIT $3",
                query_vector,
                collection,
                top_k,
            )
        finally:
            await conn.close()
        return [
            RetrievedChunk(
                id=r["id"],
                text=r["content"],
                score=float(r["score"]),
                metadata=(
                    r["metadata"]
                    if isinstance(r["metadata"], dict)
                    else json.loads(r["metadata"])
                ),
            )
            for r in records
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        conn = await _connect(reveal(self._settings.vector_database_url))
        try:
            await conn.execute(
                f"DELETE FROM {_TABLE} WHERE collection = $1 AND id = ANY($2)",
                collection,
                ids,
            )
        finally:
            await conn.close()


plugin = Feature(
    "knowledge",
    "pgvector",
    PgvectorStore,
    credentials=("SHIPVOICE_VECTOR_DATABASE_URL", "OPENAI_API_KEY"),
)
