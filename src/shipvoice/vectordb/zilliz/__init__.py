"""Zilliz Cloud as a VectorDB: a collection in your own Zilliz Cloud cluster.

    from shipvoice.vectordb.zilliz import Zilliz

    db = Zilliz()            # SHIPVOICE_ZILLIZ_URI, SHIPVOICE_ZILLIZ_TOKEN
    db = Zilliz(uri="https://in03-....zillizcloud.com", token="...")

One Milvus collection (`shipvoice_knowledge` unless you name another) holds
every ShipVoice collection. Each row carries its ShipVoice collection in a
`tenant` field that is the collection's partition key, which is how Zilliz
keeps many tenants in one collection, and every read and delete is limited to
one tenant. The first write makes the collection: a cosine AUTOINDEX on the
vector, sized to the embedding, with dynamic fields for the metadata.

It talks to the cluster with pymilvus's MilvusClient, run off the event loop,
the client that also serves Milvus Lite, so the same code is tested on a local
Milvus Lite file. Any Milvus 2.5 or later works too: pass its uri and token.

Each row's key is a UUID made from its tenant and the document's id, and the
document's own id rides in the row. The document's metadata is kept whole as
JSON, so it reads back exactly as written, and its plain values are also
copied into dynamic fields, where `where` filters on them.
"""

from __future__ import annotations

import asyncio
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

# Row keys are UUIDs derived from the tenant and document id in this namespace.
_IDS = uuid.UUID("9e3b5d7f-2a4c-4e6a-8b0d-3c5e7f9a1b24")

#: The Milvus collection this module makes when you name none.
COLLECTION = "shipvoice_knowledge"
#: The fields this module writes, beside the plain metadata values.
KEY = "pk"
TENANT = "tenant"
VECTOR = "vector"
TEXT = "text"
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"

#: The longest text a VARCHAR field holds, in bytes.
LONGEST = 65535
#: How many rows one upsert carries, and one page of `stored` reads.
BATCH = 500
PAGE = 1000

_RESERVED = {KEY, TENANT, VECTOR, TEXT, DOC_ID, METADATA, "$meta", "id"}


def _key(tenant: str, doc_id: str) -> str:
    return str(uuid.uuid5(_IDS, f"{tenant}\x00{doc_id}"))


def _literal(value: Any) -> str:
    """A value written into a Milvus filter expression."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    return json.dumps(str(value))


def _plain(key: str, value: Any) -> bool:
    """A metadata value copied into a dynamic field, where `where` filters on
    it: text, a number or a boolean."""
    if key in _RESERVED or not key or key.startswith("$"):
        return False
    return isinstance(value, bool | int | float | str)


def _metadata(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get(METADATA)
    return json.loads(raw) if isinstance(raw, str) else {}


class Zilliz(VectorDB):
    def __init__(
        self,
        uri: str | None = None,
        token: str | None = None,
        *,
        collection: str = COLLECTION,
        embed: Embed | None = None,
        client: Any = None,
    ) -> None:
        """`uri` is the cluster's public endpoint and `token` its API key,
        both from the Zilliz Cloud console. `collection` is the Milvus
        collection every ShipVoice collection is a tenant of. `client` is a
        MilvusClient, for tests and for a Milvus you reach another way."""
        super().__init__(embed=embed)
        self.uri = uri or os.environ.get("SHIPVOICE_ZILLIZ_URI", "")
        self._token = token or os.environ.get("SHIPVOICE_ZILLIZ_TOKEN", "")
        if client is None and not self.uri:
            raise ValueError(
                "Zilliz needs your cluster's public endpoint: pass uri=, or set "
                "SHIPVOICE_ZILLIZ_URI."
            )
        if client is None and not self._token:
            raise ValueError(
                "Zilliz needs your cluster's API key: pass token=, or set "
                "SHIPVOICE_ZILLIZ_TOKEN."
            )
        self.collection_name = collection
        self._client_obj = client
        self._dimension: int | None = None
        self._lock = asyncio.Lock()

    def _client(self) -> Any:
        if self._client_obj is None:
            require("zilliz", "Zilliz", "pymilvus")
            from pymilvus import MilvusClient

            self._client_obj = MilvusClient(uri=self.uri, token=self._token)
        return self._client_obj

    async def _run(self, method: str, *args: Any, **kwargs: Any) -> Any:
        """Call a MilvusClient method off the event loop."""
        client = await asyncio.to_thread(self._client)
        return await asyncio.to_thread(getattr(client, method), *args, **kwargs)

    async def close(self) -> None:
        """Close the connection to the cluster."""
        if self._client_obj is not None:
            await asyncio.to_thread(self._client_obj.close)

    async def _ready(self, size: int | None = None) -> bool:
        """Whether the collection exists. With `size`, a missing one is made
        for vectors of that size; an existing one must hold that size."""
        if self._dimension is None:
            async with self._lock:
                if self._dimension is None:
                    if await self._run("has_collection", self.collection_name):
                        self._dimension = await self._read_dimension()
                    elif size is not None:
                        await self._make(size)
                        self._dimension = size
        if self._dimension is None:
            return False
        if size is not None and size != self._dimension:
            raise EmbeddingMismatch(
                f"Zilliz collection {self.collection_name!r} holds vectors of "
                f"{self._dimension} numbers, and the embedding makes {size}; use "
                f"another collection, or an embedding of size {self._dimension}"
            )
        return True

    async def _read_dimension(self) -> int:
        described = await self._run("describe_collection", self.collection_name)
        for f in described["fields"]:
            if f["name"] == VECTOR:
                return int(f["params"]["dim"])
        raise ValueError(
            f"Zilliz collection {self.collection_name!r} has no {VECTOR!r} field; "
            "use a collection ShipVoice makes"
        )

    async def _make(self, size: int) -> None:
        from pymilvus import DataType, MilvusClient

        schema = MilvusClient.create_schema(enable_dynamic_field=True)
        schema.add_field(KEY, DataType.VARCHAR, is_primary=True, max_length=36)
        schema.add_field(
            TENANT, DataType.VARCHAR, max_length=512, is_partition_key=True
        )
        schema.add_field(VECTOR, DataType.FLOAT_VECTOR, dim=size)
        schema.add_field(TEXT, DataType.VARCHAR, max_length=LONGEST)
        schema.add_field(DOC_ID, DataType.VARCHAR, max_length=LONGEST)
        schema.add_field(METADATA, DataType.VARCHAR, max_length=LONGEST)
        client = self._client()
        index = client.prepare_index_params()
        index.add_index(field_name=VECTOR, index_type="AUTOINDEX", metric_type="COSINE")
        await self._run(
            "create_collection",
            self.collection_name,
            schema=schema,
            index_params=index,
        )

    def _scope(self, collection: str, where: dict[str, Any] | None = None) -> str:
        parts = [f"{TENANT} == {_literal(collection)}"]
        for key, value in (where or {}).items():
            parts.append(f"$meta[{json.dumps(key)}] == {_literal(value)}")
        return " and ".join(parts)

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        await self._ready(len(vectors[0]))
        rows = []
        for d, v in zip(docs, vectors, strict=True):
            meta = json.dumps(d.metadata)
            if len(d.text.encode()) > LONGEST or len(meta.encode()) > LONGEST:
                raise ValueError(
                    f"document {d.id!r} is longer than the {LONGEST} bytes a "
                    "Zilliz text field holds; split it into smaller parts"
                )
            rows.append(
                {
                    **{k: m for k, m in d.metadata.items() if _plain(k, m)},
                    KEY: _key(collection, d.id),
                    TENANT: collection,
                    VECTOR: v,
                    TEXT: d.text,
                    DOC_ID: d.id,
                    METADATA: meta,
                }
            )
        for i in range(0, len(rows), BATCH):
            await self._run("upsert", self.collection_name, rows[i : i + BATCH])

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        if not await self._ready():
            return []
        await self._ready(len(vector))
        (hits,) = await self._run(
            "search",
            self.collection_name,
            data=[vector],
            limit=top_k,
            filter=self._scope(collection, where),
            output_fields=[TEXT, DOC_ID, METADATA],
            consistency_level="Strong",
        )
        return [
            RetrievedChunk(
                id=str(h["entity"].get(DOC_ID)),
                text=str(h["entity"].get(TEXT) or ""),
                score=float(h["distance"]),
                metadata=_metadata(h["entity"]),
            )
            for h in hits
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        if not ids or not await self._ready():
            return
        keys = [_key(collection, i) for i in ids]
        for i in range(0, len(keys), BATCH):
            listed = ", ".join(json.dumps(k) for k in keys[i : i + BATCH])
            await self._run(
                "delete",
                self.collection_name,
                filter=f"{self._scope(collection)} and {KEY} in [{listed}]",
            )

    async def drop(self, collection: str) -> None:
        """Remove everything stored for this collection at once."""
        if await self._ready():
            await self._run(
                "delete", self.collection_name, filter=self._scope(collection)
            )

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        if not await self._ready():
            return {}
        return await asyncio.to_thread(self._stored, collection)

    def _stored(self, collection: str) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        pages = self._client().query_iterator(
            self.collection_name,
            batch_size=PAGE,
            filter=self._scope(collection),
            output_fields=[DOC_ID, METADATA],
        )
        try:
            while rows := pages.next():
                for row in rows:
                    found[str(row[DOC_ID])] = _metadata(row)
        finally:
            pages.close()
        return found


def from_settings(settings: Any) -> Zilliz:
    """The knowledge.zilliz plugin: Zilliz from a ShipVoice install's settings
    (zilliz_uri, zilliz_token, openai_api_key, embedding_model)."""
    if not settings.zilliz_uri:
        raise ValueError(
            "Problem: Zilliz selected but SHIPVOICE_ZILLIZ_URI is blank.\n"
            "Cause: ShipVoice keeps knowledge in your own Zilliz Cloud cluster.\n"
            "Fix: copy the cluster's public endpoint from cloud.zilliz.com and "
            "set SHIPVOICE_ZILLIZ_URI."
        )
    token = reveal(settings.zilliz_token)
    if not token:
        raise ValueError(
            "Problem: Zilliz selected but SHIPVOICE_ZILLIZ_TOKEN is blank.\n"
            "Cause: ShipVoice reaches your cluster with its API key.\n"
            "Fix: copy an API key from cloud.zilliz.com and set "
            "SHIPVOICE_ZILLIZ_TOKEN."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Zilliz selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return Zilliz(
        uri=settings.zilliz_uri,
        token=token,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "zilliz",
    from_settings,
    credentials=("SHIPVOICE_ZILLIZ_URI", "SHIPVOICE_ZILLIZ_TOKEN", "OPENAI_API_KEY"),
)

__all__ = ["Zilliz", "from_settings", "plugin"]
