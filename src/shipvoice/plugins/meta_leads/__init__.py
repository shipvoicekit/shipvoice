"""Meta Lead Ads for ShipVoice: each new lead from a client's Facebook and
Instagram lead forms, read about once a minute with one system user token.

ShipVoice reaches Meta through the capability on 'lead_forms' (LeadForms) and
decides where each lead goes; this package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from shipvoice.plugins.meta_leads.forms import MetaLeadForms
from shipvoice.sdk.plugins import Field, FormsRefused, Integration, Outcome
from shipvoice.sdk.version import __version__

LEAD_FORMS = MetaLeadForms()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The Pages the system user token reads leads on. The one field a client
    brings is the token; a Page they named must be among them."""
    s = await LEAD_FORMS.open(client, values)
    try:
        pages = await LEAD_FORMS.pages(client, s)
    except FormsRefused as refused:
        return Outcome(
            False,
            f"Meta refused this token: {str(refused).rstrip('.')}. In Business"
            " settings, System users, generate a new token for the app with"
            " every permission ticked, and paste it whole.",
        )
    if not pages:
        named = s.extra.get("page", "")
        where = f"the Page {named}" if named else "any Page"
        return Outcome(
            False,
            f"The token works but cannot read leads on {where}. In Business"
            " settings, System users, Assign assets, give it the Page with"
            " Partial access (business tools and Facebook), then test again.",
        )
    names = ", ".join(p.name for p in pages)
    count = "1 Page" if len(pages) == 1 else f"{len(pages)} Pages"
    return Outcome(True, f"Reads leads on {names}.", detail=count)


plugin = Integration(
    id="meta_leads",
    name="Meta Lead Ads",
    category="Leads",
    source="business.facebook.com, under Settings, System users",
    sign_in="System user token",
    does="Bring in each new lead from the client's Facebook and Instagram lead"
    " ads. Each form must ask for a phone number or an email.",
    fields=(
        Field(
            "access_token",
            "System user token",
            secret=True,
            hint="From business.facebook.com: Settings, System users, a user"
            " given the Page (Partial access) and the app, then Generate token"
            " with Never and every permission ticked.",
        ),
        Field(
            "page",
            "Page",
            required=False,
            hint="Only this Page, by name or id. Empty reads every Page the"
            " token reaches.",
        ),
    ),
    test=test,
    lead_forms=LEAD_FORMS,
)

__all__ = ["LEAD_FORMS", "MetaLeadForms", "__version__", "plugin"]
