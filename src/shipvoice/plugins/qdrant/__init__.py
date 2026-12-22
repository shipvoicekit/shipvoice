"""QdrantStore: the Qdrant adapter. It creates its collection and owns embedding."""

import uuid
from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.features.knowledge import Document, RetrievedChunk
from shipvoice.sdk.secrets import reveal


def _client_factory(settings: Any):
    require("qdrant", "Qdrant", "qdrant_client")
    from qdrant_client import AsyncQdrantClient  # lazy: optional dep

    return AsyncQdrantClient(
        url=settings.qdrant_url, api_key=reveal(settings.qdrant_api_key) or None
    )


class QdrantStore:
    def __init__(self, settings: Any) -> None:
        self._settings = settings
        if not settings.qdrant_url:
            raise ValueError(
                "Problem: QdrantStore selected but SHIPVOICE_QDRANT_URL is blank.\n"
                "Cause: the adapter cannot reach a Qdrant instance without a URL.\n"
                "Fix: set SHIPVOICE_QDRANT_URL (and SHIPVOICE_QDRANT_API_KEY for cloud)."
            )
        if not reveal(settings.openai_api_key):
            raise ValueError(
                "Problem: QdrantStore selected but OPENAI_API_KEY is blank.\n"
                "Cause: the adapter embeds via OpenAI, so without a key it fails "
                "opaquely on the first index or query.\n"
                "Fix: set OPENAI_API_KEY (the embedding client key)."
            )

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        require("qdrant", "Qdrant", "openai")
        from openai import AsyncOpenAI  # lazy: optional dep

        client = AsyncOpenAI(api_key=reveal(self._settings.openai_api_key))
        resp = await client.embeddings.create(
            model=self._settings.embedding_model, input=texts
        )
        return [d.embedding for d in resp.data]

    async def index(self, collection: str, docs: list[Document]) -> int:
        client = _client_factory(self._settings)
        if not await client.collection_exists(collection):
            await client.create_collection(
                collection_name=collection,
                vectors_config={
                    "size": self._settings.embedding_dim,
                    "distance": "Cosine",
                },
            )
        vectors = await self._embed([d.text for d in docs])
        points = [
            {
                "id": d.id or str(uuid.uuid4()),
                "vector": v,
                "payload": {"text": d.text, "metadata": d.metadata},
            }
            for d, v in zip(docs, vectors, strict=True)
        ]
        await client.upsert(collection_name=collection, points=points)
        return len(points)

    async def query(
        self, collection: str, text: str, top_k: int = 5
    ) -> list[RetrievedChunk]:
        client = _client_factory(self._settings)
        query_vector = (await self._embed([text]))[0]
        result = await client.query_points(
            collection_name=collection,
            query=query_vector,
            limit=top_k,
            with_payload=True,
        )
        return [
            RetrievedChunk(
                id=str(p.id),
                text=p.payload.get("text", ""),
                score=p.score,
                metadata=p.payload.get("metadata", {}),
            )
            for p in result.points
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        client = _client_factory(self._settings)
        await client.delete(collection_name=collection, points_selector=ids)


plugin = Feature(
    "knowledge",
    "qdrant",
    QdrantStore,
    credentials=("SHIPVOICE_QDRANT_URL", "OPENAI_API_KEY"),
)
