"""Weaviate as a VectorDB: a collection in your own Weaviate Cloud cluster.

    from shipvoice.vectordb.weaviate import Weaviate

    db = Weaviate()          # SHIPVOICE_WEAVIATE_URL, SHIPVOICE_WEAVIATE_API_KEY
    db = Weaviate(url="https://abc.weaviate.cloud", api_key="...")

One Weaviate collection (`ShipvoiceKnowledge` unless you name another) holds
every ShipVoice collection, each as its own tenant, so one client's documents
are stored apart from another's and go away with their tenant. The first write
makes the collection: multi-tenant, with vectors you bring and a `text`
property for keyword search. A collection you made yourself works too, as long
as it has multi-tenancy on.

Weaviate object ids are UUIDs, and a document's id is any text, so each object
id is a UUID made from the document's id, and the document's own id rides in
the object. The document's metadata is kept whole as JSON, so it reads back
exactly as written, and its plain values are also copied beside it, where
`where` filters on them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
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

# Object ids are UUIDs derived from document ids in this namespace.
_IDS = uuid.UUID("7c1d3e5f-9a2b-4c6d-8e0f-1a3b5c7d9e21")

#: The Weaviate collection this module makes when you name none.
COLLECTION = "ShipvoiceKnowledge"
#: The properties this module writes, beside the plain metadata values.
TEXT = "text"
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"

#: How many objects one page of `stored` reads.
PAGE = 200

_PROPERTY = re.compile(r"^[_A-Za-z][_0-9A-Za-z]{0,230}$")
_TENANT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_RESERVED = {"id", "_id", "_additional", "vector", "vectors", TEXT, DOC_ID, METADATA}


def _object_id(doc_id: str) -> str:
    return str(uuid.uuid5(_IDS, doc_id))


def tenant(collection: str) -> str:
    """The tenant a ShipVoice collection is kept in. Weaviate tenant names are
    letters, digits, `-` and `_`, at most 64; any other name gets its own short
    name made from a hash, so two collections never share a tenant."""
    if _TENANT.match(collection):
        return collection
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", collection)[:47]
    return f"{safe}-{hashlib.sha256(collection.encode()).hexdigest()[:16]}"


def _plain(key: str, value: Any) -> bool:
    """A metadata value copied beside the document, where `where` filters on
    it: text, a whole number or a boolean, under a name Weaviate allows."""
    if key in _RESERVED or not _PROPERTY.match(key):
        return False
    return isinstance(value, bool | int | str)


def _metadata(properties: dict[str, Any]) -> dict[str, Any]:
    raw = properties.get(METADATA)
    return json.loads(raw) if isinstance(raw, str) else {}


class Weaviate(VectorDB):
    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        *,
        collection: str = COLLECTION,
        embed: Embed | None = None,
        client: Any = None,
    ) -> None:
        """`url` is the cluster's REST endpoint from the Weaviate Cloud
        console; `collection` is the Weaviate collection every ShipVoice
        collection is a tenant of. `client` is a WeaviateAsyncClient, for
        tests and for a cluster you reach another way."""
        super().__init__(embed=embed)
        self.url = (
            url
            or os.environ.get("SHIPVOICE_WEAVIATE_URL")
            or os.environ.get("WEAVIATE_URL", "")
        )
        self._api_key = (
            api_key
            or os.environ.get("SHIPVOICE_WEAVIATE_API_KEY")
            or os.environ.get("WEAVIATE_API_KEY", "")
        )
        if client is None and not self.url:
            raise ValueError(
                "Weaviate needs your cluster's URL: pass url=, or set "
                "SHIPVOICE_WEAVIATE_URL."
            )
        if client is None and not self._api_key:
            raise ValueError(
                "Weaviate needs your cluster's API key: pass api_key=, or set "
                "SHIPVOICE_WEAVIATE_API_KEY."
            )
        self.collection_name = collection
        self._client_obj = client
        self._ready = False

    async def _client(self) -> Any:
        if self._client_obj is None:
            require("weaviate", "Weaviate", "weaviate-client")
            import weaviate
            from weaviate.classes.init import Auth

            self._client_obj = weaviate.use_async_with_weaviate_cloud(
                cluster_url=self.url,
                auth_credentials=Auth.api_key(self._api_key),
            )
        if not self._client_obj.is_connected():
            await self._client_obj.connect()
        return self._client_obj

    async def close(self) -> None:
        """Close the connection to the cluster."""
        if self._client_obj is not None and self._client_obj.is_connected():
            await self._client_obj.close()

    async def _collection(self, make: bool = False) -> Any:
        """The Weaviate collection, or None when it does not exist yet. With
        `make`, a missing one is made."""
        client = await self._client()
        if not self._ready:
            if not await client.collections.exists(self.collection_name):
                if not make:
                    return None
                from weaviate.classes.config import Configure, DataType, Property

                await client.collections.create(
                    self.collection_name,
                    vector_config=Configure.Vectors.self_provided(),
                    multi_tenancy_config=Configure.multi_tenancy(
                        enabled=True, auto_tenant_creation=True
                    ),
                    properties=[
                        Property(name=TEXT, data_type=DataType.TEXT),
                        Property(
                            name=DOC_ID,
                            data_type=DataType.TEXT,
                            skip_vectorization=True,
                        ),
                        Property(
                            name=METADATA,
                            data_type=DataType.TEXT,
                            index_filterable=False,
                            index_searchable=False,
                        ),
                    ],
                )
            self._ready = True
        return client.collections.use(self.collection_name)

    async def _tenant(self, collection: str, make: bool = False) -> Any:
        """The tenant's view of the collection, or None when nothing has been
        written for this ShipVoice collection yet."""
        base = await self._collection(make)
        if base is None:
            return None
        name = tenant(collection)
        if make:
            from weaviate.classes.tenants import Tenant

            if await base.tenants.get_by_name(name) is None:
                await base.tenants.create([Tenant(name=name)])
        elif await base.tenants.get_by_name(name) is None:
            return None
        return base.with_tenant(name)

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        from weaviate.classes.data import DataObject

        view = await self._tenant(collection, make=True)
        objects = [
            DataObject(
                uuid=_object_id(d.id),
                vector=v,
                properties={
                    **{k: m for k, m in d.metadata.items() if _plain(k, m)},
                    TEXT: d.text,
                    DOC_ID: d.id,
                    METADATA: json.dumps(d.metadata),
                },
            )
            for d, v in zip(docs, vectors, strict=True)
        ]
        result = await view.data.insert_many(objects)
        if result.errors:
            first = next(iter(result.errors.values()))
            raise RuntimeError(
                f"Weaviate refused {len(result.errors)} of {len(objects)} "
                f"documents in {collection!r}: {getattr(first, 'message', first)}"
            )

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        view = await self._tenant(collection)
        if view is None:
            return []
        from weaviate.classes.query import Filter, MetadataQuery

        filters = None
        for key, value in where.items():
            one = Filter.by_property(key).equal(value)
            filters = one if filters is None else filters & one
        result = await view.query.near_vector(
            near_vector=vector,
            limit=top_k,
            filters=filters,
            return_properties=[TEXT, DOC_ID, METADATA],
            return_metadata=MetadataQuery(distance=True),
        )
        return [
            RetrievedChunk(
                id=str(o.properties.get(DOC_ID) or o.uuid),
                text=str(o.properties.get(TEXT) or ""),
                score=1.0 - float(o.metadata.distance or 0.0),
                metadata=_metadata(o.properties),
            )
            for o in result.objects
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        if not ids:
            return
        view = await self._tenant(collection)
        if view is None:
            return
        from weaviate.classes.query import Filter

        await view.data.delete_many(
            where=Filter.by_id().contains_any([_object_id(i) for i in ids])
        )

    async def drop(self, collection: str) -> None:
        """Remove everything stored for this collection at once: its tenant."""
        base = await self._collection()
        if base is not None:
            await base.tenants.remove([tenant(collection)])

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        view = await self._tenant(collection)
        if view is None:
            return {}
        found: dict[str, dict[str, Any]] = {}
        after = None
        while True:
            page = await view.query.fetch_objects(
                limit=PAGE, after=after, return_properties=[DOC_ID, METADATA]
            )
            for o in page.objects:
                found[str(o.properties.get(DOC_ID) or o.uuid)] = _metadata(o.properties)
            if len(page.objects) < PAGE:
                return found
            after = page.objects[-1].uuid


def from_settings(settings: Any) -> Weaviate:
    """The knowledge.weaviate plugin: Weaviate from a ShipVoice install's
    settings (weaviate_url, weaviate_api_key, openai_api_key,
    embedding_model)."""
    if not settings.weaviate_url:
        raise ValueError(
            "Problem: Weaviate selected but SHIPVOICE_WEAVIATE_URL is blank.\n"
            "Cause: ShipVoice keeps knowledge in your own Weaviate Cloud cluster.\n"
            "Fix: copy the cluster's REST endpoint from console.weaviate.cloud and "
            "set SHIPVOICE_WEAVIATE_URL."
        )
    api_key = reveal(settings.weaviate_api_key)
    if not api_key:
        raise ValueError(
            "Problem: Weaviate selected but SHIPVOICE_WEAVIATE_API_KEY is blank.\n"
            "Cause: ShipVoice reaches your cluster with its API key.\n"
            "Fix: make an Admin API key for the cluster in console.weaviate.cloud "
            "and set SHIPVOICE_WEAVIATE_API_KEY."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Weaviate selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return Weaviate(
        url=settings.weaviate_url,
        api_key=api_key,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "weaviate",
    from_settings,
    credentials=(
        "SHIPVOICE_WEAVIATE_URL",
        "SHIPVOICE_WEAVIATE_API_KEY",
        "OPENAI_API_KEY",
    ),
)

__all__ = ["Weaviate", "from_settings", "plugin", "tenant"]
