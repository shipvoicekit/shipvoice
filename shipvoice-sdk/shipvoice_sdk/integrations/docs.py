"""A workspace of pages an integration may read and write (clean-Core step
9): search it, fetch a page or a database, read the rows a database's saved
view shows, add a row, and comment on a page.

The host keeps which pages a client picked, the copy kept in Knowledge, and
what an agent may reach on a call. The plugin reaches its vendor and turns
its answers into the plain shapes here.

A workspace signed in to through its vendor's MCP server names that server
on Integration.mcp_server; the host runs the sign-in and passes the access
token in values['access_token'], and may pass another server address in
values['server'].

The HTTP client is the one the host lends ('Context.http', an
httpx.AsyncClient). The SDK names it for type checking only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from shipvoice_sdk.integrations.crm import Session

if TYPE_CHECKING:
    import httpx


class DocsUnreachable(Exception):
    """The service could not be reached or answered with an error. In words."""


class DocsNoAccess(DocsUnreachable):
    """The signed-in account cannot open what was asked for."""


class DocsRefused(DocsUnreachable):
    """The service would not write what was sent, such as an option a select
    lacks."""


@dataclass(frozen=True)
class DocFound:
    """One search result: a page or a database the account can open."""

    id: str
    kind: str
    title: str
    path: str
    edited: str | None
    snippet: str


@dataclass(frozen=True)
class DocPage:
    """One page or database as fetched.

    A page has its body as plain text and its subpages (id, title). A
    database has its saved views (address, name), the properties a row
    filter can use with their values, the data source its rows live in, and
    each column a new row can fill in: name, kind and allowed options.
    """

    id: str
    kind: str
    title: str
    path: str
    edited: str | None
    body: str
    subpages: list[tuple[str, str]] = field(default_factory=list)
    views: list[tuple[str, str]] = field(default_factory=list)
    properties: list[tuple[str, list[str]]] = field(default_factory=list)
    data_source: str | None = None
    columns: list[tuple[str, str, list[str]]] = field(default_factory=list)


@runtime_checkable
class Docs(Protocol):
    """A workspace of pages, as one sign-in sees it."""

    def id_of(self, url_or_id: str) -> str | None:
        """The page id in an address or id the vendor gave, or None."""
        ...

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session: ...

    async def search(
        self, client: httpx.AsyncClient, s: Session, query: str, limit: int = 20
    ) -> list[DocFound]: ...

    async def fetch(
        self, client: httpx.AsyncClient, s: Session, url_or_id: str
    ) -> DocPage: ...

    async def view_rows(
        self, client: httpx.AsyncClient, s: Session, view: str
    ) -> tuple[list[dict[str, Any]], bool]:
        """The rows a saved view shows, and whether there are more."""
        ...

    async def add_row(
        self,
        client: httpx.AsyncClient,
        s: Session,
        data_source: str,
        properties: Mapping[str, Any],
    ) -> str:
        """A new row, its values keyed as the vendor names them. Its address."""
        ...

    async def comment(
        self, client: httpx.AsyncClient, s: Session, page: str, text: str
    ) -> None: ...
