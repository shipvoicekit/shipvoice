"""Agent tools for a workspace of pages: read a listed page, find rows in a
listed database, add a row to the one chosen database, and comment on a
listed page. Nothing else in the workspace is reachable. A fake stands in
for the service."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import httpx
import pytest

from shipvoice.sdk.plugins import (
    DocFound,
    DocPage,
    DocsNoAccess,
    Integration,
    Outcome,
    Session,
)
from shipvoice.sdk.tools import AgentTool, Call, agent_tools

PRICES = "11111111-1111-4111-8111-111111111111"
HOURS = "22222222-2222-4222-8222-222222222222"
SECRET = "33333333-3333-4333-8333-333333333333"
SLOTS = "44444444-4444-4444-8444-444444444444"
LEADS = "55555555-5555-4555-8555-555555555555"


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


class FakeDocs:
    def __init__(self) -> None:
        self.fetched: list[str] = []
        self.rows_added: list[tuple[str, dict[str, Any]]] = []
        self.comments: list[tuple[str, str]] = []
        self.token = ""
        self.pages = {
            PRICES: DocPage(
                PRICES, "page", "Price list", "", None, "A checkup is $80."
            ),
            HOURS: DocPage(
                HOURS, "page", "Opening hours", "", None, "Saturday 9 to 1."
            ),
            SECRET: DocPage(SECRET, "page", "Payroll", "", None, "Salaries."),
            SLOTS: DocPage(
                SLOTS,
                "database",
                "Free slots",
                "",
                None,
                "",
                views=[("view://slots", "All")],
            ),
            LEADS: DocPage(
                LEADS,
                "database",
                "Leads",
                "",
                None,
                "",
                data_source="ds-leads",
                columns=[
                    ("Name", "title", []),
                    ("Email", "email", []),
                    ("Visits", "number", []),
                    ("Kind", "select", ["New", "Returning"]),
                    ("Call on", "date", []),
                ],
            ),
        }

    def id_of(self, url_or_id: str) -> str | None:
        tail = url_or_id.rstrip("/").rsplit("/", 1)[-1]
        return tail if tail in self.pages else None

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        self.token = values.get("access_token", "")
        return Session(token=self.token)

    async def search(
        self, client: httpx.AsyncClient, s: Session, query: str, limit: int = 20
    ) -> list[DocFound]:
        raise AssertionError("the tools never search the whole workspace")

    async def fetch(
        self, client: httpx.AsyncClient, s: Session, url_or_id: str
    ) -> DocPage:
        self.fetched.append(url_or_id)
        if url_or_id not in self.pages:
            raise DocsNoAccess("no access")
        return self.pages[url_or_id]

    async def view_rows(
        self, client: httpx.AsyncClient, s: Session, view: str
    ) -> tuple[list[dict[str, Any]], bool]:
        assert view == "view://slots"
        return (
            [
                {"Day": "Tuesday", "Time": "9:30", "url": "x"},
                {"Day": "Tuesday", "Time": "11:00", "url": "y"},
                {"Day": "Friday", "Time": "14:00", "url": "z"},
            ],
            False,
        )

    async def add_row(
        self,
        client: httpx.AsyncClient,
        s: Session,
        data_source: str,
        properties: Mapping[str, Any],
    ) -> str:
        self.rows_added.append((data_source, dict(properties)))
        return "https://example.test/row"

    async def comment(
        self, client: httpx.AsyncClient, s: Session, page: str, text: str
    ) -> None:
        self.comments.append((page, text))


SET = {
    "access_token": "test-token",
    "pages": f"{PRICES}, https://example.test/Opening-hours/{HOURS}",
    "databases": SLOTS,
    "rows_to": LEADS,
}


def _tools(
    fake: FakeDocs, values: Mapping[str, str], plugin_id: str = "wiki"
) -> dict[str, AgentTool]:
    plugin = Integration(id=plugin_id, name="Wiki", test=_ok, docs=fake)
    return {t.name: t for t in agent_tools(plugin, values)}


def _run(tool: AgentTool, args: Mapping[str, Any]) -> str:
    return asyncio.run(tool.run(args, Call()))


def test_without_a_sign_in_or_anything_listed_there_are_no_tools(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        assert _tools(FakeDocs(), {"pages": PRICES}) == {}
        assert _tools(FakeDocs(), {"access_token": "t"}) == {}
    assert "SHIPVOICE_WIKI_ACCESS_TOKEN" in caplog.text
    assert "SHIPVOICE_WIKI_PAGES" in caplog.text


def test_each_tool_comes_with_what_it_reaches_and_is_named_after_the_plugin() -> None:
    assert set(_tools(FakeDocs(), SET, "acme")) == {
        "acme_read_page",
        "acme_find_rows",
        "acme_add_row",
        "acme_add_comment",
    }
    only_pages = {"access_token": "t", "pages": PRICES}
    assert set(_tools(FakeDocs(), only_pages)) == {"wiki_read_page", "wiki_add_comment"}
    only_rows = {"access_token": "t", "rows_to": LEADS}
    assert set(_tools(FakeDocs(), only_rows)) == {"wiki_add_row"}


def test_a_listed_page_is_read_by_its_title_with_the_sign_in() -> None:
    fake = FakeDocs()
    said = _run(_tools(fake, SET)["wiki_read_page"], {"page": "price list"})
    assert "Price list" in said and "$80" in said
    assert fake.token == "test-token"


def test_a_page_that_is_not_listed_cannot_be_read_by_title_or_by_link() -> None:
    fake = FakeDocs()
    read = _tools(fake, SET)["wiki_read_page"]
    said = _run(read, {"page": "Payroll"})
    assert "Salaries" not in said
    assert "Price list" in said and "Opening hours" in said
    said = _run(read, {"page": f"https://example.test/Payroll/{SECRET}"})
    assert "Salaries" not in said
    assert SECRET not in fake.fetched


def test_rows_of_a_listed_database_are_found_by_their_words() -> None:
    find = _tools(FakeDocs(), SET)["wiki_find_rows"]
    said = _run(find, {"database": "Free slots", "query": "tuesday"})
    assert "9:30" in said and "11:00" in said and "Friday" not in said
    assert "url" not in said
    said = _run(find, {"database": "Leads", "query": ""})
    assert "Free slots" in said and "Tuesday" not in said


def test_a_row_goes_to_the_chosen_database_with_each_value_checked() -> None:
    fake = FakeDocs()
    add = _tools(fake, SET)["wiki_add_row"]
    said = _run(
        add,
        {"values": "Name: John Doe\nEmail: john.doe@example.com\nVisits: 2\nKind: new"},
    )
    assert fake.rows_added == [
        (
            "ds-leads",
            {
                "Name": "John Doe",
                "Email": "john.doe@example.com",
                "Visits": 2.0,
                "Kind": "New",
            },
        )
    ]
    assert "Leads" in said


def test_a_row_value_that_cannot_go_in_is_said_and_nothing_is_written() -> None:
    fake = FakeDocs()
    add = _tools(fake, SET)["wiki_add_row"]
    assert "one of" in _run(add, {"values": "Name: Kai\nKind: Maybe"})
    assert "number" in _run(add, {"values": "Name: Kai\nVisits: lots"})
    said = _run(add, {"values": "Name: Kai\nFavourite colour: blue"})
    assert "Name" in said and "Email" in said
    assert "team" in _run(add, {"values": "Name: Kai\nCall on: 2027-01-05"})
    assert "Property: value" in _run(add, {"values": "just Kai"})
    assert fake.rows_added == []


def test_comments_go_only_on_listed_pages() -> None:
    fake = FakeDocs()
    comment = _tools(fake, SET)["wiki_add_comment"]
    said = _run(comment, {"page": "Opening hours", "text": "Closed on the 26th."})
    assert fake.comments == [(HOURS, "Closed on the 26th.")]
    assert "Opening hours" in said
    _run(comment, {"page": "Payroll", "text": "x"})
    assert len(fake.comments) == 1


def test_one_call_adds_at_most_two_rows_and_two_comments() -> None:
    fake = FakeDocs()
    found = _tools(fake, SET)
    for _ in range(3):
        _run(found["wiki_add_row"], {"values": "Name: Kai"})
        _run(found["wiki_add_comment"], {"page": "Price list", "text": "Note."})
    assert len(fake.rows_added) == 2 and len(fake.comments) == 2


class SlowDocs(FakeDocs):
    async def add_row(self, *a: Any, **k: Any) -> str:
        await asyncio.sleep(0.01)
        return await super().add_row(*a, **k)

    async def comment(self, *a: Any, **k: Any) -> None:
        await asyncio.sleep(0.01)
        await super().comment(*a, **k)


def test_rows_and_comments_at_the_same_time_keep_to_the_limit() -> None:
    fake = SlowDocs()
    found = _tools(fake, SET)

    async def many() -> None:
        await asyncio.gather(
            *(
                found["wiki_add_row"].run({"values": "Name: Kai"}, Call())
                for _ in range(3)
            ),
            *(
                found["wiki_add_comment"].run(
                    {"page": "Price list", "text": "x"}, Call()
                )
                for _ in range(3)
            ),
        )

    asyncio.run(many())
    assert len(fake.rows_added) == 2 and len(fake.comments) == 2


class MoreRowsDocs(FakeDocs):
    async def view_rows(
        self, client: httpx.AsyncClient, s: Session, view: str
    ) -> tuple[list[dict[str, Any]], bool]:
        rows, _ = await super().view_rows(client, s, view)
        return rows, True


def test_no_match_on_a_first_page_with_more_says_there_may_be_more() -> None:
    find = _tools(MoreRowsDocs(), SET)["wiki_find_rows"]
    said = _run(find, {"database": "Free slots", "query": "sunday"})
    assert "no row that matches" not in said
    assert "may be" in said.lower()


def test_a_value_with_a_semicolon_keeps_all_of_its_text() -> None:
    fake = FakeDocs()
    add = _tools(fake, SET)["wiki_add_row"]
    _run(add, {"values": "Name: Kai; prefers mornings; Email: kai@example.com"})
    assert fake.rows_added[0][1] == {
        "Name": "Kai; prefers mornings",
        "Email": "kai@example.com",
    }


class NotionLikeDocs(FakeDocs):
    """Ids the way Notion gives them: dashed, from a link with or without."""

    def __init__(self) -> None:
        super().__init__()
        self.pages = {k: v for k, v in self.pages.items()}

    def id_of(self, url_or_id: str) -> str | None:
        from shipvoice.knowledge.notion.workspace import page_id

        return page_id(url_or_id)


def test_a_dashed_and_an_undashed_link_name_the_same_listed_page() -> None:
    undashed = PRICES.replace("-", "")
    fake = NotionLikeDocs()
    read = _tools(fake, {"access_token": "t", "pages": undashed})["wiki_read_page"]
    assert "$80" in _run(read, {"page": f"https://example.test/Price-list-{undashed}"})
    assert "$80" in _run(read, {"page": PRICES})
    assert "Salaries" not in _run(read, {"page": SECRET.replace("-", "")})
