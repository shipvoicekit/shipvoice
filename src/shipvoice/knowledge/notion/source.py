"""Notion as a KnowledgeSource: the pages you list, and the pages under them.

    from shipvoice.knowledge import Knowledge
    from shipvoice.knowledge.notion import Notion

    knowledge = Knowledge(source=Notion(pages=["https://notion.so/..."]), db=db)

It reads through Notion's own MCP server, on an access token from Notion's
sign-in (SHIPVOICE_NOTION_TOKEN). Only the listed pages are read, with their
subpages down to `depth`, and no more than `limit` pages in all. A database
among them is read as the rows of its saved views.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
from typing import Any

import httpx

from shipvoice.knowledge import KnowledgeSource, SourceItem
from shipvoice.knowledge.notion.docs import NotionDocs
from shipvoice.sdk.plugins import DocPage, DocsNoAccess, DocsRefused

#: Rows read from one database view.
ROWS = 200


class Notion(KnowledgeSource):
    name = "notion"

    def __init__(
        self,
        pages: list[str],
        *,
        token: str | None = None,
        server: str | None = None,
        depth: int = 2,
        limit: int = 200,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        docs = NotionDocs()
        ids = [docs.id_of(p) for p in pages]
        unread = [p for p, i in zip(pages, ids, strict=True) if i is None]
        if unread:
            raise ValueError(f"not a Notion page link or id: {unread[0]!r}")
        if not ids:
            raise ValueError("list at least one Notion page")
        self.pages = [i for i in ids if i]
        self._token = token or os.environ.get("SHIPVOICE_NOTION_TOKEN", "")
        if not self._token:
            raise ValueError(
                "Notion needs an access token from Notion's sign-in: pass token=, "
                "or set SHIPVOICE_NOTION_TOKEN."
            )
        self._server = server
        self._depth = depth
        self._limit = limit
        self._docs = docs
        self._http = http
        self._fetched: dict[str, DocPage] = {}

    @property
    def key(self) -> str:
        chosen = ",".join(sorted(self.pages))
        return f"notion:{hashlib.sha256(chosen.encode()).hexdigest()[:12]}"

    def _values(self) -> dict[str, str]:
        values = {"access_token": self._token}
        if self._server:
            values["server"] = self._server
        return values

    async def items(self) -> list[SourceItem]:
        """The listed pages and their subpages. A listed page the token can't
        open is still listed, so it fails to read and keeps its old text; any
        other failure stops the listing, so nothing is removed."""
        self._fetched = {}
        found: list[SourceItem] = []
        seen: set[str] = set()
        async with contextlib.AsyncExitStack() as stack:
            client = self._http
            if client is None:
                client = await stack.enter_async_context(httpx.AsyncClient())
            session = await self._docs.open(client, self._values())
            queue: list[tuple[str, str, int]] = [(p, "", 0) for p in self.pages]
            while queue and len(found) < self._limit:
                page, parent, level = queue.pop(0)
                if page in seen:
                    continue
                seen.add(page)
                try:
                    got = await self._docs.fetch(client, session, page)
                except (DocsNoAccess, DocsRefused):
                    if parent:
                        continue  # a subpage gone from view: its parent says so
                    found.append(SourceItem(id=page, title=page, parent=parent))
                    continue
                if got.kind == "database":
                    got = await self._rows(client, session, got)
                self._fetched[page] = got
                found.append(
                    SourceItem(
                        id=page,
                        title=got.title,
                        url=f"https://www.notion.so/{page.replace('-', '')}",
                        changed=got.edited or "",
                        parent=parent,
                    )
                )
                if level < self._depth:
                    queue += [(sub, page, level + 1) for sub, _ in got.subpages]
        return found

    async def _rows(
        self, client: httpx.AsyncClient, session: Any, db: DocPage
    ) -> DocPage:
        lines: list[str] = []
        for view, name in db.views:
            rows, _more = await self._docs.view_rows(client, session, view)
            lines.append(name)
            for row in rows[:ROWS]:
                cells = [f"{k}: {v}" for k, v in row.items() if v not in (None, "", [])]
                lines.append("; ".join(cells))
            lines.append("")
        return DocPage(
            id=db.id,
            kind="database",
            title=db.title,
            path=db.path,
            edited=db.edited,
            body="\n".join(lines).strip(),
        )

    async def read(self, item: SourceItem) -> str:
        got = self._fetched.get(item.id)
        if got is None:
            raise DocsNoAccess("The token cannot open this page.")
        return f"{got.title}\n\n{got.body}".strip()
