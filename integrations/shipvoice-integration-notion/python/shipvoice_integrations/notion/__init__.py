"""Notion for ShipVoice: the pages and databases a client picks, read and
written through Notion's own MCP server on the client's own sign-in.

ShipVoice runs the sign-in at the server on 'mcp_server' and reaches Notion
through the capability on 'docs' (Docs); this package names no part of
ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice_integrations.notion.docs import NotionDocs
from shipvoice_integrations.notion.version import __version__
from shipvoice_integrations.notion.workspace import MCP
from shipvoice_sdk.integrations import DocsUnreachable, Integration, Outcome

DOCS = NotionDocs()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """One search on the signed-in account: that it answers is the proof."""
    s = await DOCS.open(client, values)
    try:
        await DOCS.search(client, s, "", limit=1)
    except DocsUnreachable as failed:
        return Outcome(False, f"Notion did not answer this sign-in: {failed}")
    return Outcome(True, "Notion answers this sign-in.")


plugin = Integration(
    id="notion",
    name="Notion",
    category="Knowledge",
    sign_in="Sign in with Notion",
    does="Search and read the workspace's pages through Notion's own MCP server.",
    test=test,
    docs=DOCS,
    mcp_server=MCP,
)

__all__ = ["DOCS", "NotionDocs", "__version__", "plugin"]
