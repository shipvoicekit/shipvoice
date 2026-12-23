"""A workspace of pages during a call, for every docs service (Notion first):
<id>_read_page, <id>_find_rows, <id>_add_row and <id>_add_comment.

The tools reach only what the builder lists, never the rest of the
workspace; there is no search, since a workspace search cannot be held to a
list. Each list is a value, or SHIPVOICE_<ID>_<NAME>, comma separated, of
links or ids:

- 'pages': the pages the agent may read and comment on.
- 'databases': the databases whose rows it may look up.
- 'rows_to': the one database new rows go to.

Each tool comes only with what it reaches. The sign-in is the
'access_token' value or SHIPVOICE_<ID>_ACCESS_TOKEN. A new row fills only
plain columns (text, a number, an email, a phone number, a link and a choice);
the rest are left for the team. One set of tools adds at most two rows and
two comments: build the tools once per call.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.plugins.crm import Session
from shipvoice.sdk.plugins.docs import DocPage, Docs, DocsUnreachable
from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.booking import _schema, _string, _text

logger = logging.getLogger("shipvoice.tools.docs")

WRITES_PER_CALL = 2
ROWS_SAID = 5
PAGE_SAID = 4000
COULD_NOT = (
    "The pages could not be reached right now. Offer to have the team follow up."
)
# The kinds of column a row's value goes into as it was said.
PLAIN = ("title", "text", "email", "phone_number", "url")
CHOICE = ("select", "status")


def _given(values: str) -> list[tuple[str, str]]:
    """'Property: value' pairs, one a line or separated by semicolons. A part
    with no 'Property:' of its own belongs to the value before it."""
    pairs: list[tuple[str, str]] = []
    for line in values.splitlines():
        for part in line.split(";"):
            name, sep, value = part.partition(":")
            if sep and name.strip() and value.strip():
                pairs.append((name.strip(), value.strip()))
            elif part.strip() and pairs:
                last, held = pairs[-1]
                pairs[-1] = (last, f"{held}; {part.strip()}")
    return pairs


def _cell(name: str, kind: str, options: list[str], value: str) -> Any:
    """One value as the column takes it. Raises LookupError, in words the
    agent can say, for one that cannot go in."""
    if kind in CHOICE:
        match = next((o for o in options if o.lower() == value.lower()), None)
        if match is None:
            raise LookupError(f"{name} must be one of: {', '.join(options)}.")
        return match
    if kind == "number":
        try:
            return float(value.replace(",", ""))
        except ValueError:
            raise LookupError(f"{name} takes a number.") from None
    if kind in PLAIN:
        return value
    raise LookupError(f"{name} is for the team to fill in. Leave it out.")


class _Listed:
    """The pages or databases one list names, read once for their titles."""

    def __init__(self, docs: Docs, connection: Connection, refs: list[str]) -> None:
        self.docs = docs
        self.connection = connection
        self.ids = [docs.id_of(r) or r for r in refs]
        self._read: list[DocPage] | None = None

    async def all(self) -> list[DocPage]:
        if self._read is None:
            client = self.connection.http()
            session = await self.docs.open(client, self.connection.values)
            read: list[DocPage] = []
            for pid in self.ids:
                try:
                    read.append(await self.docs.fetch(client, session, pid))
                except DocsUnreachable as error:
                    logger.warning("listed page %s cannot be read: %s", pid, error)
            self._read = read
        return self._read

    async def named(self, asked: str) -> DocPage | None:
        """The listed page this title or link names, or None. A link names
        only itself: it never reaches a page that is not listed."""
        by_id = self.docs.id_of(asked)
        if by_id is not None and by_id not in self.ids:
            return None
        pages = await self.all()
        if by_id is not None:
            return next((p for p in pages if p.id == by_id), None)
        low = asked.lower()
        return next((p for p in pages if p.title.lower() == low), None) or next(
            (p for p in pages if low and low in p.title.lower()), None
        )

    async def titles(self) -> str:
        return ", ".join(p.title for p in await self.all()) or "none"


def docs_tools(docs: Docs, connection: Connection) -> list[AgentTool]:
    """The tools for what the builder lists, and only that."""
    plugin_id = connection.plugin.id
    prefix = f"SHIPVOICE_{plugin_id}_".upper()
    pages, databases = connection.settings("pages"), connection.settings("databases")
    rows_to = connection.setting("rows_to")
    token = connection.setting("access_token")
    if not token:
        logger.warning(
            "%s gives no tools: set %sACCESS_TOKEN to the workspace's sign-in.",
            plugin_id,
            prefix,
        )
        return []
    if not (pages or databases or rows_to):
        logger.warning(
            "%s gives no tools: list what the agent may reach in %sPAGES,"
            " %sDATABASES or %sROWS_TO.",
            plugin_id,
            prefix,
            prefix,
            prefix,
        )
        return []
    connection.values = {**connection.values, "access_token": token}
    found: list[AgentTool] = []
    written = {"rows": 0, "comments": 0}
    # Tools can run side by side: one write at a time keeps the call's limits.
    writing = asyncio.Lock()

    async def session() -> Session:
        return await docs.open(connection.http(), connection.values)

    if pages:
        listed = _Listed(docs, connection, pages)

        async def read_page(args: Mapping[str, Any], call: Call) -> str:
            asked = _text(args, "page")
            if not asked:
                return "Say which page to read."
            try:
                page = await listed.named(asked)
                if page is None:
                    return (
                        "That is not a page this agent may read. It may read:"
                        f" {await listed.titles()}."
                    )
            except Exception:
                logger.exception("[%s_read_page] not read", plugin_id)
                return COULD_NOT
            text = page.body.strip() or "The page is empty."
            more = ""
            if len(text) > PAGE_SAID:
                text = text[:PAGE_SAID]
                more = " The page goes on; this is its first part."
            return f"{page.title}:\n{text}{more}"

        async def add_comment(args: Mapping[str, Any], call: Call) -> str:
            asked, text = _text(args, "page"), _text(args, "text")
            if not asked or not text:
                return "Say which page, and what the comment says."
            async with writing:
                if written["comments"] >= WRITES_PER_CALL:
                    return "This call has left all the comments it may."
                try:
                    page = await listed.named(asked)
                    if page is None:
                        return (
                            "That is not a page this agent may comment on. It may"
                            f" comment on: {await listed.titles()}."
                        )
                    await docs.comment(
                        connection.http(), await session(), page.id, text
                    )
                except Exception:
                    logger.exception("[%s_add_comment] not left", plugin_id)
                    return COULD_NOT
                written["comments"] += 1
            return f"Left a comment on {page.title}."

        found.append(
            AgentTool(
                f"{plugin_id}_read_page",
                "Read one of the business's pages in full, such as a policy or a"
                " price list the caller asks about.",
                _schema({"page": _string("The page's title.")}, ("page",)),
                read_page,
            )
        )
        found.append(
            AgentTool(
                f"{plugin_id}_add_comment",
                "Leave the team a comment on one of the business's pages, such as"
                " a correction a caller gave about it.",
                _schema(
                    {
                        "page": _string("The page's title."),
                        "text": _string("The note, in a sentence or two."),
                    },
                    ("page", "text"),
                ),
                add_comment,
            )
        )

    if databases:
        tables = _Listed(docs, connection, databases)

        async def find_rows(args: Mapping[str, Any], call: Call) -> str:
            asked = _text(args, "database")
            if not asked:
                return "Say which database to look in."
            try:
                db = await tables.named(asked)
                if db is None or db.kind != "database":
                    return (
                        "That is not a database this agent may read. It may read:"
                        f" {await tables.titles()}."
                    )
                if not db.views:
                    return f"{db.title} has no rows to show."
                rows, more = await docs.view_rows(
                    connection.http(), await session(), db.views[0][0]
                )
            except Exception:
                logger.exception("[%s_find_rows] not read", plugin_id)
                return COULD_NOT
            words = [w for w in _text(args, "query").lower().split() if w]
            matching: list[dict[str, str]] = []
            for row in rows:
                shown = {
                    str(k): str(v)
                    for k, v in row.items()
                    if k != "url" and v not in (None, "", "[]")
                }
                said = " ".join(shown.values()).lower()
                if all(w in said for w in words):
                    matching.append(shown)
            if not matching:
                if more:
                    return (
                        f"No row matches among the first rows of {db.title}; there"
                        " may be more. Ask the caller to narrow it, or offer to have"
                        " the team check."
                    )
                return f"{db.title} has no row that matches."
            lines = [
                "; ".join(f"{k}: {v}" for k, v in r.items())
                for r in matching[:ROWS_SAID]
            ]
            tail = (
                " There are more; ask the caller to narrow it."
                if more or len(matching) > ROWS_SAID
                else ""
            )
            return f"{db.title}, {len(lines)} matching:\n" + "\n".join(lines) + tail

        found.append(
            AgentTool(
                f"{plugin_id}_find_rows",
                "Look up rows in one of the business's databases as they are now,"
                " such as a service's price or an open slot.",
                _schema(
                    {
                        "database": _string("The database's title."),
                        "query": _string(
                            "Words a matching row holds; empty for the first rows."
                        ),
                    },
                    ("database",),
                ),
                find_rows,
            )
        )

    if rows_to:
        target = _Listed(docs, connection, [rows_to])

        async def add_row(args: Mapping[str, Any], call: Call) -> str:
            given = _given(_text(args, "values"))
            if not given:
                return "Say each value as 'Property: value', one a line."
            async with writing:
                if written["rows"] >= WRITES_PER_CALL:
                    return "This call has added all the rows it may."
                try:
                    read = await target.all()
                except Exception:
                    logger.exception("[%s_add_row] not added", plugin_id)
                    return COULD_NOT
                db = read[0] if read else None
                if db is None or db.data_source is None:
                    return f"New rows cannot be added. {COULD_NOT}"
                columns = {n.lower(): (n, kind, opts) for n, kind, opts in db.columns}
                row: dict[str, Any] = {}
                for name, value in given:
                    column = columns.get(name.lower())
                    if column is None:
                        names = ", ".join(n for n, _, _ in db.columns)
                        return f"{db.title} has no {name}. Its columns are: {names}."
                    try:
                        row[column[0]] = _cell(*column, value)
                    except LookupError as error:
                        return str(error)
                try:
                    await docs.add_row(
                        connection.http(), await session(), db.data_source, row
                    )
                except Exception:
                    logger.exception("[%s_add_row] not added", plugin_id)
                    return COULD_NOT
                written["rows"] += 1
            return f"Added to {db.title}: {', '.join(row)}."

        found.append(
            AgentTool(
                f"{plugin_id}_add_row",
                "Add a row to the business's database, such as a new lead, once"
                " the caller has agreed to it.",
                _schema(
                    {
                        "values": _string(
                            "Each column and its value as the caller gave them, one"
                            " a line, such as 'Name: John Doe' then 'Email:"
                            " john.doe@example.com'."
                        )
                    },
                    ("values",),
                ),
                add_row,
            )
        )
    return found
