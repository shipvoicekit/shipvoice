"""Turbopuffer as a VectorDB: namespaces in your own turbopuffer organization.

    from shipvoice.vectordb.turbopuffer import Turbopuffer

    db = Turbopuffer()       # SHIPVOICE_TURBOPUFFER_API_KEY, SHIPVOICE_TURBOPUFFER_REGION
    db = Turbopuffer(api_key="...", region="gcp-us-central1")

Each collection is its own turbopuffer namespace, named `shipvoice-` and the
collection's name, so one client's documents never mix with another's and go
away with their namespace. A namespace is made by its first write, with
vectors compared by cosine distance and a `text` attribute indexed for
keyword search.

The document's metadata is kept whole as JSON, so it reads back exactly as
written, and its plain values are also copied beside it, where `where`
filters on them.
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

# Row ids are UUIDs derived from document ids in this namespace.
_IDS = uuid.UUID("4f8a2c6e-1b3d-4e5f-9a7b-2c4d6e8f0a13")

#: The start of every namespace this module writes.
PREFIX = "shipvoice-"
#: The attributes this module writes, beside the plain metadata values.
TEXT = "text"
DOC_ID = "shipvoice_id"
METADATA = "shipvoice_metadata"

#: How many rows one write carries, and one page of `stored` reads.
BATCH = 500
PAGE = 1000

_NAMESPACE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_RESERVED = {"id", "vector", TEXT, DOC_ID, METADATA}


def _row_id(doc_id: str) -> str:
    return str(uuid.uuid5(_IDS, doc_id))


def _plain(key: str, value: Any) -> bool:
    """A metadata value copied beside the document, where `where` filters on
    it: text, a number or a boolean, under a name turbopuffer allows."""
    if key in _RESERVED or key.startswith("$") or not key:
        return False
    return isinstance(value, bool | int | float | str)


def _metadata(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get(METADATA)
    return json.loads(raw) if isinstance(raw, str) else {}


class Turbopuffer(VectorDB):
    def __init__(
        self,
        api_key: str | None = None,
        region: str | None = None,
        *,
        prefix: str = PREFIX,
        embed: Embed | None = None,
        client: Any = None,
    ) -> None:
        """`region` is where your turbopuffer organization keeps data, such as
        gcp-us-central1 or aws-us-east-1. `prefix` starts every namespace this
        writes. `client` is an AsyncTurbopuffer, for tests."""
        super().__init__(embed=embed)
        self._api_key = (
            api_key
            or os.environ.get("SHIPVOICE_TURBOPUFFER_API_KEY")
            or os.environ.get("TURBOPUFFER_API_KEY", "")
        )
        self.region = (
            region
            or os.environ.get("SHIPVOICE_TURBOPUFFER_REGION")
            or os.environ.get("TURBOPUFFER_REGION", "")
        )
        if client is None and not self._api_key:
            raise ValueError(
                "Turbopuffer needs your API key: pass api_key=, or set "
                "SHIPVOICE_TURBOPUFFER_API_KEY."
            )
        if client is None and not self.region:
            raise ValueError(
                "Turbopuffer needs your region, such as gcp-us-central1: pass "
                "region=, or set SHIPVOICE_TURBOPUFFER_REGION."
            )
        self.prefix = prefix
        self._client_obj = client

    @property
    def _client(self) -> Any:
        if self._client_obj is None:
            require("turbopuffer", "Turbopuffer", "turbopuffer")
            from turbopuffer import AsyncTurbopuffer

            self._client_obj = AsyncTurbopuffer(
                api_key=self._api_key, region=self.region
            )
        return self._client_obj

    async def close(self) -> None:
        """Close the client's connections."""
        if self._client_obj is not None:
            await self._client_obj.close()

    def namespace(self, collection: str) -> str:
        """The namespace a collection is kept in. Namespace names are letters,
        digits, `-`, `_` and `.`, at most 128; any other name gets its own
        short name made from a hash, so two collections never share one."""
        name = f"{self.prefix}{collection}"
        if _NAMESPACE.match(name):
            return name
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:100]
        return f"{safe}-{hashlib.sha256(collection.encode()).hexdigest()[:16]}"

    def _ns(self, collection: str) -> Any:
        return self._client.namespace(self.namespace(collection))

    async def upsert(
        self, collection: str, docs: list[Document], vectors: list[list[float]]
    ) -> None:
        rows = [
            {
                **{k: m for k, m in d.metadata.items() if _plain(k, m)},
                "id": _row_id(d.id),
                "vector": v,
                TEXT: d.text,
                DOC_ID: d.id,
                METADATA: json.dumps(d.metadata),
            }
            for d, v in zip(docs, vectors, strict=True)
        ]
        ns = self._ns(collection)
        for i in range(0, len(rows), BATCH):
            await ns.write(
                upsert_rows=rows[i : i + BATCH],
                distance_metric="cosine_distance",
                schema={
                    TEXT: {"type": "string", "full_text_search": True},
                    METADATA: {"type": "string", "filterable": False},
                },
            )

    async def search(
        self,
        collection: str,
        vector: list[float],
        top_k: int,
        where: dict[str, Any],
    ) -> list[RetrievedChunk]:
        from turbopuffer import NotFoundError

        conditions = [(k, "Eq", v) for k, v in where.items()]
        filters: Any = None
        if len(conditions) == 1:
            filters = conditions[0]
        elif conditions:
            filters = ("And", conditions)
        try:
            result = await self._ns(collection).query(
                rank_by=("vector", "ANN", vector),
                top_k=top_k,
                include_attributes=[TEXT, DOC_ID, METADATA],
                **({"filters": filters} if filters else {}),
            )
        except NotFoundError:
            return []
        return [
            RetrievedChunk(
                id=str(row.get(DOC_ID) or row["id"]),
                text=str(row.get(TEXT) or ""),
                score=1.0 - float(row.get("$dist") or 0.0),
                metadata=_metadata(row),
            )
            for row in result.raw_rows or []
        ]

    async def delete(self, collection: str, ids: list[str]) -> None:
        if not ids:
            return
        from turbopuffer import NotFoundError

        row_ids = [_row_id(i) for i in ids]
        ns = self._ns(collection)
        try:
            for i in range(0, len(row_ids), BATCH):
                await ns.write(deletes=row_ids[i : i + BATCH])
        except NotFoundError:
            return

    async def drop(self, collection: str) -> None:
        """Remove everything stored for this collection at once: its namespace."""
        from turbopuffer import NotFoundError

        try:
            await self._ns(collection).delete_all()
        except NotFoundError:
            return

    async def stored(self, collection: str) -> dict[str, dict[str, Any]]:
        from turbopuffer import NotFoundError

        ns = self._ns(collection)
        found: dict[str, dict[str, Any]] = {}
        last: str | None = None
        while True:
            try:
                page = await ns.query(
                    rank_by=("id", "asc"),
                    top_k=PAGE,
                    include_attributes=[DOC_ID, METADATA],
                    **({"filters": ("id", "Gt", last)} if last else {}),
                )
            except NotFoundError:
                return found
            rows = page.raw_rows or []
            for row in rows:
                found[str(row.get(DOC_ID) or row["id"])] = _metadata(row)
            if len(rows) < PAGE:
                return found
            last = str(rows[-1]["id"])


def from_settings(settings: Any) -> Turbopuffer:
    """The knowledge.turbopuffer plugin: Turbopuffer from a ShipVoice install's
    settings (turbopuffer_api_key, turbopuffer_region, openai_api_key,
    embedding_model)."""
    api_key = reveal(settings.turbopuffer_api_key)
    if not api_key:
        raise ValueError(
            "Problem: Turbopuffer selected but SHIPVOICE_TURBOPUFFER_API_KEY is "
            "blank.\n"
            "Cause: ShipVoice reaches your turbopuffer organization with your API "
            "key.\n"
            "Fix: make an API key at turbopuffer.com/dashboard and set "
            "SHIPVOICE_TURBOPUFFER_API_KEY."
        )
    if not settings.turbopuffer_region:
        raise ValueError(
            "Problem: Turbopuffer selected but SHIPVOICE_TURBOPUFFER_REGION is "
            "blank.\n"
            "Cause: turbopuffer keeps each organization's data in one region.\n"
            "Fix: set SHIPVOICE_TURBOPUFFER_REGION to your region, such as "
            "gcp-us-central1."
        )
    key = reveal(settings.openai_api_key)
    if not key:
        raise ValueError(
            "Problem: Turbopuffer selected but OPENAI_API_KEY is blank.\n"
            "Cause: the text is embedded with OpenAI, so without a key it fails "
            "on the first index or query.\n"
            "Fix: set OPENAI_API_KEY (the embedding client key)."
        )
    return Turbopuffer(
        api_key=api_key,
        region=settings.turbopuffer_region,
        embed=OpenAIEmbedding(model=settings.embedding_model, api_key=key),
    )


plugin = Feature(
    "knowledge",
    "turbopuffer",
    from_settings,
    credentials=(
        "SHIPVOICE_TURBOPUFFER_API_KEY",
        "SHIPVOICE_TURBOPUFFER_REGION",
        "OPENAI_API_KEY",
    ),
)

__all__ = ["Turbopuffer", "from_settings", "plugin"]
