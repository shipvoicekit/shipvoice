"""Cloudflare Vectorize as a VectorDB: indexes in your own Cloudflare account.

    from shipvoice.vectordb.vectorize import Vectorize

    db = Vectorize()         # SHIPVOICE_VECTORIZE_ACCOUNT_ID, SHIPVOICE_VECTORIZE_API_TOKEN
    db = Vectorize(account_id="...", api_token="...")

Each ShipVoice collection gets its own Vectorize index, `shipvoice-<collection>`
(a long or unusual collection name gets a short name made from a hash, and
the index's description says which collection it holds), so one client's
documents never mix with another's and `drop()` deletes the client's index.
The first write makes the index: vectors sized to the embedding and compared
by cosine, with metadata indexes on `source`, `item` and `parent`, the keys
Knowledge filters on. A `where` on any other key is applied after the vector
search, over more candidates.

The token needs the account's Vectorize Edit permission. Each vector's id is a
UUID made from the document's id, which rides in its metadata with the text and
the document's whole metadata as JSON, so it reads back exactly as written.
Vectorize keeps at most 10 KiB of metadata per vector, and applies a write
within a few seconds, not at once. A Workers Paid account holds 50,000 indexes
and a free one 100.
"""

from __future__ import annotations

import asyncio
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
    EmbeddingMismatch,
    OpenAIEmbedding,
    RetrievedChunk,
    VectorDB,
)

# Vector ids are UUIDs derived from the document id here.
_IDS = uuid.UUID("c3a9e5d1-7b2f-4e8a-9c6d-1f0b8a4e2d77")
_NAME = re.compile(r"[a-z][a-z0-9-]{0,63}")

#: The metadata keys this module writes beside the document's own.
TEXT = "text"
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"
#: The metadata keys each index filters on.
FILTERS = ("source", "item", "parent")
#: Most metadata Vectorize keeps for one vector, in bytes.
MAX_METADATA = 10 * 1024

#: Vectors one write sends, ids one read asks for, ids one list page holds.
BATCH = 1000
READ = 20
PAGE = 1000
#: How many more candidates a search reads when it filters after the search,
#: and the most a search that returns metadata may ask for.
WIDEN = 10
TOP_K = 50
#: How long a new index's metadata indexes may take to appear, in seconds.
SETTLE = 60.0


def _vector_id(doc_id: str) -> str:
    return str(uuid.uuid5(_IDS, doc_id))


def _plain(value: Any) -> bool:
    return isinstance(value, bool | int | float | str)


def _missing(error: Exception) -> bool:
    """Whether Cloudflare answered that the index does not exist."""
    status = getattr(error, "status_code", None)
    text = str(error).lower()
    return status == 404 or "not_found" in text or "not found" in text


class Vectorize(VectorDB):
    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        *,
        prefix: str = "shipvoice-",
        embed: Embed | None = None,
        client: Any = None,
    ) -> None:
        """`account_id` is the Cloudflare account that holds the indexes, and
        `api_token` a token with its Vectorize Edit permission. `prefix` starts
        every index name. `client` is the cloudflare package's AsyncCloudflare,
        for tests."""
        super().__init__(embed=embed)
        self.account_id = account_id or os.environ.get(
            "SHIPVOICE_VECTORIZE_ACCOUNT_ID", ""
        )
        self._api_token = api_token or os.environ.get(
            "SHIPVOICE_VECTORIZE_API_TOKEN", ""
        )
        if not self.account_id:
            raise ValueError(
                "Vectorize needs your Cloudflare account ID: pass account_id=, or "
                "set SHIPVOICE_VECTORIZE_ACCOUNT_ID."
            )
        if client is None and not self._api_token:
            raise ValueError(
                "Vectorize needs an API token with Vectorize Edit: pass api_token=, "
                "or set SHIPVOICE_VECTORIZE_API_TOKEN."
            )
        self.prefix = prefix
        self._client_obj = client
        self._sizes: dict[str, int] = {}

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            require("vectorize", "Vectorize", "cloudflare")
            from cloudflare import AsyncCloudflare

            self._client_obj = AsyncCloudflare(api_token=self._api_token)
        return self._client_obj

    @property
    def _indexes(self) -> Any:
        return self._client.vectorize.indexes

    async def close(self) -> None:
        """Close the connection to Cloudflare."""
        if self._client_obj is not None:
            await self._client_obj.close()

    def index_name(self, collection: str) -> str:
        """The index a collection is kept in. Index names are lowercase
        letters, digits and `-`, at most 64; any other name gets its own short
        name made from a hash, so two collections never share one."""
        name = f"{self.prefix}{collection}"
        if _NAME.fullmatch(name):
            return name
        safe = re.sub(r"[^a-z0-9-]", "-", name.lower())[:30].rstrip("-")
        return f"{safe}-{hashlib.sha256(collection.encode()).hexdigest()[:16]}"

    async def _ready(self, collection: str, size: int | None = None) -> bool:
        """Whether the collection's index exists. With `size`, a missing one is
        made for vectors of that size; an existing one must hold that size."""
        name = self.index_name(collection)
        if name not in self._sizes:
            try:
                found = await self._indexes.get(name, account_id=self.account_id)
            except Exception as error:
                if not _missing(error):
                    raise
                if size is None:
                    return False
                await self._make(collection, size)
                self._sizes[name] = size
            else:
                self._sizes[name] = int(found.config.dimensions)
        have = self._sizes[name]
        if size is not None and size != have:
            raise EmbeddingMismatch(
                f"Vectorize index {name!r} holds vectors of {have} numbers, and the "
                f"embedding makes {size}; use another collection, or an embedding "
                f"of size {have}"
            )
        return True

    async def _make(self, collection: str, size: int) -> None:
        name = self.index_name(collection)
        try:
            await self._indexes.create(
                account_id=self.account_id,
                name=name,
                config={"dimensions": size, "metric": "cosine"},
                description=f"ShipVoice knowledge for {collection}"[:300],
            )
        except Exception as error:
            # Another worker made it first.
            if (
                "already exists" not in str(error).lower()
                and "duplicate" not in str(error).lower()
            ):
                raise
        # Vectors written before a metadata index exists are never filtered by
        # it, so the first write waits until all of them are there.
        for key in FILTERS:
            try:
                await self._indexes.metadata_index.create(
                    name,
                    account_id=self.account_id,
                    index_type="string",
                    property_name=key,
                )
            except Exception as error:
                if "already exists" not in str(error).lower():
                    raise
        waited = 0.0
        while True:
            listed = await self._indexes.metadata_index.list(
                name, account_id=self.account_id
            )
            have = {m.property_name for m in (listed.metadata_indexes or [])}
            if set(FILTERS) <= have:
                return
            if waited >= SETTLE:
                raise TimeoutError(
                    f"Vectorize index {name!r} still lacks metadata indexes for "
                    f"{sorted(set(FILTERS) - have)} after {SETTLE:.0f} seconds; "
                    "try again in a minute"
                )
            await asyncio.sleep(1.0)
            waited += 1.0

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        await self._ready(collection, len(vectors[0]))
        name = self.index_name(collection)
        lines = []
        for d, v in zip(docs, vectors, strict=True):
            metadata = {
                **{k: str(d.metadata[k]) for k in FILTERS if _plain(d.metadata.get(k))},
                DOC_ID: d.id,
                TEXT: d.text,
                METADATA: json.dumps(d.metadata),
            }
            line = json.dumps(
                {"id": _vector_id(d.id), "values": v, "metadata": metadata}
            )
            if len(json.dumps(metadata).encode()) > MAX_METADATA:
                raise ValueError(
                    f"Document {d.id!r} is too long for Vectorize, which keeps at "
                    f"most {MAX_METADATA} bytes of text and metadata per vector; "
                    "split it into smaller chunks"
                )
            lines.append(line)
        for i in range(0, len(lines), BATCH):
            await self._indexes.upsert(
                name,
                account_id=self.account_id,
                body="\n".join(lines[i : i + BATCH]).encode(),
                extra_headers={"Content-Type": "application/x-ndjson"},
            )

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        if not await self._ready(collection):
            return []
        await self._ready(collection, len(vector))
        before = {k: str(v) for k, v in where.items() if k in FILTERS}
        after = {k: v for k, v in where.items() if k not in FILTERS}
        limit = min(TOP_K, top_k * WIDEN if after else top_k)
        found = await self._indexes.query(
            self.index_name(collection),
            account_id=self.account_id,
            vector=vector,
            top_k=limit,
            return_metadata="all",
            **({"filter": before} if before else {}),
        )
        hits: list[RetrievedChunk] = []
        for match in found.matches or []:
            stored = dict(match.metadata or {})
            metadata = json.loads(stored.get(METADATA) or "{}")
            if any(metadata.get(k) != v for k, v in after.items()):
                continue
            hits.append(
                RetrievedChunk(
                    id=stored[DOC_ID],
                    text=stored.get(TEXT) or "",
                    score=float(match.score or 0.0),
                    metadata=metadata,
                )
            )
        return hits[:top_k]

    async def delete(self, collection: str, ids: list[str]) -> None:
        if not ids or not await self._ready(collection):
            return
        name = self.index_name(collection)
        keys = [_vector_id(i) for i in ids]
        for i in range(0, len(keys), BATCH):
            await self._indexes.delete_by_ids(
                name, account_id=self.account_id, ids=keys[i : i + BATCH]
            )

    async def drop(self, collection: str) -> None:
        """Remove everything stored for this collection at once: its index."""
        name = self.index_name(collection)
        try:
            await self._indexes.delete(name, account_id=self.account_id)
        except Exception as error:
            if not _missing(error):
                raise
        self._sizes.pop(name, None)

    async def _read(self, name: str, keys: list[str]) -> list[dict[str, Any]]:
        """The metadata of these vectors, of those that exist."""
        found = []
        async for vector in self._indexes.get_by_ids(
            name, account_id=self.account_id, ids=keys
        ):
            found.append(dict(vector.metadata or {}))
        return found

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        if not await self._ready(collection):
            return {}
        name = self.index_name(collection)
        found: dict[str, dict[str, Any]] = {}
        cursor: str | None = None
        while True:
            page = await self._indexes.list_vectors(
                name,
                account_id=self.account_id,
                count=PAGE,
                **({"cursor": cursor} if cursor else {}),
            )
            keys = [v.id for v in page.vectors]
            reads = [
                self._read(name, keys[i : i + READ]) for i in range(0, len(keys), READ)
            ]
            for got in await asyncio.gather(*reads):
                for stored in got:
                    found[stored[DOC_ID]] = json.loads(stored.get(METADATA) or "{}")
            if not page.is_truncated or not page.next_cursor:
                return found
            cursor = page.next_cursor


def from_settings(settings: Any) -> Vectorize:
    """The knowledge.vectorize plugin: Vectorize from a ShipVoice install's
    settings (vectorize_account_id, vectorize_api_token, openai_api_key,
    embedding_model)."""
    account_id = reveal(settings.vectorize_account_id)
    if not account_id:
        raise ValueError(
            "Problem: Cloudflare Vectorize selected but SHIPVOICE_VECTORIZE_ACCOUNT_ID "
            "is blank.\n"
            "Cause: ShipVoice keeps knowledge in Vectorize indexes in your own "
            "Cloudflare account.\n"
            "Fix: copy the Account ID from the Cloudflare dashboard and set "
            "SHIPVOICE_VECTORIZE_ACCOUNT_ID."
        )
    api_token = reveal(settings.vectorize_api_token)
    if not api_token:
        raise ValueError(
            "Problem: Cloudflare Vectorize selected but SHIPVOICE_VECTORIZE_API_TOKEN "
            "is blank.\n"
            "Cause: ShipVoice makes and writes the indexes, which needs Vectorize Edit.\n"
            "Fix: create an API token with the account's Vectorize Edit permission "
            "and set SHIPVOICE_VECTORIZE_API_TOKEN."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Cloudflare Vectorize selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return Vectorize(
        account_id=account_id,
        api_token=api_token,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "vectorize",
    from_settings,
    credentials=(
        "SHIPVOICE_VECTORIZE_ACCOUNT_ID",
        "SHIPVOICE_VECTORIZE_API_TOKEN",
        "OPENAI_API_KEY",
    ),
)

__all__ = ["Vectorize", "from_settings", "plugin"]
