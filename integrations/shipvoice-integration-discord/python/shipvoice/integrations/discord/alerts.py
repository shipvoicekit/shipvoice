"""Discord as a place alerts are posted (Alerts), through one channel
webhook.

The agency makes a webhook on one of its channels (Server Settings,
Integrations, Webhooks) and pastes its URL. A Discord webhook is one HTTP
endpoint with no SDK of Discord's own for Python, so it is reached with the
lent httpx client: a GET asks for the webhook without posting, a POST of
'content' posts one message.
"""

from __future__ import annotations

import httpx
from shipvoice.sdk.integrations import AlertsRefused, Destination, Reached

WEBHOOK = "webhook"
WEBHOOK_PREFIXES = (
    "https://discord.com/api/webhooks/",
    "https://discordapp.com/api/webhooks/",
)
# Discord's limit for one message's content.
MOST_CHARACTERS = 2000


class DiscordAlerts:
    ways = (WEBHOOK,)

    def refuses(self, way: str, secret: str) -> str | None:
        if way != WEBHOOK or not secret.strip().startswith(WEBHOOK_PREFIXES):
            return f"A Discord webhook URL starts with {WEBHOOK_PREFIXES[0]}."
        return None

    async def check(self, client: httpx.AsyncClient, way: str, secret: str) -> Reached:
        """The webhook's name and channel, asked without posting."""
        wrong = self.refuses(way, secret)
        if wrong:
            raise AlertsRefused(wrong)
        try:
            answer = await client.get(secret.strip(), timeout=10)
        except Exception as error:
            raise AlertsRefused(
                f"Could not reach Discord ({type(error).__name__}). Try again."
            ) from error
        if answer.status_code != 200:
            raise AlertsRefused(
                f"Discord does not know this webhook ({answer.status_code}). Copy "
                "the URL again from the channel's Integrations, Webhooks."
            )
        body = answer.json()
        channel = body.get("channel_id")
        return Reached(
            str(body.get("name") or "Discord"), str(channel) if channel else None
        )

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
                secret.strip(),
                json={
                    "content": text[:MOST_CHARACTERS],
                    "allowed_mentions": {"parse": []},
                },
                timeout=10,
            )
        except Exception as error:
            return f"Could not reach Discord ({type(error).__name__})"
        if answer.status_code in (200, 204):
            return None
        return f"Discord answered {answer.status_code}"
