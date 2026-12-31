"""Moss as a VectorDB: indexes in your own Moss project, with your key, searched
on the agent's own machine.

    from shipvoice.vectordb.moss import Moss

    db = Moss()   # SHIPVOICE_MOSS_PROJECT_ID, SHIPVOICE_MOSS_PROJECT_KEY
    db = Moss(project_id="...", project_key="...")

Each collection is one Moss index. Moss embeds the text itself, with the
index's own model (`moss-minilm` unless you pass `model=`), so this database
needs no OpenAI key and ignores `embed=`. Writes go to Moss's cloud. The first
search of a collection downloads its index into the worker's memory, and from
then on a search runs there, with no network call: a few milliseconds instead
of an embedding call plus a database round trip. A loaded index checks the
cloud for a newer version every `refresh` seconds, and a write from this
process loads the new version before the next search.

Moss keeps metadata as text only, so the document's whole metadata rides as
JSON in the document's payload and reads back exactly as written. Its plain
values are also copied into Moss's metadata, as text, where `where` filters on
them.

The `moss` SDK is licensed under the PolyForm Shield License 1.0.0, not an
open source licence: you may use it for anything except a product that
competes with Moss. It is an optional extra; ShipVoice's own code stays MIT.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.extras import require
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.secrets import reveal
from shipvoice.vectordb import Document, RetrievedChunk, VectorDB

#: Moss's default embedding model, which runs inside the SDK.
MODEL = "moss-minilm"
#: How often a loaded index checks the cloud for a newer version, in seconds.
REFRESH = 300

#: Why the vector calls are refused.
_TEXT_ONLY = "Moss searches by text with its own embedding; use query(), not search()"


def _plain(value: Any) -> bool:
    """A value `where` can filter on: text, a number or a boolean."""
    return isinstance(value, bool | int | float | str)


def _text(value: Any) -> str:
    """A plain value as Moss stores it: JSON for booleans, so True is "true"."""
    return json.dumps(value) if isinstance(value, bool) else str(value)


def _filter(where: dict[str, Any]) -> dict[str, Any] | None:
    """Moss's filter for metadata equal to each of these values."""
    conditions = [
        {"field": k, "condition": {"$eq": _text(v)}} for k, v in sorted(where.items())
    ]
    if not conditions:
        return None
    return conditions[0] if len(conditions) == 1 else {"$and": conditions}


def _metadata(doc: Any) -> dict[str, Any]:
    """The document's own metadata, from the JSON in its payload."""
    raw = getattr(doc, "payload", None)
    if isinstance(raw, str) and raw:
        try:
            found = json.loads(raw)
        except ValueError:
            found = None
        if isinstance(found, dict):
            return found
    return dict(getattr(doc, "metadata", None) or {})


def _not_found(error: Exception) -> bool:
    return getattr(error, "code", None) == "NOT_FOUND"


class Moss(VectorDB):
    def __init__(
        self,
        project_id: str | None = None,
        project_key: str | None = None,
        *,
        model: str = MODEL,
        refresh: int = REFRESH,
        cache_path: str | None = None,
        client: Any = None,
    ) -> None:
        """`model` is the embedding model a new index is made with.
        `cache_path` keeps downloaded indexes on disk, so a restarted worker
        skips the download while the cloud copy is unchanged. `client` is a
        MossClient, for tests."""
        super().__init__()
        self.name = f"moss/{model}"
        self._project_id = project_id or os.environ.get("SHIPVOICE_MOSS_PROJECT_ID", "")
        self._project_key = project_key or os.environ.get(
            "SHIPVOICE_MOSS_PROJECT_KEY", ""
        )
        if client is None and not (self._project_id and self._project_key):
            raise ValueError(
                "Moss needs your project id and key: pass project_id= and "
                "project_key=, or set SHIPVOICE_MOSS_PROJECT_ID and "
                "SHIPVOICE_MOSS_PROJECT_KEY."
            )
        self.model = model
        self.refresh = refresh
        self.cache_path = cache_path
        self._client_obj = client
        # The indexes the project has, once listed; and which are in memory.
        self._indexes: set[str] | None = None
        self._loaded: set[str] = set()
        self._lock = asyncio.Lock()

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            require("moss", "Moss", "moss")
            from moss import MossClient

            self._client_obj = MossClient(
                self._project_id, self._project_key, cache_path=self.cache_path
            )
        return self._client_obj

    async def _exists(self, collection: str) -> bool:
        # A yes is kept; a no is asked again, as another worker may have made
        # the index since this one last looked.
        if self._indexes is None or collection not in self._indexes:
            self._indexes = {i.name for i in await self._client.list_indexes()}
        return collection in self._indexes

    def _documents(self, docs: list[Document]) -> list[Any]:
        from moss import DocumentInfo

        return [
            DocumentInfo(
                id=d.id,
                text=d.text,
                metadata={
                    k: _text(v)
                    for k, v in d.metadata.items()
                    if _plain(v) and not k.startswith("_")
                },
                payload=json.dumps(d.metadata),
            )
            for d in docs
        ]

    # -- text in, text out: Moss embeds it ------------------------------------

    async def index(self, collection: str, docs: list[Document]) -> int:
        if not docs:
            return 0
        found = self._documents(docs)
        if await self._exists(collection):
            from moss import MutationOptions

            await self._client.add_docs(collection, found, MutationOptions(upsert=True))
        else:
            await self._client.create_index(collection, found, self.model)
            assert self._indexes is not None
            self._indexes.add(collection)
        # Searched next from the new version, not the one in memory.
        self._loaded.discard(collection)
        return len(docs)

    async def query(
        self,
        collection: str,
        text: str,
        top_k: int = 5,
        where: Mapping[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        if not await self._loaded_now(collection):
            return []
        from moss import QueryOptions

        result = await self._client.query(
            collection,
            text,
            QueryOptions(top_k=top_k, filter=_filter(dict(where or {}))),
        )
        return [
            RetrievedChunk(
                id=str(d.id),
                text=str(d.text or ""),
                score=float(d.score or 0.0),
                metadata=_metadata(d),
            )
            for d in result.docs
        ]

    async def load(self, collection: str) -> None:
        """Download the collection's index into memory now, so the first
        search doesn't wait for it (about 1.4 s in our test). A collection
        not made yet is skipped."""
        await self._loaded_now(collection)

    async def _loaded_now(self, collection: str) -> bool:
        """Bring the collection's index into memory, once. False when the
        project has no such index."""
        if collection in self._loaded:
            return True
        async with self._lock:
            if collection in self._loaded:
                return True
            if not await self._exists(collection):
                return False
            await self._client.load_index(
                collection,
                auto_refresh=self.refresh > 0,
                polling_interval_in_seconds=max(self.refresh, 1),
            )
            self._loaded.add(collection)
        return True

    # -- the vector calls, which Moss does not take ---------------------------

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        raise TypeError("Moss embeds the text itself; use index(), not upsert()")

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        raise TypeError(_TEXT_ONLY)

    # -- what a collection holds ----------------------------------------------

    async def delete(self, collection: str, ids: list[str]) -> None:
        if not ids or not await self._exists(collection):
            return
        await self._client.delete_docs(collection, list(ids))
        self._loaded.discard(collection)

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        if not await self._exists(collection):
            return {}
        try:
            docs = await self._client.get_docs(collection)
        except Exception as error:
            if _not_found(error):
                return {}
            raise
        return {str(d.id): _metadata(d) for d in docs}

    async def drop(self, collection: str) -> None:
        """Delete the whole collection's index from your Moss project."""
        if not await self._exists(collection):
            return
        if collection in self._loaded:
            await self._client.unload_index(collection)
            self._loaded.discard(collection)
        await self._client.delete_index(collection)
        assert self._indexes is not None
        self._indexes.discard(collection)

    async def check(self) -> None:
        """Raise if Moss refuses the project id and key. Lists the project's
        indexes and changes nothing."""
        self._indexes = {i.name for i in await self._client.list_indexes()}

    async def close(self) -> None:
        """Send Moss its final usage report and free the loaded indexes."""
        if self._client_obj is not None:
            await self._client_obj.close()


def from_settings(settings: Any) -> Moss:
    """The knowledge.moss plugin: Moss from a ShipVoice install's settings
    (moss_project_id, moss_project_key)."""
    key = reveal(settings.moss_project_key)
    if not settings.moss_project_id or not key:
        raise ValueError(
            "Problem: Moss selected but SHIPVOICE_MOSS_PROJECT_ID or "
            "SHIPVOICE_MOSS_PROJECT_KEY is blank.\n"
            "Cause: ShipVoice reaches your Moss project with its id and key.\n"
            "Fix: copy both from your project at moss.dev and set them."
        )
    return Moss(project_id=settings.moss_project_id, project_key=key)


plugin = Feature(
    "knowledge",
    "moss",
    from_settings,
    credentials=("SHIPVOICE_MOSS_PROJECT_ID", "SHIPVOICE_MOSS_PROJECT_KEY"),
)

__all__ = ["MODEL", "Moss", "from_settings", "plugin"]
