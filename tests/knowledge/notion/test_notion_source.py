"""Notion as a KnowledgeSource, against the stand-in Notion MCP server: the
listed pages and their subpages are synced, and a page the sign-in can't open
fails without removing anything."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from shipvoice.knowledge import Knowledge
from shipvoice.knowledge.notion import Notion
from tests.knowledge.notion.test_notion import (
    HANDBOOK,
    LOCKED,
    NOTION_URL,
    PARKING,
    SERVICES,
    TOKEN,
    Workspace,
)
from tests.vectordb.test_vectordb import MemoryDB, letters


def _sync(notion: Workspace, knowledge_of, *runs):
    async def go():
        server = notion.server()
        inner = httpx.ASGITransport(app=server.streamable_http_app())
        async with (
            server.session_manager.run(),
            httpx.AsyncClient(transport=inner) as http,
        ):
            k = knowledge_of(http)
            return [await run(k) for run in runs]

    return asyncio.run(go())


def source(http, pages, **kw):
    return Notion(pages=pages, token=TOKEN, server=NOTION_URL, http=http, **kw)


def test_the_listed_page_and_its_subpages_are_synced_and_searchable():
    db = MemoryDB(embed=letters)

    async def sync(k):
        return await k.sync()

    async def search(k):
        return await k.search("parking spots", limit=5)

    report, found = _sync(
        Workspace(),
        lambda http: Knowledge(source=source(http, [HANDBOOK]), db=db),
        sync,
        search,
    )

    assert report.added == 2  # the handbook and parking; the locked page is skipped
    assert {p.title for p in found} == {"Front desk handbook", "Parking"}
    stored = asyncio.run(db.stored(next(iter(db.rows))))
    assert {m["parent"] for m in stored.values()} == {"", HANDBOOK}


def test_a_database_is_read_as_its_view_rows():
    db = MemoryDB(embed=letters)
    (report,) = _sync(
        Workspace(),
        lambda http: Knowledge(source=source(http, [SERVICES]), db=db),
        lambda k: k.sync(),
    )
    assert report.added == 1
    (doc,) = [d for d, _ in next(iter(db.rows.values())).values()]
    assert "Cleaning" in doc.text


def test_a_listed_page_the_sign_in_cannot_open_fails_and_removes_nothing():
    db = MemoryDB(embed=letters)
    notion = Workspace()
    _sync(
        notion,
        lambda http: Knowledge(source=source(http, [HANDBOOK, PARKING]), db=db),
        lambda k: k.sync(),
    )
    notion.titles.pop(HANDBOOK)  # the handbook is no longer shared
    (again,) = _sync(
        notion,
        lambda http: Knowledge(source=source(http, [HANDBOOK, PARKING]), db=db),
        lambda k: k.sync(),
    )
    assert again.failed == 1 and again.removed == 0


def test_only_the_locked_page_listed_counts_as_failed():
    db = MemoryDB(embed=letters)
    (report,) = _sync(
        Workspace(),
        lambda http: Knowledge(source=source(http, [LOCKED]), db=db),
        lambda k: k.sync(),
    )
    assert (report.added, report.failed) == (0, 1)


def test_the_page_list_sets_the_key_so_two_lists_share_a_collection():
    a = Notion(pages=[HANDBOOK], token="t")
    b = Notion(pages=[PARKING], token="t")
    assert a.key != b.key and a.key == Notion(pages=[HANDBOOK], token="t").key


def test_a_token_and_real_page_links_are_required(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_NOTION_TOKEN", raising=False)
    with pytest.raises(ValueError, match="SHIPVOICE_NOTION_TOKEN"):
        Notion(pages=[HANDBOOK])
    with pytest.raises(ValueError, match="not a Notion page"):
        Notion(pages=["hello"], token="t")
