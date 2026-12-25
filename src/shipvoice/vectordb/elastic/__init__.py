"""Elastic Cloud as a VectorDB: an index in your own Elasticsearch deployment.

    from shipvoice.vectordb.elastic import Elastic

    db = Elastic()           # SHIPVOICE_ELASTIC_URL, SHIPVOICE_ELASTIC_API_KEY
    db = Elastic(url="https://my-project.es.us-east-1.aws.elastic.cloud", api_key="...")

One index (`shipvoice-knowledge` unless you name another) holds every
ShipVoice collection. Each document carries its ShipVoice collection in a
`tenant` keyword field, and every read, search and delete is limited to one
tenant. The first write makes the index: a `dense_vector` sized to the
embedding and compared by cosine, a `text` field for keyword search, and the
metadata's plain values as keywords. Elastic Cloud Hosted, Serverless and any
Elasticsearch 8.12 or later work the same way.

Each document's `_id` is a UUID made from its tenant and the document's id,
and the document's own id rides in it. The document's metadata is kept whole
as JSON, so it reads back exactly as written, and its plain values are also
copied under `meta`, where `where` filters on them.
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

# Document _ids are UUIDs derived from the tenant and document id here.
_IDS = uuid.UUID("6b8d0f2a-4c6e-4b7c-9d1f-5e7a9b1c3d46")

#: The index this module makes when you name none.
INDEX = "shipvoice-knowledge"
#: The fields this module writes.
TENANT = "tenant"
VECTOR = "vector"
TEXT = "text"
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"
META = "meta"

#: How many documents one bulk request carries, and one page of `stored` reads.
BATCH = 500
PAGE = 1000


def _key(tenant: str, doc_id: str) -> str:
    return str(uuid.uuid5(_IDS, f"{tenant}\x00{doc_id}"))


def _plain(key: str, value: Any) -> bool:
    """A metadata value copied under `meta`, where `where` filters on it."""
    if not key or key.startswith("_") or "." in key:
        return False
    return isinstance(value, bool | int | float | str)


def _metadata(source: dict[str, Any]) -> dict[str, Any]:
    raw = source.get(METADATA)
    return json.loads(raw) if isinstance(raw, str) else {}


class Elastic(VectorDB):
    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        *,
        index: str = INDEX,
        embed: Embed | None = None,
        client: Any = None,
    ) -> None:
        """`url` is the deployment's Elasticsearch endpoint and `api_key` an
        API key for it, both from the Elastic Cloud console. `index` is the
        index every ShipVoice collection is kept in. `client` is an
        AsyncElasticsearch, for tests."""
        super().__init__(embed=embed)
        self.url = url or os.environ.get("SHIPVOICE_ELASTIC_URL", "")
        self._api_key = api_key or os.environ.get("SHIPVOICE_ELASTIC_API_KEY", "")
        if client is None and not self.url:
            raise ValueError(
                "Elastic needs your deployment's Elasticsearch endpoint: pass "
                "url=, or set SHIPVOICE_ELASTIC_URL."
            )
        if client is None and not self._api_key:
            raise ValueError(
                "Elastic needs an API key for the deployment: pass api_key=, or "
                "set SHIPVOICE_ELASTIC_API_KEY."
            )
        self.index_name = index
        self._client_obj = client
        self._dimension: int | None = None

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            require("elastic", "Elastic", "elasticsearch")
            from elasticsearch import AsyncElasticsearch

            self._client_obj = AsyncElasticsearch(self.url, api_key=self._api_key)
        return self._client_obj

    async def close(self) -> None:
        """Close the client's connections."""
        if self._client_obj is not None:
            await self._client_obj.close()

    async def _ready(self, size: int | None = None) -> bool:
        """Whether the index exists. With `size`, a missing one is made for
        vectors of that size; an existing one must hold that size."""
        if self._dimension is None:
            from elasticsearch import NotFoundError

            try:
                mapping = await self._client.indices.get_mapping(index=self.index_name)
            except NotFoundError:
                if size is None:
                    return False
                await self._make(size)
                self._dimension = size
            else:
                (found,) = mapping.body.values()
                field = found["mappings"].get("properties", {}).get(VECTOR, {})
                if "dims" not in field:
                    raise ValueError(
                        f"Elasticsearch index {self.index_name!r} has no dense_vector "
                        f"{VECTOR!r} field; use an index ShipVoice makes"
                    )
                self._dimension = int(field["dims"])
        if size is not None and size != self._dimension:
            raise EmbeddingMismatch(
                f"Elasticsearch index {self.index_name!r} holds vectors of "
                f"{self._dimension} numbers, and the embedding makes {size}; use "
                f"another index, or an embedding of size {self._dimension}"
            )
        return True

    async def _make(self, size: int) -> None:
        from elasticsearch import BadRequestError

        try:
            await self._client.indices.create(
                index=self.index_name,
                mappings={
                    "dynamic_templates": [
                        {
                            "meta_text": {
                                "path_match": f"{META}.*",
                                "match_mapping_type": "string",
                                "mapping": {"type": "keyword"},
                            }
                        }
                    ],
                    "properties": {
                        TENANT: {"type": "keyword"},
                        VECTOR: {
                            "type": "dense_vector",
                            "dims": size,
                            "index": True,
                            "similarity": "cosine",
                        },
                        TEXT: {"type": "text"},
                        DOC_ID: {"type": "keyword"},
                        METADATA: {
                            "type": "keyword",
                            "index": False,
                            "doc_values": False,
                        },
                        META: {"type": "object", "dynamic": True},
                    },
                },
            )
        except BadRequestError as error:
            # Another worker made it first.
            if "resource_already_exists" not in str(error):
                raise

    def _scope(
        self, collection: str, where: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        return [
            {"term": {TENANT: collection}},
            *({"term": {f"{META}.{k}": v}} for k, v in (where or {}).items()),
        ]

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        await self._ready(len(vectors[0]))
        operations: list[dict[str, Any]] = []
        for d, v in zip(docs, vectors, strict=True):
            operations.append(
                {"index": {"_index": self.index_name, "_id": _key(collection, d.id)}}
            )
            operations.append(
                {
                    TENANT: collection,
                    VECTOR: v,
                    TEXT: d.text,
                    DOC_ID: d.id,
                    METADATA: json.dumps(d.metadata),
                    META: {k: m for k, m in d.metadata.items() if _plain(k, m)},
                }
            )
        for i in range(0, len(operations), BATCH * 2):
            result = await self._client.bulk(
                operations=operations[i : i + BATCH * 2], refresh="wait_for"
            )
            if result.body.get("errors"):
                failed = [
                    item["index"]["error"]
                    for item in result.body["items"]
                    if "error" in item["index"]
                ]
                raise RuntimeError(
                    f"Elasticsearch refused {len(failed)} documents in "
                    f"{collection!r}: {failed[0].get('reason', failed[0])}"
                )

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
        result = await self._client.search(
            index=self.index_name,
            knn={
                "field": VECTOR,
                "query_vector": vector,
                "k": top_k,
                "num_candidates": max(100, top_k * 10),
                "filter": self._scope(collection, where),
            },
            size=top_k,
            source=[TEXT, DOC_ID, METADATA],
        )
        return [
            RetrievedChunk(
                id=str(hit["_source"].get(DOC_ID)),
                text=str(hit["_source"].get(TEXT) or ""),
                # Elasticsearch scores cosine as (1 + cosine) / 2.
                score=2.0 * float(hit["_score"] or 0.0) - 1.0,
                metadata=_metadata(hit["_source"]),
            )
            for hit in result.body["hits"]["hits"]
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        if not ids or not await self._ready():
            return
        keys = [_key(collection, i) for i in ids]
        for i in range(0, len(keys), BATCH):
            await self._client.bulk(
                operations=[
                    {"delete": {"_index": self.index_name, "_id": k}}
                    for k in keys[i : i + BATCH]
                ],
                refresh="wait_for",
            )

    async def drop(self, collection: str) -> None:
        """Remove everything stored for this collection at once."""
        if await self._ready():
            await self._client.delete_by_query(
                index=self.index_name,
                query={"bool": {"filter": self._scope(collection)}},
                refresh=True,
                conflicts="proceed",
            )

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        if not await self._ready():
            return {}
        found: dict[str, dict[str, Any]] = {}
        after: list[Any] | None = None
        while True:
            result = await self._client.search(
                index=self.index_name,
                query={"bool": {"filter": self._scope(collection)}},
                sort=[{DOC_ID: "asc"}],
                size=PAGE,
                source=[DOC_ID, METADATA],
                **({"search_after": after} if after else {}),
            )
            hits = result.body["hits"]["hits"]
            for hit in hits:
                found[str(hit["_source"][DOC_ID])] = _metadata(hit["_source"])
            if len(hits) < PAGE:
                return found
            after = hits[-1]["sort"]


def from_settings(settings: Any) -> Elastic:
    """The knowledge.elastic plugin: Elastic from a ShipVoice install's settings
    (elastic_url, elastic_api_key, openai_api_key, embedding_model)."""
    if not settings.elastic_url:
        raise ValueError(
            "Problem: Elastic selected but SHIPVOICE_ELASTIC_URL is blank.\n"
            "Cause: ShipVoice keeps knowledge in your own Elastic Cloud deployment.\n"
            "Fix: copy the Elasticsearch endpoint from cloud.elastic.co and set "
            "SHIPVOICE_ELASTIC_URL."
        )
    api_key = reveal(settings.elastic_api_key)
    if not api_key:
        raise ValueError(
            "Problem: Elastic selected but SHIPVOICE_ELASTIC_API_KEY is blank.\n"
            "Cause: ShipVoice reaches your deployment with an API key.\n"
            "Fix: make an API key in Kibana (Stack Management, API keys) and set "
            "SHIPVOICE_ELASTIC_API_KEY."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Elastic selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return Elastic(
        url=settings.elastic_url,
        api_key=api_key,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "elastic",
    from_settings,
    credentials=(
        "SHIPVOICE_ELASTIC_URL",
        "SHIPVOICE_ELASTIC_API_KEY",
        "OPENAI_API_KEY",
    ),
)

__all__ = ["Elastic", "from_settings", "plugin"]
