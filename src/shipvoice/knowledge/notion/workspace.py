"""Notion's hosted MCP server, as a client's sign-in reaches it (the founder,
2026-12-16).

Every read goes through three of its tools: 'notion-search', 'notion-fetch'
and 'notion-query-data-sources' (view mode, which every plan has without a
quota). The two writes an agent may make go through 'notion-create-pages', a
row in a database's data source, and 'notion-create-comment', a comment on a
page. The MCP SDK's own client opens the session on the httpx client the host
lends, so the host's address guard holds.

The answers are JSON whose 'text' is Notion's own markup. The readers here
take only what is needed out of it: a page's body, its subpages, its last
edit and path; a database's saved views; a view's rows. They were written
against what Notion answered on 2026-12-16 and stay lenient, so a field
Notion adds or drops reads as missing rather than failing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

import httpx

from shipvoice.sdk.extras import require
from shipvoice.sdk.plugins import (
    DocFound,
    DocPage,
    DocsNoAccess,
    DocsRefused,
    DocsUnreachable,
    Session,
)

MCP = "https://mcp.notion.com/mcp"
SEARCH, FETCH, QUERY = "notion-search", "notion-fetch", "notion-query-data-sources"
CREATE, COMMENT = "notion-create-pages", "notion-create-comment"
# How long one tool may take before the read gives up.
TIMEOUT = 30.0

_UUID = re.compile(
    r"([0-9a-f]{8})-?([0-9a-f]{4})-?([0-9a-f]{4})-?([0-9a-f]{4})-?([0-9a-f]{12})",
    re.IGNORECASE,
)
_HEX = re.compile(r"[0-9a-fA-F]+")
_CONTENT = re.compile(r"<content>(.*?)</content>", re.DOTALL)
_SUBPAGE = re.compile(r'<page url="([^"]+)"[^>]*>(.*?)</page>', re.DOTALL)
_VIEW = re.compile(r'<view url="(view://[^"]+)">\s*(\{.*?\})\s*</view>', re.DOTALL)
_STATE = re.compile(
    r"<data-source-state>\s*(\{.*?\})\s*</data-source-state>", re.DOTALL
)
# The kinds of property a row filter can use: each holds one of a few values.
_FILTERABLE = ("select", "multi_select", "status")
# The kinds of property an agent can fill in when it adds a row, each from
# what the caller said. The rest (people, files, relations, formulas and
# Notion's own times) are left for the team.
WRITABLE = (
    "title",
    "text",
    "select",
    "status",
    "number",
    "email",
    "phone_number",
    "url",
    "date",
    "checkbox",
)
_TAG = re.compile(r"<[^>\n]+>")
_BLANKS = re.compile(r"\n{3,}")


def page_id(url_or_id: str) -> str | None:
    """The dashed id in a Notion address or id, or None when there is none.

    A link ends in the page's 32 hex characters, sometimes after its title
    ('Price-list-2357...'), so the last run of hex long enough is the id.
    """
    dashed = _UUID.search(url_or_id)
    if dashed is not None and "-" in dashed.group(0):
        return "-".join(g.lower() for g in dashed.groups())
    path = url_or_id.split("?", 1)[0].split("#", 1)[0]
    runs = [r for r in _HEX.findall(path.replace("-", "")) if len(r) >= 32]
    if not runs:
        return None
    flat = runs[-1][-32:].lower()
    return f"{flat[:8]}-{flat[8:12]}-{flat[12:16]}-{flat[16:20]}-{flat[20:]}"


def _options(prop: Mapping[str, Any]) -> list[str]:
    """A select's options, or a status's, which Notion keeps in groups."""
    found = [
        str(o["name"])
        for o in prop.get("options") or []
        if isinstance(o, Mapping) and o.get("name")
    ]
    groups = prop.get("groups")
    if isinstance(groups, Mapping):
        for group in groups.values():
            found += [
                str(o["name"])
                for o in group or []
                if isinstance(o, Mapping) and o.get("name")
            ]
    return found


def _answer(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise DocsUnreachable(
            "Notion answered in a form that cannot be read."
        ) from error
    if not isinstance(data, dict):
        raise DocsUnreachable("Notion answered in a form that cannot be read.")
    return data


def read_search(raw: str) -> list[DocFound]:
    found: list[DocFound] = []
    for r in _answer(raw).get("results") or []:
        if not isinstance(r, Mapping) or r.get("type") not in ("page", "database"):
            continue
        pid = page_id(str(r.get("id") or r.get("url") or ""))
        if pid is None:
            continue
        found.append(
            DocFound(
                id=pid,
                kind=str(r["type"]),
                title=str(r.get("title") or "Untitled"),
                path=str(r.get("path") or ""),
                edited=r.get("timestamp"),
                snippet=_plain(str(r.get("highlight") or "")).replace("**", ""),
            )
        )
    return found


def _plain(markup: str) -> str:
    """Notion's markup as text an agent reads: tags dropped, blank runs closed."""
    text = _TAG.sub("", markup.replace("<br />", "\n"))
    return _BLANKS.sub("\n\n", text).strip()


def read_fetch(raw: str, asked: str) -> DocPage:
    data = _answer(raw)
    text = str(data.get("text") or "")
    kind = str((data.get("metadata") or {}).get("type") or "page")
    pid = page_id(str(data.get("url") or "")) or page_id(asked) or asked
    title = str(data.get("title") or "Untitled")
    if kind == "database":
        views = []
        for url, state in _VIEW.findall(text):
            try:
                name = str(json.loads(state).get("name") or "Untitled view")
            except ValueError:
                name = "Untitled view"
            views.append((url, name))
        properties: list[tuple[str, list[str]]] = []
        columns: list[tuple[str, str, list[str]]] = []
        source: str | None = None
        for state in _STATE.findall(text):
            try:
                parsed = json.loads(state)
            except ValueError:
                continue
            schema = parsed.get("schema") or {}
            if source is None:
                source = page_id(str(parsed.get("url") or ""))
            for name, prop in schema.items():
                if not isinstance(prop, dict):
                    continue
                kind = str(prop.get("type") or "")
                values = _options(prop)
                if kind in _FILTERABLE and values:
                    properties.append((str(name), values))
                if kind in WRITABLE and not prop.get("readOnly"):
                    columns.append((str(name), kind, values))
        return DocPage(
            id=pid,
            kind="database",
            properties=properties,
            title=title,
            path=str(data.get("path") or ""),
            edited=data.get("page_last_edited_at"),
            body="",
            views=views,
            data_source=source,
            columns=columns,
        )
    found = _CONTENT.search(text)
    content = found.group(1) if found else ""
    subpages = [
        (sid, _plain(name) or "Untitled")
        for url, name in _SUBPAGE.findall(content)
        if (sid := page_id(url)) is not None and sid != pid
    ]
    body = _plain(_SUBPAGE.sub(lambda m: _plain(m.group(2)), content))
    return DocPage(
        id=pid,
        kind="page",
        title=title,
        path=str(data.get("path") or ""),
        edited=data.get("page_last_edited_at"),
        body=body,
        subpages=subpages,
    )


def read_rows(raw: str) -> tuple[list[dict[str, Any]], bool]:
    data = _answer(raw)
    rows = [r for r in data.get("results") or [] if isinstance(r, dict)]
    return rows, bool(data.get("has_more"))


async def call(
    http: httpx.AsyncClient, s: Session, tool: str, arguments: Mapping[str, Any]
) -> str:
    """One tool on the server, its answer's text. The lent client is not closed."""
    import anyio

    require("notion", "Notion", "mcp")
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from shipvoice.sdk.plugins.lent import own_client

    try:
        with anyio.fail_after(TIMEOUT):
            async with (
                own_client(
                    http,
                    headers={"Authorization": f"Bearer {s.token}"},
                    timeout=httpx.Timeout(TIMEOUT),
                ) as own,
                streamable_http_client(s.base or MCP, http_client=own) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                listed = await session.list_tools()
                schema = next(
                    (t.inputSchema for t in listed.tools if t.name == tool), None
                )
                if schema is None:
                    raise DocsUnreachable(
                        f"Notion's server does not offer {tool} to this sign-in."
                    )
                # Some sessions take the arguments inside one 'data' object.
                props = (schema or {}).get("properties") or {}
                sent = (
                    {"data": dict(arguments)}
                    if set(props) == {"data"}
                    else dict(arguments)
                )
                answer = await session.call_tool(tool, sent)
    except DocsUnreachable:
        raise
    except TimeoutError as error:
        raise DocsUnreachable(
            f"Notion did not answer within {TIMEOUT:g} seconds."
        ) from error
    except Exception as error:
        raise DocsUnreachable(
            f"Could not reach Notion ({type(error).__name__}). Try again."
        ) from error
    text = "\n".join(
        getattr(part, "text", "")
        for part in answer.content
        if getattr(part, "text", "")
    )
    if answer.isError:
        lowered = text.lower()
        if any(
            w in lowered
            for w in (
                "not found",
                "not_found",
                "could not find",
                "no access",
                "permission",
                "403",
                "404",
            )
        ):
            raise DocsNoAccess("The signed-in account cannot open it.")
        if "validation" in lowered:
            raise DocsRefused(text[:300])
        raise DocsUnreachable(text[:300] or "Notion said the request failed.")
    return text
