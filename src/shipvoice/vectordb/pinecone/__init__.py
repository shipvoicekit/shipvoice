"""Pinecone as a VectorDB: an index in your own Pinecone project, with your key.

    from shipvoice.vectordb.pinecone import Pinecone

    db = Pinecone()          # SHIPVOICE_PINECONE_API_KEY, SHIPVOICE_PINECONE_INDEX
    db = Pinecone(api_key="...", index="knowledge")

One index holds every collection: each collection is a namespace in it, so one
client's documents never mix with another's. If the index does not exist, the
first write makes it: a managed index on AWS us-east-1 (or the cloud and region
you pass), with a dense `vector` field sized to the embedding (cosine) and a
full-text `text` field. An index you made yourself works too, as long as it
was made with a schema (Pinecone's 2026-07 API) and has one dense vector field.

Pinecone document ids must be ASCII, and a document's id is any text, so each
Pinecone id is a UUID made from the document's id, and the document's own id
rides in the document. The document's metadata is kept whole as JSON, so it
reads back exactly as written, and its plain values are also copied beside it,
where `where` filters on them.
"""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.secrets import reveal
from shipvoice.vectordb import (
    Document,
    Embed,
    EmbeddingMismatch,
    OpenAIEmbedding,
    RetrievedChunk,
    VectorDB,
)

# Pinecone ids are UUIDs derived from document ids in this namespace.
_IDS = uuid.UUID("2b7e1c94-6f0a-4d8e-a1b3-9c5d7e2f4a60")

#: The fields of an index this module makes.
VECTOR = "vector"
TEXT = "text"
#: The document's own id and its whole metadata, beside its plain values.
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"

#: How many documents one upsert, fetch or delete request carries.
BATCH = 50
#: How many ids one page of `stored` lists.
PAGE = 100


def _pinecone_id(doc_id: str) -> str:
    return str(uuid.uuid5(_IDS, doc_id))


def _plain(value: Any) -> bool:
    """A value Pinecone filters on: text, a number, a boolean, a list of text."""
    if isinstance(value, bool | int | float | str):
        return True
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _kind(field: Any) -> str:
    """A schema field's type, such as "dense_vector", as the API names it."""
    config = getattr(field, "__struct_config__", None)
    return str(getattr(config, "tag", "") or getattr(field, "type", ""))


def _metadata(doc: Any) -> dict[str, Any]:
    raw = doc.get(METADATA)
    return json.loads(raw) if isinstance(raw, str) else {}


class Pinecone(VectorDB):
    def __init__(
        self,
        api_key: str | None = None,
        index: str | None = None,
        *,
        cloud: str = "aws",
        region: str = "us-east-1",
        embed: Embed | None = None,
        client: Any = None,
    ) -> None:
        """`index` is the index's name; `cloud` and `region` place it when
        the first write makes it. `client` is an AsyncPinecone, for tests."""
        super().__init__(embed=embed)
        self._api_key = (
            api_key
            or os.environ.get("SHIPVOICE_PINECONE_API_KEY")
            or os.environ.get("PINECONE_API_KEY", "")
        )
        self.index_name = index or os.environ.get("SHIPVOICE_PINECONE_INDEX", "")
        if client is None and not self._api_key:
            raise ValueError(
                "Pinecone needs your API key: pass api_key=, or set "
                "SHIPVOICE_PINECONE_API_KEY."
            )
        if not self.index_name:
            raise ValueError(
                "Pinecone needs an index name: pass index=, or set "
                "SHIPVOICE_PINECONE_INDEX. The first write makes the index."
            )
        self.cloud = cloud
        self.region = region
        self._client_obj = client
        self._index_obj: Any = None
        self._vector_field = VECTOR
        self._text_field = TEXT
        self._dimension: int | None = None

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            require("pinecone", "Pinecone", "pinecone")
            from pinecone import AsyncPinecone

            self._client_obj = AsyncPinecone(api_key=self._api_key)
        return self._client_obj

    async def _index(self, size: int | None = None) -> Any:
        """The index's data-plane client, or None when the index does not exist
        yet. With `size`, a missing index is made for vectors of that size."""
        if self._index_obj is not None:
            return self._index_obj
        indexes = self._client.indexes
        if not await indexes.exists(self.index_name):
            if size is None:
                return None
            await indexes.create(
                name=self.index_name,
                schema={
                    "fields": {
                        VECTOR: {
                            "type": "dense_vector",
                            "dimension": size,
                            "metric": "cosine",
                        },
                        TEXT: {"type": "string", "full_text_search": {}},
                    }
                },
                deployment={
                    "deployment_type": "managed",
                    "cloud": self.cloud,
                    "region": self.region,
                },
            )
        described = await indexes.describe(self.index_name)
        self._read_schema(described)
        self._index_obj = await self._client.index(host=described.host)
        return self._index_obj

    def _read_schema(self, described: Any) -> None:
        dense = [
            (name, f)
            for name, f in described.schema.fields.items()
            if _kind(f) == "dense_vector"
        ]
        if len(dense) != 1:
            raise ValueError(
                f"Pinecone index {self.index_name!r} needs exactly one dense "
                f"vector field, and has {len(dense)}; use an index ShipVoice "
                "makes, or one with a single dense_vector field."
            )
        self._vector_field, field = dense[0]
        self._dimension = field.dimension
        texts = [
            name
            for name, f in described.schema.fields.items()
            if _kind(f) == "string" and getattr(f, "full_text_search", None) is not None
        ]
        self._text_field = texts[0] if texts else TEXT

    def _fits(self, size: int) -> None:
        if self._dimension and self._dimension != size:
            raise EmbeddingMismatch(
                f"Pinecone index {self.index_name!r} holds vectors of "
                f"{self._dimension} numbers, and the embedding makes {size}; use "
                f"an index of dimension {size}, or an embedding of size "
                f"{self._dimension}"
            )

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        index = await self._index(len(vectors[0]))
        self._fits(len(vectors[0]))
        taken = {self._vector_field, self._text_field, DOC_ID, METADATA}
        records = [
            {
                **{
                    k: m
                    for k, m in d.metadata.items()
                    if _plain(m) and k not in taken and not k.startswith("_")
                },
                "_id": _pinecone_id(d.id),
                self._vector_field: v,
                self._text_field: d.text,
                DOC_ID: d.id,
                METADATA: json.dumps(d.metadata),
            }
            for d, v in zip(docs, vectors, strict=True)
        ]
        for i in range(0, len(records), BATCH):
            await index.documents.upsert(
                namespace=collection, documents=records[i : i + BATCH]
            )

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        index = await self._index()
        if index is None:
            return []
        self._fits(len(vector))
        result = await index.documents.search(
            namespace=collection,
            score_by=[
                {"type": "dense_vector", "field": self._vector_field, "values": vector}
            ],
            top_k=top_k,
            include_fields=[self._text_field, DOC_ID, METADATA],
            filter={k: {"$eq": v} for k, v in where.items()} or None,
        )
        return [
            RetrievedChunk(
                id=str(m.get(DOC_ID) or m.id),
                text=str(m.get(self._text_field) or ""),
                score=float(m.score or 0.0),
                metadata=_metadata(m),
            )
            for m in result.matches
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        if not ids:
            return
        index = await self._index()
        if index is None:
            return
        pinecone_ids = [_pinecone_id(i) for i in ids]
        for i in range(0, len(pinecone_ids), BATCH):
            await index.documents.delete(
                namespace=collection, ids=pinecone_ids[i : i + BATCH]
            )

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        index = await self._index()
        if index is None:
            return {}
        ids = [
            entry.id
            async for entry in index.documents.list(namespace=collection, limit=PAGE)
        ]
        found: dict[str, dict[str, Any]] = {}
        for i in range(0, len(ids), BATCH):
            fetched = await index.documents.fetch(
                namespace=collection,
                ids=ids[i : i + BATCH],
                include_fields=[DOC_ID, METADATA],
            )
            for pid, doc in fetched.documents.items():
                found[str(doc.get(DOC_ID) or pid)] = _metadata(doc)
        return found


def from_settings(settings: Any) -> Pinecone:
    """The knowledge.pinecone plugin: Pinecone from a ShipVoice install's
    settings (pinecone_api_key, pinecone_index, openai_api_key,
    embedding_model)."""
    api_key = reveal(settings.pinecone_api_key)
    if not api_key:
        raise ValueError(
            "Problem: Pinecone selected but SHIPVOICE_PINECONE_API_KEY is blank.\n"
            "Cause: ShipVoice reaches your Pinecone project with your API key.\n"
            "Fix: copy an API key from app.pinecone.io and set "
            "SHIPVOICE_PINECONE_API_KEY."
        )
    if not settings.pinecone_index:
        raise ValueError(
            "Problem: Pinecone selected but SHIPVOICE_PINECONE_INDEX is blank.\n"
            "Cause: ShipVoice keeps knowledge in one index, one namespace per "
            "client.\n"
            "Fix: set SHIPVOICE_PINECONE_INDEX to a name such as knowledge; the "
            "first sync makes the index."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Pinecone selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return Pinecone(
        api_key=api_key,
        index=settings.pinecone_index,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "pinecone",
    from_settings,
    credentials=(
        "SHIPVOICE_PINECONE_API_KEY",
        "SHIPVOICE_PINECONE_INDEX",
        "OPENAI_API_KEY",
    ),
)

__all__ = ["Pinecone", "from_settings", "plugin"]
