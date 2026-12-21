"""Microsoft Teams as a place alerts are posted (Alerts), through one
workflow webhook.

The agency adds Teams' own "Post to a channel when a webhook request is
received" workflow to a channel and pastes the URL it gives. It is one HTTP
endpoint with no SDK to call it, so it is reached with the lent httpx client.
A Teams workflow cannot be asked about without posting, so check reads only
the address; a test posts one message, an Adaptive Card with the words.
"""

from __future__ import annotations

from typing import Any

import httpx
from shipvoice_sdk.integrations import AlertsRefused, Destination, Reached

WEBHOOK = "webhook"
# Where Teams' workflows and its older connectors answer.
WEBHOOK_HOSTS = (".logic.azure.com", ".webhook.office.com", ".api.powerplatform.com")
# Kept well inside what a card holds.
MOST_CHARACTERS = 4000
NOT_TEAMS = (
    "That is not a Teams workflow webhook. In the channel, add the workflow "
    "Post to a channel when a webhook request is received, and paste its URL."
)


def is_teams_webhook(url: str) -> bool:
    """An https address on one of Teams' own webhook hosts."""
    try:
        parsed = httpx.URL(url.strip())
    except httpx.InvalidURL:
        return False
    host = parsed.host or ""
    return parsed.scheme == "https" and any(host.endswith(h) for h in WEBHOOK_HOSTS)


def card(text: str) -> dict[str, Any]:
    """One message as Teams' workflow takes it: an Adaptive Card."""
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "type": "AdaptiveCard",
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "version": "1.4",
                    "body": [{"type": "TextBlock", "text": text, "wrap": True}],
                },
            }
        ],
    }


class TeamsAlerts:
    ways = (WEBHOOK,)

    def refuses(self, way: str, secret: str) -> str | None:
        if way != WEBHOOK or not is_teams_webhook(secret):
            return NOT_TEAMS
        return None

    async def check(self, client: httpx.AsyncClient, way: str, secret: str) -> Reached:
        wrong = self.refuses(way, secret)
        if wrong:
            raise AlertsRefused(wrong)
        return Reached("Teams channel")

    async def destinations(
        self, client: httpx.AsyncClient, way: str, secret: str
    ) -> list[Destination]:
        return []

    async def post(
        self,
        client: httpx.AsyncClient,
        way: str,
        secret: str,
        destination: str | None,
        text: str,
    ) -> str | None:
        try:
            answer = await client.post(
                secret.strip(), json=card(text[:MOST_CHARACTERS]), timeout=10
            )
        except Exception as error:
            return f"Could not reach Teams ({type(error).__name__})"
        if answer.status_code in (200, 202, 204):
            return None
        return f"Teams answered {answer.status_code}"
