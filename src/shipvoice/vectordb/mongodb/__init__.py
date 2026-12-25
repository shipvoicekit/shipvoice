"""MongoDB Atlas as a VectorDB: a collection in your own Atlas cluster.

    from shipvoice.vectordb.mongodb import MongoDB

    db = MongoDB()           # SHIPVOICE_MONGODB_URI
    db = MongoDB(uri="mongodb+srv://user:password@cluster0.abcde.mongodb.net")

One MongoDB collection (`knowledge` in the `shipvoice` database unless you
name others) holds every ShipVoice collection. Each document carries its
ShipVoice collection in a `tenant` field, and every read, search and delete
is limited to one tenant. The first write makes a Vector Search index on the
collection (`shipvoice_vector`), sized to the embedding, compared by cosine,
which takes Atlas about a minute to build; until it is ready, searches find
nothing. Self-managed MongoDB 8.2 or later with mongot works the same way.

A search pre-filters on the tenant and on the metadata keys the index lists
(`source`, `item` and `parent`, the ones Knowledge filters on, plus any you
pass as `filters=`); a `where` on any other key is applied after the vector
search, over more candidates.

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
_IDS = uuid.UUID("5a7c9e1b-3d5f-4a6b-8c0e-4d6f8a0b2c35")

#: The database, collection and Vector Search index this module uses.
DATABASE = "shipvoice"
COLLECTION = "knowledge"
INDEX = "shipvoice_vector"
#: The fields this module writes.
TENANT = "tenant"
VECTOR = "vector"
TEXT = "text"
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"
META = "meta"
#: The metadata keys the index pre-filters on, besides any you add.
FILTERS = ("source", "item", "parent")

#: How many documents one bulk write carries.
BATCH = 500
#: How many more candidates a search reads when it filters after the search.
WIDEN = 10


def _key(tenant: str, doc_id: str) -> str:
    return str(uuid.uuid5(_IDS, f"{tenant}\x00{doc_id}"))


def _plain(key: str, value: Any) -> bool:
    """A metadata value copied under `meta`, where `where` filters on it."""
    if not key or key.startswith("$") or "." in key:
        return False
    return isinstance(value, bool | int | float | str)


def _metadata(doc: dict[str, Any]) -> dict[str, Any]:
    raw = doc.get(METADATA)
    return json.loads(raw) if isinstance(raw, str) else {}


class MongoDB(VectorDB):
    def __init__(
        self,
        uri: str | None = None,
        *,
        database: str = DATABASE,
        collection: str = COLLECTION,
        filters: tuple[str, ...] = (),
        embed: Embed | None = None,
        client: Any = None,
    ) -> None:
        """`uri` is the cluster's connection string from the Atlas console,
        with a database user's name and password. `filters` adds metadata keys
        the Vector Search index pre-filters on. `client` is an
        AsyncMongoClient, for tests."""
        super().__init__(embed=embed)
        self._uri = uri or os.environ.get("SHIPVOICE_MONGODB_URI", "")
        if client is None and not self._uri:
            raise ValueError(
                "MongoDB needs your cluster's connection string: pass uri=, or "
                "set SHIPVOICE_MONGODB_URI."
            )
        self.database = database
        self.collection_name = collection
        self.filters = tuple(dict.fromkeys((*FILTERS, *filters)))
        self._client_obj = client
        self._dimension: int | None = None
        self._queryable = False

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            require("mongodb", "MongoDB", "pymongo")
            from pymongo import AsyncMongoClient

            self._client_obj = AsyncMongoClient(self._uri, appname="shipvoice")
        return self._client_obj

    @property
    def _collection(self) -> Any:
        return self._client[self.database][self.collection_name]

    async def close(self) -> None:
        """Close the connection to the cluster."""
        if self._client_obj is not None:
            await self._client_obj.close()

    async def _index(self) -> dict[str, Any] | None:
        found = [i async for i in await self._collection.list_search_indexes(INDEX)]
        return found[0] if found else None

    def _definition(self, size: int) -> dict[str, Any]:
        return {
            "fields": [
                {
                    "type": "vector",
                    "path": VECTOR,
                    "numDimensions": size,
                    "similarity": "cosine",
                },
                {"type": "filter", "path": TENANT},
                *({"type": "filter", "path": f"{META}.{k}"} for k in self.filters),
            ]
        }

    def _fits(self, size: int) -> None:
        if self._dimension and self._dimension != size:
            raise EmbeddingMismatch(
                f"MongoDB index {INDEX!r} on {self.collection_name!r} holds vectors "
                f"of {self._dimension} numbers, and the embedding makes {size}; "
                "use another collection, or an embedding of that size"
            )

    async def _read(self, index: dict[str, Any]) -> None:
        definition = index.get("latestDefinition") or index.get("definition") or {}
        for field in definition.get("fields", []):
            if field.get("type") == "vector" and field.get("path") == VECTOR:
                self._dimension = int(field["numDimensions"])
        self._queryable = bool(index.get("queryable"))

    async def _ensure(self, size: int) -> None:
        """Make the collection's indexes on the first write."""
        if self._dimension is None:
            index = await self._index()
            if index is None:
                from pymongo.operations import SearchIndexModel

                names = await self._client[self.database].list_collection_names()
                if self.collection_name not in names:
                    await self._client[self.database].create_collection(
                        self.collection_name
                    )
                await self._collection.create_index(TENANT)
                await self._collection.create_search_index(
                    SearchIndexModel(
                        definition=self._definition(size),
                        name=INDEX,
                        type="vectorSearch",
                    )
                )
                self._dimension = size
            else:
                await self._read(index)
        self._fits(size)

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        from pymongo.operations import ReplaceOne

        await self._ensure(len(vectors[0]))
        writes = [
            ReplaceOne(
                {"_id": _key(collection, d.id)},
                {
                    TENANT: collection,
                    VECTOR: v,
                    TEXT: d.text,
                    DOC_ID: d.id,
                    METADATA: json.dumps(d.metadata),
                    META: {k: m for k, m in d.metadata.items() if _plain(k, m)},
                },
                upsert=True,
            )
            for d, v in zip(docs, vectors, strict=True)
        ]
        for i in range(0, len(writes), BATCH):
            await self._collection.bulk_write(writes[i : i + BATCH], ordered=False)

    async def ready(self) -> bool:
        """Whether the Vector Search index can be searched yet."""
        if not self._queryable:
            index = await self._index()
            if index is not None:
                await self._read(index)
        return self._queryable

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        if not await self.ready():
            return []
        self._fits(len(vector))
        before: dict[str, Any] = {TENANT: collection}
        after: dict[str, Any] = {}
        for key, value in where.items():
            (before if key in self.filters else after)[f"{META}.{key}"] = value
        limit = top_k * WIDEN if after else top_k
        pipeline: list[dict[str, Any]] = [
            {
                "$vectorSearch": {
                    "index": INDEX,
                    "path": VECTOR,
                    "queryVector": vector,
                    "numCandidates": max(limit * 10, 100),
                    "limit": limit,
                    "filter": before,
                }
            },
            {
                "$project": {
                    TEXT: 1,
                    DOC_ID: 1,
                    METADATA: 1,
                    META: 1,
                    "score": {"$meta": "vectorSearchScore"},
                }
            },
        ]
        if after:
            pipeline += [{"$match": after}, {"$limit": top_k}]
        cursor = await self._collection.aggregate(pipeline)
        return [
            RetrievedChunk(
                id=str(d.get(DOC_ID)),
                text=str(d.get(TEXT) or ""),
                score=float(d.get("score") or 0.0),
                metadata=_metadata(d),
            )
            async for d in cursor
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        if ids:
            keys = [_key(collection, i) for i in ids]
            await self._collection.delete_many({"_id": {"$in": keys}})

    async def drop(self, collection: str) -> None:
        """Remove everything stored for this collection at once."""
        await self._collection.delete_many({TENANT: collection})

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        cursor = self._collection.find(
            {TENANT: collection}, {DOC_ID: 1, METADATA: 1, "_id": 0}
        )
        return {str(d[DOC_ID]): _metadata(d) async for d in cursor}


def from_settings(settings: Any) -> MongoDB:
    """The knowledge.mongodb plugin: MongoDB from a ShipVoice install's
    settings (mongodb_uri, openai_api_key, embedding_model)."""
    uri = reveal(settings.mongodb_uri)
    if not uri:
        raise ValueError(
            "Problem: MongoDB selected but SHIPVOICE_MONGODB_URI is blank.\n"
            "Cause: ShipVoice keeps knowledge in your own MongoDB Atlas cluster.\n"
            "Fix: copy the cluster's connection string from cloud.mongodb.com "
            "(Connect, Drivers), with a database user's password, and set "
            "SHIPVOICE_MONGODB_URI."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: MongoDB selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return MongoDB(
        uri=uri,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "mongodb",
    from_settings,
    credentials=("SHIPVOICE_MONGODB_URI", "OPENAI_API_KEY"),
)

__all__ = ["MongoDB", "from_settings", "plugin"]
