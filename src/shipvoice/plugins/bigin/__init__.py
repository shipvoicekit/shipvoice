"""Bigin by Zoho for ShipVoice: log every call on the caller's contact, keep
team pipelines and deals in step both ways, and call each new lead.

ShipVoice reaches Bigin through the capabilities on 'crm' (Crm,
CrmPipelines, ContactSync, Watch); this package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from shipvoice.plugins.bigin import alerts, pages
from shipvoice.plugins.bigin.crm import TIMEOUT_S, BiginCrm, zoho_swap_code
from shipvoice.sdk.plugins import (
    CALL_NOTES,
    NEW_DEAL,
    CrmRefused,
    Every,
    Field,
    Hook,
    Integration,
    Outcome,
    Route,
    Way,
)
from shipvoice.sdk.version import __version__

# Where a Zoho account lives: the end of the address it signs in at.
ZOHO_DATA_CENTERS = ("com", "eu", "in", "com.au", "jp", "ca")
SCOPES = (
    "ZohoBigin.modules.ALL, ZohoBigin.settings.ALL,"
    " ZohoBigin.notifications.ALL and ZohoSearch.securesearch.READ"
)

CRM = alerts.CRM


def _unreachable(error: Exception) -> Outcome:
    return Outcome(
        False,
        f"Could not reach {CRM.name} ({type(error).__name__}). Check the address "
        "and that this server can reach the internet, then test again.",
    )


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """Sign in with the values, then one read: a lookup of a number no contact has."""
    try:
        opened = await CRM.open(client, values)
        await CRM.caller(client, opened, "+15550000000", TIMEOUT_S)
    except CrmRefused as refused:
        return Outcome(False, str(refused))
    except httpx.HTTPError as error:
        return _unreachable(error)
    except (KeyError, ValueError):
        return Outcome(False, f"{CRM.name} answered in a way ShipVoice does not read.")
    return Outcome(True, f"{CRM.name} knows these details.")


async def prepare(
    client: httpx.AsyncClient, values: Mapping[str, str]
) -> dict[str, str] | Outcome:
    """Connect's step for a Zoho Self Client: the code becomes a refresh token."""
    try:
        return await zoho_swap_code(client, values, CRM.name)
    except CrmRefused as refused:
        return Outcome(False, str(refused))
    except httpx.HTTPError as error:
        return _unreachable(error)


plugin = Integration(
    id="bigin",
    name="Bigin",
    category="CRM",
    source="the Zoho API Console",
    sign_in="Zoho Self Client",
    does="Log every call on the caller's contact, keep team pipelines and deals in step"
    " both ways, and call each new lead.",
    fields=(
        Field(
            "data_center",
            "Data center",
            placeholder="com",
            hint="Where the account lives, as in the address you sign in at.",
            choices=ZOHO_DATA_CENTERS,
        ),
        Field("client_id", "Client ID", hint="A Self Client in the Zoho API Console."),
        Field("client_secret", "Client secret", secret=True),
        Field("code", "Code", secret=True, required=False),
        Field("refresh_token", "Refresh token", secret=True, required=False),
        # The page's settings (pages.py), off the connect form.
        Field(
            "lead_campaign",
            "Campaign for new leads",
            required=False,
            pick="campaign",
            shown=False,
        ),
        Field("pipeline", "Pipeline", required=False, shown=False),
        Field(NEW_DEAL, "New deals", required=False, shown=False),
        Field(CALL_NOTES, "Call notes", required=False, shown=False),
    ),
    ways=(
        Way(
            "code",
            "Code",
            ("code",),
            hint=(
                "In the Zoho API Console, open the Self Client, choose Generate Code"
                f" with the scopes {SCOPES}, and paste it here. It lives 10 minutes"
                " and works once: Connect swaps it for a lasting token."
            ),
            once=True,
        ),
        Way(
            "refresh_token",
            "Refresh token",
            ("refresh_token",),
            hint="A refresh token already made for this Self Client.",
        ),
    ),
    test=test,
    prepare=prepare,
    on_connect=alerts.subscribe,
    on_disconnect=alerts.unsubscribe,
    hooks=(Hook("alert", alerts.placed, alerts.receive),),
    every=(Every("renew_alerts", 300, alerts.renew),),
    routes=(
        Route("GET", "/overview", pages.overview),
        Route("GET", "/settings", pages.settings),
        Route("POST", "/settings", pages.save, access="write"),
    ),
    crm=CRM,
)

__all__ = ["CRM", "BiginCrm", "__version__", "plugin"]
