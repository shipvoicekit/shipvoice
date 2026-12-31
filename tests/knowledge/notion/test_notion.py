"""Notion through ShipVoice's Docs capability.

Notion's MCP server is stood in for by the MCP SDK's own server mounted in
process, with the five tools this package calls, answering in the shapes
Notion's server answered on 2026-12-16 (a JSON object whose text is Notion's
markup).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

from shipvoice.knowledge.notion import DOCS, plugin
from shipvoice.knowledge.notion import test as check_sign_in
from shipvoice.knowledge.notion.workspace import page_id, read_fetch, read_search
from shipvoice.sdk.plugins import Docs, DocsNoAccess, DocsRefused, Session
from shipvoice.sdk.plugins.testing import load_integration

NOTION_URL = "https://mcp.notion.test/mcp"
TOKEN = "notion-standin-" + "t" * 12

HANDBOOK = "11111111-1111-4111-8111-111111111111"
PARKING = "22222222-2222-4222-8222-222222222222"
LOCKED = "33333333-3333-4333-8333-333333333333"
SERVICES = "44444444-4444-4444-8444-444444444444"
CLEANING = "55555555-5555-4555-8555-555555555555"
WHITENING = "66666666-6666-4666-8666-666666666666"
PAYROLL = "77777777-7777-4777-8777-777777777777"
VIEW = "view://88888888-8888-4888-8888-888888888888"
LEADS = "99999999-9999-4999-8999-999999999999"
LEADS_SOURCE = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def _url(pid: str) -> str:
    return "https://app.notion.com/p/" + pid.replace("-", "")


class Workspace:
    """A dental clinic's Notion, as the signed-in front desk sees it."""

    def __init__(self) -> None:
        self.bodies = {
            HANDBOOK: "Open Monday to Friday, 8 to 5.",
            PARKING: "Park behind the clinic, spots 4 to 9.",
            CLEANING: "A cleaning is 145 dollars.",
            WHITENING: "Whitening is 400 dollars.",
            PAYROLL: "Saturday shift pays time and a half.",
        }
        self.titles = {
            HANDBOOK: "Front desk handbook",
            PARKING: "Parking",
            LOCKED: "Owner notes",
            SERVICES: "Services",
            CLEANING: "Cleaning",
            WHITENING: "Whitening",
            PAYROLL: "Payroll",
            LEADS: "Leads",
        }
        self.under = {HANDBOOK: [PARKING, LOCKED]}
        self.categories = {CLEANING: "Hygiene", WHITENING: "Cosmetic"}
        self.transport: httpx.AsyncBaseTransport | None = None
        self.calls: list[str] = []
        self.created: list[dict[str, Any]] = []
        self.comments: list[tuple[str, str]] = []

    def _page(self, pid: str) -> str:
        subpages = "".join(
            f'<page url="{_url(s)}">{self.titles[s]}</page>\n'
            for s in self.under.get(pid, [])
        )
        text = (
            f'<page url="{_url(pid)}">\n<ancestor-path></ancestor-path>\n'
            f"<content>\n{self.bodies[pid]}\n{subpages}</content>\n</page>"
        )
        return json.dumps(
            {
                "metadata": {"type": "page"},
                "title": self.titles[pid],
                "url": _url(pid) + "?pvs=204",
                "text": text,
                "path": "Teamspace Home",
                "page_last_edited_at": "2026-12-16T10:00:00.000Z",
            }
        )

    def _database(self) -> str:
        state = {
            "name": "Services",
            "schema": {
                "Name": {"name": "Name", "type": "title"},
                "Category": {
                    "name": "Category",
                    "type": "select",
                    "options": [
                        {"color": "blue", "name": "Hygiene"},
                        {"color": "red", "name": "Cosmetic"},
                    ],
                },
            },
        }
        view = {"name": "All services", "type": "table"}
        text = (
            f'<database url="{_url(SERVICES)}">\n<data-sources>\n'
            f"<data-source-state>\n{json.dumps(state)}\n</data-source-state>\n"
            f'</data-sources>\n<views>\n<view url="{VIEW}">\n{json.dumps(view)}\n'
            "</view>\n</views>\n</database>"
        )
        return json.dumps(
            {
                "metadata": {"type": "database"},
                "title": "Services",
                "url": _url(SERVICES) + "?pvs=204",
                "text": text,
            }
        )

    def _leads(self) -> str:
        """The clinic's leads, as Notion fetched one on 2026-12-16: a status
        keeps its options in groups, and a system time is read only."""
        state = {
            "name": "Leads",
            "schema": {
                "Name": {"name": "Name", "type": "title"},
                "Phone": {"name": "Phone", "type": "phone_number"},
                "Status": {
                    "name": "Status",
                    "type": "status",
                    "groups": {
                        "to_do": [{"name": "New"}],
                        "complete": [{"color": "green", "name": "Called"}],
                    },
                },
                "Visits": {"name": "Visits", "type": "number"},
                "Wants callback": {"name": "Wants callback", "type": "checkbox"},
                "Call on": {"name": "Call on", "type": "date"},
                "Created": {
                    "name": "Created",
                    "type": "created_time",
                    "readOnly": True,
                },
            },
            "url": f"collection://{LEADS_SOURCE}",
        }
        text = (
            f'<database url="{_url(LEADS)}">\n<data-sources>\n'
            f'<data-source url="collection://{LEADS_SOURCE}">\n'
            f"<data-source-state>\n{json.dumps(state)}\n</data-source-state>\n"
            "</data-source>\n</data-sources>\n</database>"
        )
        return json.dumps(
            {
                "metadata": {"type": "database"},
                "title": "Leads",
                "url": _url(LEADS),
                "text": text,
            }
        )

    def server(self) -> FastMCP:
        server = FastMCP(
            "notion", host="mcp.notion.test", stateless_http=True, json_response=True
        )

        @server.tool(name="notion-search")
        def search(query: str, page_size: int = 20) -> str:
            self.calls.append(f"search {query}")
            asked = query.lower()
            found = [
                {
                    "id": pid,
                    "title": self.titles[pid],
                    "url": _url(pid),
                    "type": "database" if pid in (SERVICES, LEADS) else "page",
                    "highlight": self.bodies.get(pid, ""),
                    "timestamp": "2026-12-16T10:00:00.000Z",
                    "path": "Teamspace Home",
                }
                for pid in self.titles
                if pid != LOCKED
                and (
                    asked in self.titles[pid].lower()
                    or asked in self.bodies.get(pid, "").lower()
                )
            ]
            return json.dumps({"results": found, "type": "workspace_search"})

        @server.tool(name="notion-fetch")
        def fetch(id: str, include_file_urls: bool = False) -> str:
            self.calls.append(f"fetch {id}")
            pid = page_id(id)
            if pid == LOCKED or pid not in self.titles:
                raise ValueError(
                    "Could not find page. It may not exist or you may have no access."
                )
            if pid == SERVICES:
                return self._database()
            if pid == LEADS:
                return self._leads()
            return self._page(pid)

        @server.tool(name="notion-query-data-sources")
        def query(mode: str, view_url: str = "") -> str:
            self.calls.append(f"query {mode} {view_url}")
            assert (mode, view_url) == ("view", VIEW)
            rows = [
                {"Name": self.titles[r], "Category": self.categories[r], "url": _url(r)}
                for r in (CLEANING, WHITENING)
            ]
            return json.dumps({"results": rows, "has_more": False})

        @server.tool(name="notion-create-pages")
        def create(parent: dict[str, Any], pages: list[dict[str, Any]]) -> str:
            self.calls.append(f"create {parent}")
            if parent.get("data_source_id") != LEADS_SOURCE:
                raise ValueError("Could not find data_source with ID.")
            self.created.extend({"parent": parent, **p} for p in pages)
            return json.dumps(
                {"pages": [{"id": CLEANING, "url": _url(CLEANING), "properties": {}}]}
            )

        @server.tool(name="notion-create-comment")
        def comment(page_id: str, markdown: str) -> str:
            self.calls.append(f"comment {page_id}")
            self.comments.append((page_id, markdown))
            return json.dumps({"result": "Comment added", "discussion_id": "d1"})

        return server


# The answers Notion's server gives, read without the network.


def test_a_search_answer_reads_as_pages_and_databases():
    answer = json.dumps(
        {
            "results": [
                {
                    "id": SERVICES,
                    "title": "Services",
                    "type": "database",
                    "highlight": "**Cleaning** is 145",
                    "path": "Teamspace Home",
                },
                {"id": "not-an-id", "title": "Broken", "type": "page"},
                {"id": PARKING, "title": "Parking", "type": "page"},
            ]
        }
    )
    found = read_search(answer)
    assert [(f.id, f.kind, f.title) for f in found] == [
        (SERVICES, "database", "Services"),
        (PARKING, "page", "Parking"),
    ]
    assert found[0].snippet == "Cleaning is 145"


def test_a_fetched_page_keeps_its_text_and_names_its_subpages():
    page = read_fetch(Workspace()._page(HANDBOOK), HANDBOOK)
    assert page.id == HANDBOOK
    assert page.body.startswith("Open Monday to Friday, 8 to 5.")
    assert "<" not in page.body
    assert page.subpages == [(PARKING, "Parking"), (LOCKED, "Owner notes")]


def test_a_fetched_database_names_its_views_and_the_properties_rows_can_be_picked_by():
    db = read_fetch(Workspace()._database(), SERVICES)
    assert db.kind == "database"
    assert db.views == [(VIEW, "All services")]
    assert db.properties == [("Category", ["Hygiene", "Cosmetic"])]


def test_a_fetched_database_names_its_data_source_and_the_columns_an_agent_can_fill():
    db = read_fetch(Workspace()._leads(), LEADS)
    assert db.data_source == LEADS_SOURCE
    assert db.properties == [("Status", ["New", "Called"])]
    assert [(name, kind) for name, kind, _ in db.columns] == [
        ("Name", "title"),
        ("Phone", "phone_number"),
        ("Status", "status"),
        ("Visits", "number"),
        ("Wants callback", "checkbox"),
        ("Call on", "date"),
    ]


def test_a_link_or_an_id_names_the_same_page():
    assert page_id(_url(PARKING) + "?pvs=204") == PARKING
    assert page_id(PARKING.replace("-", "")) == PARKING
    assert page_id("no id here") is None


def _run(
    notion: Workspace, body: Callable[[httpx.AsyncClient, Session], Awaitable[Any]]
) -> Any:
    async def go() -> Any:
        server = notion.server()
        inner = httpx.ASGITransport(app=server.streamable_http_app())

        class ToNotion(httpx.AsyncBaseTransport):
            async def handle_async_request(
                self, request: httpx.Request
            ) -> httpx.Response:
                assert request.headers["Authorization"] == f"Bearer {TOKEN}"
                return await inner.handle_async_request(request)

        async with (
            server.session_manager.run(),
            httpx.AsyncClient(transport=ToNotion()) as client,
        ):
            timeout = client.timeout
            s = await DOCS.open(client, {"access_token": TOKEN, "server": NOTION_URL})
            out = await body(client, s)
            # The sign-in went on these calls only: the lent client is as it was, and open.
            assert "authorization" not in client.headers
            assert client.timeout == timeout
            assert not client.is_closed
            return out

    return asyncio.run(go())


def test_the_plugin_loads_offers_docs_and_names_notion_s_server():
    assert load_integration("notion") is plugin
    assert isinstance(plugin.docs, Docs)
    assert plugin.mcp_server == "https://mcp.notion.com/mcp"


def test_a_search_and_a_fetch_go_through_notion_s_server_on_the_sign_in():
    async def body(client: httpx.AsyncClient, s: Session) -> Any:
        found = await DOCS.search(client, s, "parking")
        page = await DOCS.fetch(client, s, _url(HANDBOOK))
        return found, page

    found, page = _run(Workspace(), body)
    assert [(f.id, f.kind) for f in found] == [(PARKING, "page")]
    assert page.body.startswith("Open Monday to Friday")


def test_a_page_the_account_cannot_open_says_so():
    async def body(client: httpx.AsyncClient, s: Session) -> Any:
        try:
            await DOCS.fetch(client, s, LOCKED)
        except DocsNoAccess:
            return "no access"
        return "read"

    assert _run(Workspace(), body) == "no access"


def test_a_view_s_rows_a_new_row_and_a_comment():
    notion = Workspace()

    async def body(client: httpx.AsyncClient, s: Session) -> Any:
        rows, more = await DOCS.view_rows(client, s, VIEW)
        made = await DOCS.add_row(client, s, LEADS_SOURCE, {"Name": "Ana"})
        await DOCS.comment(client, s, PARKING, "Call back at 5.")
        return rows, more, made

    rows, more, made = _run(notion, body)
    assert [r["Name"] for r in rows] == ["Cleaning", "Whitening"] and more is False
    assert made == _url(CLEANING)
    assert notion.created[0]["properties"] == {"Name": "Ana"}
    assert notion.comments == [(PARKING, "Call back at 5.")]


def test_a_row_for_a_data_source_notion_lacks_is_not_written():
    async def body(client: httpx.AsyncClient, s: Session) -> Any:
        try:
            await DOCS.add_row(client, s, "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", {})
        except DocsRefused:
            return "refused"
        except DocsNoAccess:
            return "no access"
        return "written"

    assert _run(Workspace(), body) in ("refused", "no access")


def test_the_sign_in_test_answers_when_notion_does():
    async def body(client: httpx.AsyncClient, s: Session) -> Any:
        return await check_sign_in(
            client, {"access_token": TOKEN, "server": NOTION_URL}
        )

    outcome = _run(Workspace(), body)
    assert outcome.ok
