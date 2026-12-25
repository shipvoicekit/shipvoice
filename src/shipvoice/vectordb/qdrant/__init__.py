"""Qdrant as a VectorDB: Qdrant Cloud or your own server.

    from shipvoice.vectordb.qdrant import Qdrant

    db = Qdrant()            # SHIPVOICE_QDRANT_URL, SHIPVOICE_QDRANT_API_KEY
    db = Qdrant(url="http://localhost:6333")

A collection is made on first write, sized to the embedding. Qdrant takes only
a UUID or a whole number as a point's id, and a document's id is any text, so
each point's id is a UUID made from the document's id, and the document's own
id rides in the point's payload.

Qdrant Cloud refuses a filter on a key with no index, so a write first makes an
index for each key in `filters`: the ones Knowledge filters on, and any you add.
"""

from __future__ import annotations

import os
import uuid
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

# Point ids are UUIDs derived from document ids in this namespace.
_POINTS = uuid.UUID("8f6a3c52-3c1e-4c55-9c2b-5d2f0e7a1b44")

#: The metadata keys a search may filter on, each given an index.
FILTERS = ("source", "item", "parent")

#: How many points one scroll of `stored` reads.
PAGE = 256


def _point_id(doc_id: str) -> str:
    return str(uuid.uuid5(_POINTS, doc_id))


class Qdrant(VectorDB):
    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        *,
        embed: Embed | None = None,
        filters: tuple[str, ...] = FILTERS,
        client: Any = None,
    ) -> None:
        """`filters` are the metadata keys a search may filter on. Name yours
        beside the default ones if you search with `where` on another key."""
        super().__init__(embed=embed)
        self.filters = tuple(filters)
        self._indexed: set[str] = set()
        self.url = url or os.environ.get("SHIPVOICE_QDRANT_URL", "")
        if not self.url and client is None:
            raise ValueError(
                "Qdrant needs its URL: pass url=, or set SHIPVOICE_QDRANT_URL "
                "(and SHIPVOICE_QDRANT_API_KEY for Qdrant Cloud)."
            )
        self._api_key = api_key or os.environ.get("SHIPVOICE_QDRANT_API_KEY") or None
        self._client_obj = client

    @property
    def _client(self) -> Any:
        """One Qdrant client per database, made on first use."""
        if self._client_obj is None:
            require("qdrant", "Qdrant", "qdrant_client")
            from qdrant_client import AsyncQdrantClient

            self._client_obj = AsyncQdrantClient(url=self.url, api_key=self._api_key)
        return self._client_obj

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        client = self._client
        from qdrant_client import models

        if not await client.collection_exists(collection):
            await client.create_collection(
                collection_name=collection,
                vectors_config=models.VectorParams(
                    size=len(vectors[0]), distance=models.Distance.COSINE
                ),
            )
        if collection not in self._indexed:
            # Asking again for an index that is there changes nothing.
            for key in self.filters:
                await client.create_payload_index(
                    collection_name=collection,
                    field_name=f"metadata.{key}",
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )
            self._indexed.add(collection)
        points = [
            models.PointStruct(
                id=_point_id(d.id),
                vector=v,
                payload={"id": d.id, "text": d.text, "metadata": d.metadata},
            )
            for d, v in zip(docs, vectors, strict=True)
        ]
        await client.upsert(collection_name=collection, points=points)

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        client = self._client
        if not await client.collection_exists(collection):
            return []
        from qdrant_client import models

        flt = (
            models.Filter(
                must=[
                    models.FieldCondition(
                        key=f"metadata.{k}", match=models.MatchValue(value=v)
                    )
                    for k, v in where.items()
                ]
            )
            if where
            else None
        )
        result = await client.query_points(
            collection_name=collection,
            query=vector,
            query_filter=flt,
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
        if not ids:
            return
        client = self._client
        if not await client.collection_exists(collection):
            return
        await client.delete(
            collection_name=collection, points_selector=[_point_id(i) for i in ids]
        )

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        client = self._client
        if not await client.collection_exists(collection):
            return {}
        found: dict[str, dict[str, Any]] = {}
        offset: Any = None
        while True:
            points, offset = await client.scroll(
                collection_name=collection,
                limit=PAGE,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for p in points:
                found[str(p.payload.get("id", p.id))] = p.payload.get("metadata", {})
            if offset is None:
                return found


def from_settings(settings: Any) -> Qdrant:
    """The knowledge.qdrant plugin: Qdrant from a ShipVoice install's settings
    (qdrant_url, qdrant_api_key, openai_api_key, embedding_model)."""
    if not settings.qdrant_url:
        raise ValueError(
            "Problem: Qdrant selected but SHIPVOICE_QDRANT_URL is blank.\n"
            "Cause: ShipVoice cannot reach a Qdrant instance without a URL.\n"
            "Fix: set SHIPVOICE_QDRANT_URL (and SHIPVOICE_QDRANT_API_KEY for cloud)."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Qdrant selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return Qdrant(
        url=settings.qdrant_url,
        api_key=reveal(settings.qdrant_api_key) or None,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "qdrant",
    from_settings,
    credentials=("SHIPVOICE_QDRANT_URL", "OPENAI_API_KEY"),
)

__all__ = ["Qdrant", "from_settings", "plugin"]
