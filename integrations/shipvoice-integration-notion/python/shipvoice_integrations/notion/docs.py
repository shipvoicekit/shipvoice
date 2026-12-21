"""Notion behind ShipVoice's Docs capability."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from shipvoice_integrations.notion import workspace as w
from shipvoice_sdk.integrations import DocFound, DocPage, Session


class NotionDocs:
    """A client's Notion, as its sign-in sees it, through Notion's MCP server."""

    def id_of(self, url_or_id: str) -> str | None:
        return w.page_id(url_or_id)

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        return Session(
            token=values.get("access_token") or "", base=values.get("server") or w.MCP
        )

    async def search(
        self, client: httpx.AsyncClient, s: Session, query: str, limit: int = 20
    ) -> list[DocFound]:
        return w.read_search(
            await w.call(client, s, w.SEARCH, {"query": query, "page_size": limit})
        )

    async def fetch(
        self, client: httpx.AsyncClient, s: Session, url_or_id: str
    ) -> DocPage:
        return w.read_fetch(
            await w.call(client, s, w.FETCH, {"id": url_or_id}), url_or_id
        )

    async def view_rows(
        self, client: httpx.AsyncClient, s: Session, view: str
    ) -> tuple[list[dict[str, Any]], bool]:
        return w.read_rows(
            await w.call(client, s, w.QUERY, {"mode": "view", "view_url": view})
        )

    async def add_row(
        self,
        client: httpx.AsyncClient,
        s: Session,
        data_source: str,
        properties: Mapping[str, Any],
    ) -> str:
        raw = await w.call(
            client,
            s,
            w.CREATE,
            {
                "parent": {"data_source_id": data_source},
                "pages": [{"properties": dict(properties)}],
            },
        )
        made = [p for p in w._answer(raw).get("pages") or [] if isinstance(p, Mapping)]
        return str(made[0].get("url") or "") if made else ""

    async def comment(
        self, client: httpx.AsyncClient, s: Session, page: str, text: str
    ) -> None:
        await w.call(client, s, w.COMMENT, {"page_id": page, "markdown": text})
