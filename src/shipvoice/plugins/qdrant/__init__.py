"""QdrantStore: the Qdrant adapter. It creates its collection and owns embedding.

Qdrant takes only a UUID or a whole number as a point's id, and a document's id
is any text, so each point's id is a UUID made from the document's id, and the
document's own id rides in the point's payload and comes back on a query.
"""

import uuid
from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.features.knowledge import Document, RetrievedChunk
from shipvoice.sdk.secrets import reveal

# Point ids are UUIDs derived from document ids in this namespace.
_POINTS = uuid.UUID("8f6a3c52-3c1e-4c55-9c2b-5d2f0e7a1b44")


def _point_id(doc_id: str) -> str:
    return str(uuid.uuid5(_POINTS, doc_id))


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
        self._client_obj: Any = None

    @property
    def _client(self) -> Any:
        """One Qdrant client per store, made on first use."""
        if self._client_obj is None:
            self._client_obj = _client_factory(self._settings)
        return self._client_obj

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        require("qdrant", "Qdrant", "openai")
        from openai import AsyncOpenAI  # lazy: optional dep

        client = AsyncOpenAI(api_key=reveal(self._settings.openai_api_key))
        resp = await client.embeddings.create(
            model=self._settings.embedding_model, input=texts
        )
        return [d.embedding for d in resp.data]

    async def index(self, collection: str, docs: list[Document]) -> int:
        client = self._client
        if not await client.collection_exists(collection):
            await client.create_collection(
                collection_name=collection,
                vectors_config={
                    "size": self._settings.embedding_dim,
                    "distance": "Cosine",
                },
            )
        vectors = await self._embed([d.text for d in docs])
        ids = [d.id or str(uuid.uuid4()) for d in docs]
        points = [
            {
                "id": _point_id(doc_id),
                "vector": v,
                "payload": {"id": doc_id, "text": d.text, "metadata": d.metadata},
            }
            for doc_id, d, v in zip(ids, docs, vectors, strict=True)
        ]
        await client.upsert(collection_name=collection, points=points)
        return len(points)

    async def query(
        self, collection: str, text: str, top_k: int = 5
    ) -> list[RetrievedChunk]:
        client = self._client
        query_vector = (await self._embed([text]))[0]
        result = await client.query_points(
            collection_name=collection,
            query=query_vector,
            limit=top_k,
            with_payload=True,
        )
        return [
            RetrievedChunk(
                id=str(p.payload.get("id", p.id)),
                text=p.payload.get("text", ""),
                score=p.score,
                metadata=p.payload.get("metadata", {}),
            )
            for p in result.points
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        client = self._client
        await client.delete(
            collection_name=collection, points_selector=[_point_id(i) for i in ids]
        )


plugin = Feature(
    "knowledge",
    "qdrant",
    QdrantStore,
    credentials=("SHIPVOICE_QDRANT_URL", "OPENAI_API_KEY"),
)
