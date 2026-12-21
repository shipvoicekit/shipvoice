"""Microsoft Teams for ShipVoice: where a team hears its alerts ('alerts').

The host keeps the webhook sealed and decides what is posted and when. This
package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice_integrations.teams.alerts import (
    WEBHOOK,
    TeamsAlerts,
    card,
    is_teams_webhook,
)
from shipvoice_integrations.teams.version import __version__
from shipvoice_sdk.integrations import Integration, Outcome

ALERTS = TeamsAlerts()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The webhook's address. Teams cannot be asked without posting."""
    wrong = ALERTS.refuses(WEBHOOK, values.get("webhook_url") or "")
    if wrong:
        return Outcome(False, wrong)
    return Outcome(
        True, "This is a Teams workflow webhook. Send a test to see it arrive."
    )


plugin = Integration(
    id="teams",
    name="Microsoft Teams",
    category="Alerts",
    source="Teams: the channel's workflow Post to a channel when a webhook request is received",
    sign_in="Workflow webhook",
    does="Alerts reach the team in a Teams channel.",
    test=test,
    alerts=ALERTS,
)

__all__ = ["ALERTS", "TeamsAlerts", "__version__", "card", "is_teams_webhook", "plugin"]
