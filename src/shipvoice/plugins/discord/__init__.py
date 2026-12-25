"""Discord for ShipVoice: where a team hears its alerts ('alerts').

The host keeps the webhook sealed and decides what is posted and when. This
package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from shipvoice.plugins.discord.alerts import (
    WEBHOOK,
    WEBHOOK_PREFIXES,
    DiscordAlerts,
)
from shipvoice.sdk.plugins import AlertsRefused, Integration, Outcome
from shipvoice.sdk.plugins.alerts import webhook_of
from shipvoice.sdk.version import __version__

ALERTS = DiscordAlerts()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The webhook, asked without posting."""
    try:
        reached = await ALERTS.check(client, WEBHOOK, webhook_of(values))
    except AlertsRefused as refused:
        return Outcome(False, refused.reason)
    return Outcome(True, f"Discord knows this webhook, {reached.name}.", reached.name)


plugin = Integration(
    id="discord",
    name="Discord",
    category="Alerts",
    source="Discord: the channel's Integrations, Webhooks",
    sign_in="Webhook",
    does="Alerts reach the team in a Discord channel.",
    test=test,
    alerts=ALERTS,
)

__all__ = ["ALERTS", "WEBHOOK_PREFIXES", "DiscordAlerts", "__version__", "plugin"]
