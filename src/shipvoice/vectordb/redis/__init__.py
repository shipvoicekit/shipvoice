"""Redis Cloud as a VectorDB: a search index in your own Redis Cloud database.

    from shipvoice.vectordb.redis import Redis

    db = Redis()             # SHIPVOICE_REDIS_URL
    db = Redis(url="rediss://default:password@redis-12345.c1.us-east-1.ec2.cloud.redislabs.com:12345")

One Redis Query Engine index (`shipvoice-knowledge` unless you name another)
holds every ShipVoice collection. Each document is a hash under the
`shipvoice:knowledge:` prefix that carries its ShipVoice collection in a
`tenant` tag, and every read, search and delete is limited to one tenant. The
first write makes the index: an HNSW vector field sized to the embedding and
compared by cosine, a `text` field for keyword search, and a tag for each
metadata key it filters on (`source`, `item` and `parent`, the ones Knowledge
filters on, plus any you pass as `filters=`); a `where` on any other key is
applied after the vector search, over more candidates. Redis 8 and Redis Stack
work the same way.

Each hash's key ends in a UUID made from its tenant and the document's id, and
the document's own id rides in it. The document's metadata is kept whole as
JSON, so it reads back exactly as written.
"""

from __future__ import annotations

import asyncio
import json
import os
import struct
import time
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

# Hash keys end in UUIDs derived from the tenant and document id here.
_IDS = uuid.UUID("8d0f2b4c-6e8a-4c9d-8f3b-7a9c1d3e5f68")

#: The index this module makes when you name none, and its key prefix.
INDEX = "shipvoice-knowledge"
PREFIX = "shipvoice:knowledge:"
#: The hash fields this module writes.
TENANT = "tenant"
VECTOR = "vector"
TEXT = "text"
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"
#: The metadata keys the index filters on, besides any you add.
FILTERS = ("source", "item", "parent")

#: How many hashes one pipeline writes, and one page of `stored` reads.
BATCH = 500
PAGE = 1000
#: The longest a new index waits for its first scan of the database.
SCAN_S = 30.0
#: How many more candidates a search reads when it filters after the search.
WIDEN = 10

# Characters a TAG query must escape.
_TAG_SPECIAL = set(",.<>{}[]\"':;!@#$%^&*()-+=~|/\\ ")


def _key(tenant: str, doc_id: str) -> str:
    return PREFIX + str(uuid.uuid5(_IDS, f"{tenant}\x00{doc_id}"))


def _tag(value: Any) -> str:
    """A value as a TAG query matches it exactly."""
    text = str(value).lower() if isinstance(value, bool) else str(value)
    return "".join(f"\\{c}" if c in _TAG_SPECIAL else c for c in text)


def _field(key: str) -> str:
    return f"meta_{key}"


def _floats(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def _text(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value or "")


class Redis(VectorDB):
    def __init__(
        self,
        url: str | None = None,
        *,
        index: str = INDEX,
        filters: tuple[str, ...] = (),
        embed: Embed | None = None,
        client: Any = None,
    ) -> None:
        """`url` is the database's connection URL from the Redis Cloud console,
        with its password: rediss://default:password@host:port. `filters`
        adds metadata keys the index filters on. `client` is a redis.asyncio
        Redis, for tests."""
        super().__init__(embed=embed)
        self._url = url or os.environ.get("SHIPVOICE_REDIS_URL", "")
        if client is None and not self._url:
            raise ValueError(
                "Redis needs your database's connection URL: pass url=, or set "
                "SHIPVOICE_REDIS_URL."
            )
        self.index_name = index
        self.filters = tuple(dict.fromkeys((*FILTERS, *filters)))
        self._client_obj = client
        self._dimension: int | None = None

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            require("redis", "Redis", "redis")
            from redis.asyncio import from_url

            self._client_obj = from_url(self._url)
        return self._client_obj

    async def close(self) -> None:
        """Close the connection to the database."""
        if self._client_obj is not None:
            await self._client_obj.aclose()

    @property
    def _ft(self) -> Any:
        return self._client.ft(self.index_name)

    async def _ready(self, size: int | None = None) -> bool:
        """Whether the index exists. With `size`, a missing one is made for
        vectors of that size; an existing one must hold that size."""
        if self._dimension is None:
            from redis.exceptions import ResponseError

            try:
                info = await self._ft.info()
            except ResponseError as error:
                # Each Redis says it its own way: Redis Stack "Unknown index
                # name", Redis 8 "Index not found".
                said = str(error).lower()
                if not any(
                    known in said
                    for known in ("unknown index", "no such index", "index not found")
                ):
                    raise
                if size is None:
                    return False
                await self._make(size)
                self._dimension = size
            else:
                self._dimension = self._read_dimension(info)
        if size is not None and size != self._dimension:
            raise EmbeddingMismatch(
                f"Redis index {self.index_name!r} holds vectors of "
                f"{self._dimension} numbers, and the embedding makes {size}; use "
                f"another index, or an embedding of size {self._dimension}"
            )
        return True

    def _read_dimension(self, info: dict[Any, Any]) -> int:
        for attribute in info.get("attributes") or info.get(b"attributes") or []:
            items = [_text(a) for a in attribute]
            pairs = dict(zip(items[::2], items[1::2], strict=False))
            if pairs.get("identifier") == VECTOR or pairs.get("attribute") == VECTOR:
                for name in ("dim", "DIM"):
                    if name in items:
                        return int(items[items.index(name) + 1])
        raise ValueError(
            f"Redis index {self.index_name!r} has no {VECTOR!r} vector field; use "
            "an index ShipVoice makes"
        )

    async def _make(self, size: int) -> None:
        from redis.commands.search.field import TagField, TextField, VectorField
        from redis.commands.search.index_definition import IndexDefinition, IndexType
        from redis.exceptions import ResponseError

        try:
            await self._ft.create_index(
                [
                    TagField(TENANT, case_sensitive=True),
                    TagField(DOC_ID, case_sensitive=True, sortable=True),
                    TextField(TEXT),
                    VectorField(
                        VECTOR,
                        "HNSW",
                        {"TYPE": "FLOAT32", "DIM": size, "DISTANCE_METRIC": "COSINE"},
                    ),
                    *(TagField(_field(k), case_sensitive=True) for k in self.filters),
                ],
                definition=IndexDefinition(  # type: ignore[no-untyped-call]
                    prefix=[PREFIX], index_type=IndexType.HASH
                ),
            )
        except ResponseError as error:
            # Another worker made it first.
            if "already exists" not in str(error).lower():
                raise
        # A new index first scans the whole database, and until that ends a
        # search can miss documents, even ones written after the index.
        end = time.monotonic() + SCAN_S
        while time.monotonic() < end:
            info = await self._ft.info()
            if not int(info.get("indexing") or info.get(b"indexing") or 0):
                return
            await asyncio.sleep(0.02)

    def _scope(self, collection: str, where: dict[str, Any] | None = None) -> str:
        parts = [f"@{TENANT}:{{{_tag(collection)}}}"]
        for key, value in (where or {}).items():
            parts.append(f"@{_field(key)}:{{{_tag(value)}}}")
        return " ".join(parts)

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        await self._ready(len(vectors[0]))
        for i in range(0, len(docs), BATCH):
            pipe = self._client.pipeline(transaction=False)
            for d, v in zip(docs[i : i + BATCH], vectors[i : i + BATCH], strict=True):
                key = _key(collection, d.id)
                pipe.delete(key)
                pipe.hset(
                    key,
                    mapping={
                        TENANT: collection,
                        VECTOR: _floats(v),
                        TEXT: d.text,
                        DOC_ID: d.id,
                        METADATA: json.dumps(d.metadata),
                        **{
                            _field(k): str(d.metadata[k]).lower()
                            if isinstance(d.metadata[k], bool)
                            else str(d.metadata[k])
                            for k in self.filters
                            if isinstance(d.metadata.get(k), bool | int | float | str)
                        },
                    },
                )
            await pipe.execute()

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
        from redis.commands.search.query import Query

        before = {k: v for k, v in where.items() if k in self.filters}
        after = {k: v for k, v in where.items() if k not in self.filters}
        limit = top_k * WIDEN if after else top_k
        query = (
            Query(
                f"({self._scope(collection, before)})=>[KNN {limit} @{VECTOR} $v AS dist]"
            )
            .sort_by("dist")
            .return_fields(TEXT, DOC_ID, METADATA, "dist")
            .paging(0, limit)
            .dialect(2)
        )
        result = await self._ft.search(query, query_params={"v": _floats(vector)})
        found: list[RetrievedChunk] = []
        for doc in result.docs:
            metadata = json.loads(_text(getattr(doc, METADATA, "{}")))
            if any(metadata.get(k) != v for k, v in after.items()):
                continue
            found.append(
                RetrievedChunk(
                    id=_text(getattr(doc, DOC_ID)),
                    text=_text(getattr(doc, TEXT, "")),
                    score=1.0 - float(_text(getattr(doc, "dist", "0"))),
                    metadata=metadata,
                )
            )
        return found[:top_k]

    async def delete(self, collection: str, ids: list[str]) -> None:
        keys = [_key(collection, i) for i in ids]
        for i in range(0, len(keys), BATCH):
            await self._client.delete(*keys[i : i + BATCH])

    async def drop(self, collection: str) -> None:
        """Remove everything stored for this collection at once."""
        while keys := await self._keys(collection):
            await self._client.delete(*keys)

    async def _keys(self, collection: str) -> list[str]:
        if not await self._ready():
            return []
        from redis.commands.search.query import Query

        query = Query(self._scope(collection)).no_content().paging(0, PAGE).dialect(2)
        result = await self._ft.search(query)
        return [_text(d.id) for d in result.docs]

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        if not await self._ready():
            return {}
        from redis.commands.search.query import Query

        found: dict[str, dict[str, Any]] = {}
        offset = 0
        while True:
            query = (
                Query(self._scope(collection))
                .sort_by(DOC_ID)
                .return_fields(DOC_ID, METADATA)
                .paging(offset, PAGE)
                .dialect(2)
            )
            result = await self._ft.search(query)
            for doc in result.docs:
                found[_text(getattr(doc, DOC_ID))] = json.loads(
                    _text(getattr(doc, METADATA, "{}"))
                )
            if len(result.docs) < PAGE:
                return found
            offset += PAGE


def from_settings(settings: Any) -> Redis:
    """The knowledge.redis plugin: Redis from a ShipVoice install's settings
    (redis_url, openai_api_key, embedding_model)."""
    url = reveal(settings.redis_url)
    if not url:
        raise ValueError(
            "Problem: Redis selected but SHIPVOICE_REDIS_URL is blank.\n"
            "Cause: ShipVoice keeps knowledge in your own Redis Cloud database.\n"
            "Fix: copy the database's public endpoint and password from "
            "cloud.redis.io and set SHIPVOICE_REDIS_URL to "
            "rediss://default:password@host:port."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Redis selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return Redis(
        url=url,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "redis",
    from_settings,
    credentials=("SHIPVOICE_REDIS_URL", "OPENAI_API_KEY"),
)

__all__ = ["Redis", "from_settings", "plugin"]
