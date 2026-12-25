"""Slack for ShipVoice: where a team hears its alerts ('alerts').

The host keeps the connection sealed and decides what is posted and when;
this package checks the token or webhook with Slack, lists channels and
posts. It names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping

import httpx

import shipvoice.plugins.slack._extra  # noqa: F401  (first: names the extra)
from shipvoice.plugins.slack.alerts import (
    BOT_TOKEN,
    WEBHOOK,
    WEBHOOK_PREFIX,
    SlackAlerts,
)
from shipvoice.sdk.plugins import AlertsRefused, Integration, Outcome
from shipvoice.sdk.plugins.alerts import webhook_of
from shipvoice.sdk.version import __version__

ALERTS = SlackAlerts()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """The bot token or the webhook, asked without posting."""
    token = values.get("bot_token") or ""
    way, secret = (BOT_TOKEN, token) if token else (WEBHOOK, webhook_of(values))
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
