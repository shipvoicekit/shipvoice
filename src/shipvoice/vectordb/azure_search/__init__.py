"""Azure AI Search as a VectorDB: an index in your own Azure AI Search service.

    from shipvoice.vectordb.azure_search import AzureSearch

    db = AzureSearch()       # SHIPVOICE_AZURE_SEARCH_ENDPOINT, SHIPVOICE_AZURE_SEARCH_API_KEY
    db = AzureSearch(endpoint="https://my-service.search.windows.net", api_key="...")

One index (`shipvoice-knowledge` unless you name another) holds every
ShipVoice collection. Each document carries its ShipVoice collection in a
filterable `tenant` field, and every read, search and delete is limited to
one tenant. The first write makes the index: an HNSW vector field sized to the
embedding and compared by cosine, a searchable `text` field, and a filterable
field for each metadata key it filters on (`source`, `item` and `parent`, the
ones Knowledge filters on, plus any you pass as `filters=`); a `where` on any
other key is applied after the vector search, over more candidates.

The key is an admin key from the service's Keys page, because the first write
makes the index. Each document's key is a UUID made from its tenant and id,
and the document's own id rides in it. The document's metadata is kept whole
as JSON, so it reads back exactly as written. Azure AI Search makes a write
searchable within about a second, not at once.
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

# Document keys are UUIDs derived from the tenant and document id here.
_IDS = uuid.UUID("4b7e1c2a-9d3f-4a6b-8c5e-2f1a7d9b3c60")

#: The index this module makes when you name none.
INDEX = "shipvoice-knowledge"
#: The fields this module writes.
KEY = "id"
TENANT = "tenant"
VECTOR = "vector"
TEXT = "text"
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"
#: The metadata keys the index filters on, besides any you add.
FILTERS = ("source", "item", "parent")
_ALGORITHM = "shipvoice-hnsw"
_PROFILE = "shipvoice-vector"

#: How many documents one write sends (Azure's limit), and one page of `stored`.
BATCH = 1000
PAGE = 1000
#: How many more candidates a search reads when it filters after the search.
WIDEN = 10


def _key(tenant: str, doc_id: str) -> str:
    return str(uuid.uuid5(_IDS, f"{tenant}\x00{doc_id}"))


def _field(key: str) -> str:
    return f"meta_{key}"


def _plain(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def _quote(value: Any) -> str:
    """A value as an OData string literal."""
    return "'" + _plain(value).replace("'", "''") + "'"


class AzureSearch(VectorDB):
    def __init__(
        self,
        endpoint: str | None = None,
        api_key: str | None = None,
        *,
        index: str = INDEX,
        filters: tuple[str, ...] = (),
        embed: Embed | None = None,
        client: Any = None,
        index_client: Any = None,
    ) -> None:
        """`endpoint` is the service's URL, https://<name>.search.windows.net,
        and `api_key` one of its admin keys. `filters` adds metadata keys the
        index filters on. `client` and `index_client` are azure-search-documents'
        async SearchClient and SearchIndexClient, for tests."""
        super().__init__(embed=embed)
        self.endpoint = endpoint or os.environ.get(
            "SHIPVOICE_AZURE_SEARCH_ENDPOINT", ""
        )
        self._api_key = api_key or os.environ.get("SHIPVOICE_AZURE_SEARCH_API_KEY", "")
        if client is None:
            if not self.endpoint:
                raise ValueError(
                    "AzureSearch needs your service's endpoint: pass endpoint=, or "
                    "set SHIPVOICE_AZURE_SEARCH_ENDPOINT."
                )
            if not self._api_key:
                raise ValueError(
                    "AzureSearch needs an admin API key: pass api_key=, or set "
                    "SHIPVOICE_AZURE_SEARCH_API_KEY."
                )
        self.index_name = index
        self.filters = tuple(dict.fromkeys((*FILTERS, *filters)))
        self._client_obj = client
        self._index_client_obj = index_client
        self._dimension: int | None = None

    def _credential(self) -> Any:
        require("azure-search", "AzureSearch", "azure.search.documents", "aiohttp")
        from azure.core.credentials import AzureKeyCredential

        return AzureKeyCredential(self._api_key)

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            from azure.search.documents.aio import SearchClient

            self._client_obj = SearchClient(
                self.endpoint, self.index_name, self._credential()
            )
        return self._client_obj

    @property
    def _index_client(self) -> Any:
        if self._index_client_obj is None:
            from azure.search.documents.indexes.aio import SearchIndexClient

            self._index_client_obj = SearchIndexClient(
                self.endpoint, self._credential()
            )
        return self._index_client_obj

    async def close(self) -> None:
        """Close the connections to the service."""
        for client in (self._client_obj, self._index_client_obj):
            if client is not None:
                await client.close()

    async def _ready(self, size: int | None = None) -> bool:
        """Whether the index exists. With `size`, a missing one is made for
        vectors of that size; an existing one must hold that size."""
        if self._dimension is None:
            from azure.core.exceptions import ResourceNotFoundError

            try:
                found = await self._index_client.get_index(self.index_name)
            except ResourceNotFoundError:
                if size is None:
                    return False
                await self._make(size)
                self._dimension = size
            else:
                self._dimension = self._read_dimension(found)
        if size is not None and size != self._dimension:
            raise EmbeddingMismatch(
                f"Azure AI Search index {self.index_name!r} holds vectors of "
                f"{self._dimension} numbers, and the embedding makes {size}; use "
                f"another index, or an embedding of size {self._dimension}"
            )
        return True

    def _read_dimension(self, found: Any) -> int:
        for f in found.fields or []:
            if f.name == VECTOR and f.vector_search_dimensions:
                return int(f.vector_search_dimensions)
        raise ValueError(
            f"Azure AI Search index {self.index_name!r} has no {VECTOR!r} vector "
            "field; use an index ShipVoice makes"
        )

    async def _make(self, size: int) -> None:
        from azure.search.documents.indexes.models import (
            HnswAlgorithmConfiguration,
            HnswParameters,
            SearchField,
            SearchFieldDataType,
            SearchIndex,
            VectorSearch,
            VectorSearchProfile,
        )

        def plain(name: str, **how: Any) -> Any:
            return SearchField(
                name=name,
                type=SearchFieldDataType.String,
                searchable=False,
                facetable=False,
                **{"filterable": False, "sortable": False, **how},
            )

        index = SearchIndex(
            name=self.index_name,
            fields=[
                plain(KEY, key=True, filterable=True),
                plain(TENANT, filterable=True),
                plain(DOC_ID, filterable=True, sortable=True),
                SearchField(
                    name=TEXT, type=SearchFieldDataType.String, searchable=True
                ),
                plain(METADATA),
                SearchField(
                    name=VECTOR,
                    type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
                    searchable=True,
                    vector_search_dimensions=size,
                    vector_search_profile_name=_PROFILE,
                ),
                *(plain(_field(k), filterable=True) for k in self.filters),
            ],
            vector_search=VectorSearch(
                algorithms=[
                    HnswAlgorithmConfiguration(
                        name=_ALGORITHM, parameters=HnswParameters(metric="cosine")
                    )
                ],
                profiles=[
                    VectorSearchProfile(
                        name=_PROFILE, algorithm_configuration_name=_ALGORITHM
                    )
                ],
            ),
        )
        # Made or updated in place, so a worker that makes it at the same time
        # as another gets the same index.
        await self._index_client.create_or_update_index(index)

    def _scope(self, collection: str, where: dict[str, Any] | None = None) -> str:
        parts = [f"{TENANT} eq {_quote(collection)}"]
        parts += [f"{_field(k)} eq {_quote(v)}" for k, v in (where or {}).items()]
        return " and ".join(parts)

    async def _write(self, actions: list[dict[str, Any]]) -> None:
        for i in range(0, len(actions), BATCH):
            results = await self._client.index_documents(
                {"value": actions[i : i + BATCH]}
            )
            failed = [r for r in results if not r.succeeded]
            if failed:
                raise RuntimeError(
                    f"Azure AI Search refused {len(failed)} of {len(results)} "
                    f"writes to {self.index_name!r}: {failed[0].error_message}"
                )

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        await self._ready(len(vectors[0]))
        await self._write(
            [
                {
                    "@search.action": "upload",
                    KEY: _key(collection, d.id),
                    TENANT: collection,
                    DOC_ID: d.id,
                    TEXT: d.text,
                    METADATA: json.dumps(d.metadata),
                    VECTOR: v,
                    **{
                        _field(k): _plain(d.metadata.get(k))
                        if isinstance(d.metadata.get(k), bool | int | float | str)
                        else None
                        for k in self.filters
                    },
                }
                for d, v in zip(docs, vectors, strict=True)
            ]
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
        from azure.search.documents.models import VectorizedQuery

        before = {k: v for k, v in where.items() if k in self.filters}
        after = {k: v for k, v in where.items() if k not in self.filters}
        limit = top_k * WIDEN if after else top_k
        results = await self._client.search(
            search_text=None,
            vector_queries=[
                VectorizedQuery(vector=vector, k_nearest_neighbors=limit, fields=VECTOR)
            ],
            filter=self._scope(collection, before),
            select=[DOC_ID, TEXT, METADATA],
            top=limit,
        )
        found: list[RetrievedChunk] = []
        async for doc in results:
            metadata = json.loads(doc.get(METADATA) or "{}")
            if any(metadata.get(k) != v for k, v in after.items()):
                continue
            # For cosine, Azure scores 1 / (1 + distance), and distance is
            # 1 - cosine similarity.
            score = float(doc["@search.score"])
            found.append(
                RetrievedChunk(
                    id=doc[DOC_ID],
                    text=doc.get(TEXT) or "",
                    score=2.0 - 1.0 / score if score else 0.0,
                    metadata=metadata,
                )
            )
            if len(found) == top_k:
                break
        return found

    async def delete(self, collection: str, ids: list[str]) -> None:
        if ids and await self._ready():
            await self._write(
                [{"@search.action": "delete", KEY: _key(collection, i)} for i in ids]
            )

    async def drop(self, collection: str) -> None:
        """Remove everything stored for this collection at once."""
        await self.delete(collection, list(await self.stored(collection)))

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        if not await self._ready():
            return {}
        found: dict[str, dict[str, Any]] = {}
        last: str | None = None
        while True:
            scope = self._scope(collection)
            if last is not None:
                scope += f" and {DOC_ID} gt {_quote(last)}"
            results = await self._client.search(
                search_text=None,
                filter=scope,
                order_by=[f"{DOC_ID} asc"],
                select=[DOC_ID, METADATA],
                top=PAGE,
            )
            count = 0
            async for doc in results:
                count += 1
                last = doc[DOC_ID]
                found[doc[DOC_ID]] = json.loads(doc.get(METADATA) or "{}")
                if count == PAGE:
                    break
            if count < PAGE:
                return found


def from_settings(settings: Any) -> AzureSearch:
    """The knowledge.azure_search plugin: AzureSearch from a ShipVoice
    install's settings (azure_search_endpoint, azure_search_api_key,
    openai_api_key, embedding_model)."""
    endpoint = reveal(settings.azure_search_endpoint)
    if not endpoint:
        raise ValueError(
            "Problem: Azure AI Search selected but SHIPVOICE_AZURE_SEARCH_ENDPOINT "
            "is blank.\n"
            "Cause: ShipVoice keeps knowledge in your own Azure AI Search service.\n"
            "Fix: set SHIPVOICE_AZURE_SEARCH_ENDPOINT to the service's URL from the "
            "Azure portal, https://<name>.search.windows.net."
        )
    api_key = reveal(settings.azure_search_api_key)
    if not api_key:
        raise ValueError(
            "Problem: Azure AI Search selected but SHIPVOICE_AZURE_SEARCH_API_KEY "
            "is blank.\n"
            "Cause: ShipVoice makes its index on the first write, which needs an "
            "admin key.\n"
            "Fix: copy an admin key from the service's Keys page in the Azure "
            "portal and set SHIPVOICE_AZURE_SEARCH_API_KEY."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Azure AI Search selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return AzureSearch(
        endpoint=endpoint,
        api_key=api_key,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "azure_search",
    from_settings,
    credentials=(
        "SHIPVOICE_AZURE_SEARCH_ENDPOINT",
        "SHIPVOICE_AZURE_SEARCH_API_KEY",
        "OPENAI_API_KEY",
    ),
)

__all__ = ["AzureSearch", "from_settings", "plugin"]
