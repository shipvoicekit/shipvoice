"""Slack for ShipVoice: where a team hears its alerts ('alerts').

The host keeps the connection sealed and decides what is posted and when;
this package checks the token or webhook with Slack, lists channels and
posts. It names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx
from shipvoice.integrations.slack.alerts import (
    BOT_TOKEN,
    WEBHOOK,
    WEBHOOK_PREFIX,
    SlackAlerts,
)
from shipvoice.integrations.slack.version import __version__
from shipvoice.sdk.integrations import AlertsRefused, Integration, Outcome

ALERTS = SlackAlerts()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The bot token or the webhook, asked without posting."""
    way = BOT_TOKEN if values.get("bot_token") else WEBHOOK
    secret = values.get(way if way == BOT_TOKEN else "webhook_url") or ""
    wrong = ALERTS.refuses(way, secret)
    if wrong:
        return Outcome(False, wrong)
    try:
        reached = await ALERTS.check(client, way, secret)
    except AlertsRefused as refused:
        return Outcome(False, refused.reason)
    return Outcome(
        True,
        f"Slack knows this {way.replace('_', ' ')} for {reached.name}.",
        reached.name,
    )


plugin = Integration(
    id="slack",
    name="Slack",
    category="Alerts",
    source="Your own Slack app: OAuth & Permissions, or Incoming Webhooks",
    sign_in="Bot token or webhook",
    does="Alerts reach the team in a Slack channel.",
    test=test,
    alerts=ALERTS,
)

__all__ = ["ALERTS", "WEBHOOK_PREFIX", "SlackAlerts", "__version__", "plugin"]
