"""Microsoft Teams for ShipVoice: where a team hears its alerts ('alerts').

The host keeps the webhook sealed and decides what is posted and when. This
package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from shipvoice.plugins.teams.alerts import (
    WEBHOOK,
    TeamsAlerts,
    card,
    is_teams_webhook,
)
from shipvoice.sdk.plugins import Integration, Outcome
from shipvoice.sdk.plugins.alerts import webhook_of
from shipvoice.sdk.version import __version__

ALERTS = TeamsAlerts()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The webhook's address. Teams cannot be asked without posting."""
    wrong = ALERTS.refuses(WEBHOOK, webhook_of(values))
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
