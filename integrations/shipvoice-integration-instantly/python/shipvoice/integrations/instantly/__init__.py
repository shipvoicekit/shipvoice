"""Instantly for ShipVoice: a client's sending mailboxes, its campaigns and
their steps, and contacts added to a campaign as leads. Instantly sends every
email; ShipVoice never sends a cold email itself.

ShipVoice reaches Instantly through the capability on 'outreach' (Outreach);
this package names no part of ShipVoice. Its console page calls the routes in
'routes', which need only the API key, so the page also runs without
ShipVoice (shipvoice.sdk.integrations.serve).
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice.integrations.instantly.api import InstantlyApi
from shipvoice.integrations.instantly.outreach import InstantlyOutreach
from shipvoice.integrations.instantly.routes import ROUTES
from shipvoice.integrations.instantly.version import __version__
from shipvoice.sdk.integrations import (
    Field,
    Integration,
    Outcome,
    OutreachRefused,
    OutreachUnreachable,
)

OUTREACH = InstantlyOutreach()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """One read: the workspace's sending mailboxes."""
    try:
        accounts = await InstantlyApi(client, values.get("api_key") or "").accounts()
    except OutreachUnreachable as error:
        return Outcome(
            False,
            f"Could not reach Instantly ({error}). Check that this server can"
            " reach the internet, then test again.",
        )
    except OutreachRefused as error:
        said = f": {error.message.rstrip('.')}" if error.message else ""
        return Outcome(
            False,
            f"Instantly did not take that key ({error.status}){said}. Make an API"
            " key in Instantly under Settings, Integrations, API keys, with every"
            " scope, and paste it whole.",
        )
    return Outcome(
        True,
        f"Instantly took the key. It has {len(accounts)} sending mailboxes.",
        detail=f"{len(accounts)} mailboxes",
    )


plugin = Integration(
    id="instantly",
    name="Instantly",
    category="Messaging",
    source="Instantly, under Settings, Integrations, API keys",
    sign_in="API key",
    does="Add contacts to the client's Instantly campaigns, see its sending"
    " mailboxes and campaigns, and file the replies on contacts.",
    fields=(
        Field(
            "api_key",
            "API key",
            secret=True,
            hint="In Instantly under Settings, Integrations, API keys.",
        ),
    ),
    test=test,
    outreach=OUTREACH,
    routes=ROUTES,
)

__all__ = ["OUTREACH", "InstantlyOutreach", "__version__", "plugin"]
