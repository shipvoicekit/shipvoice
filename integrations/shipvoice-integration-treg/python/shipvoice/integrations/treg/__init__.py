"""Treg for ShipVoice: a marketplace of paid data and tool APIs behind one
team token, called one tool at a time under a price cap.

ShipVoice reaches Treg through the capability on 'market' (Market); this
package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice.integrations.treg import relay
from shipvoice.integrations.treg.market import TregMarket
from shipvoice.integrations.treg.version import __version__
from shipvoice.sdk.integrations import Field, Integration, Outcome

MARKET = TregMarket()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The tools Treg's MCP server lists for the token: that it lists any is
    the proof."""
    try:
        names = await relay.tools(client, values.get("token") or "")
    except relay.McpRefused as refused:
        return Outcome(
            False,
            f"Treg did not list its tools: {refused} Make a team token in Treg's"
            " dashboard and paste it whole.",
        )
    if not names:
        return Outcome(False, "Treg answered but listed no tools for this token.")
    return Outcome(
        True,
        f"Treg lists {len(names)} tools for this token. Every call is capped and"
        " billed to this team's balance.",
        detail=f"{len(names)} tools",
    )


plugin = Integration(
    id="treg",
    name="Treg",
    category="Enrichment",
    source="Treg's dashboard, under API keys",
    sign_in="Team token",
    does="Thousands of paid data and tool APIs on the client's own Treg: people"
    " and companies, social, search and more, each call capped.",
    fields=(
        Field(
            "token",
            "Team token",
            secret=True,
            hint="In Treg's dashboard, under API keys. Calls bill this team.",
        ),
    ),
    test=test,
    market=MARKET,
)

__all__ = ["MARKET", "TregMarket", "__version__", "plugin"]
