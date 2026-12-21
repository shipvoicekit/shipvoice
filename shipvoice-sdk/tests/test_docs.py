"""An integration offers a workspace of pages: an object with the Docs
methods, on Integration.docs, and the MCP server its sign-in is for."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from shipvoice_sdk.integrations import (
    DocFound,
    DocPage,
    Docs,
    Integration,
    Outcome,
    Session,
)


class Fake:
    def id_of(self, url_or_id: str) -> str | None:
        return url_or_id or None

    async def open(self, client: Any, values: Mapping[str, str]) -> Session:
        return Session(token=values["access_token"])

    async def search(
        self, client: Any, s: Session, query: str, limit: int = 20
    ) -> list[DocFound]:
        return [DocFound("p1", "page", "Prices", "", None, "")]

    async def fetch(self, client: Any, s: Session, url_or_id: str) -> DocPage:
        return DocPage("p1", "page", "Prices", "", None, "Ten dollars.")

    async def view_rows(
        self, client: Any, s: Session, view: str
    ) -> tuple[list[dict[str, Any]], bool]:
        return [], False

    async def add_row(
        self, client: Any, s: Session, data_source: str, properties: Mapping[str, Any]
    ) -> str:
        return "https://example.test/row"

    async def comment(self, client: Any, s: Session, page: str, text: str) -> None:
        return None


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_an_object_with_the_docs_methods_is_docs_on_its_integration():
    fake = Fake()
    assert isinstance(fake, Docs)
    made = Integration(
        id="pages", name="Pages", test=_ok, docs=fake, mcp_server="https://mcp.test/"
    )
    assert made.docs is fake and made.mcp_server == "https://mcp.test/"
    plain = Integration(id="pages", name="Pages", test=_ok)
    assert plain.docs is None and plain.mcp_server == ""
