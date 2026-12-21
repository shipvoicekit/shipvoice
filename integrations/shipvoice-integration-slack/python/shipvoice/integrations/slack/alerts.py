"""Slack as a place alerts are posted (Alerts), through Slack's own SDK
(slack_sdk): auth.test checks a bot token, conversations.list lists its
channels and chat.postMessage posts. An incoming webhook posts to one channel
and lists none; it is asked with an empty text, which a live webhook refuses
with 'no_text' without posting.

There is no Slack app of the host's: the agency makes its own app, installs
it in its workspace and pastes the bot token, or pastes one webhook URL.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from shipvoice.sdk.integrations import AlertsRefused, Destination, Reached
from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient
from slack_sdk.webhook.async_client import AsyncWebhookClient

BOT_TOKEN = "bot_token"
WEBHOOK = "webhook"
WEBHOOK_PREFIX = "https://hooks.slack.com/"
# A webhook says nothing about its workspace; this is what is shown.
WEBHOOK_WORKSPACE = "Slack"
MAX_CHANNELS = 1000


def _web(token: str) -> AsyncWebClient:
    return AsyncWebClient(token=token, timeout=10)


def _hook(url: str) -> AsyncWebhookClient:
    return AsyncWebhookClient(url, timeout=10)


def _said(error: SlackApiError) -> str:
    return str(error.response.get("error") or "unknown_error")


class SlackAlerts:
    ways = (BOT_TOKEN, WEBHOOK)

    def __init__(
        self,
        web: Callable[[str], AsyncWebClient] = _web,
        hook: Callable[[str], AsyncWebhookClient] = _hook,
    ) -> None:
        self._web = web
        self._hook = hook

    def refuses(self, way: str, secret: str) -> str | None:
        if way == BOT_TOKEN and not secret.strip().startswith("xoxb-"):
            return "That is not a bot token. It starts with xoxb-."
        if way == WEBHOOK and not secret.strip().startswith(WEBHOOK_PREFIX):
            return f"A Slack webhook URL starts with {WEBHOOK_PREFIX}."
        if way not in self.ways:
            return "Connect Slack with a bot token or an incoming webhook."
        return None

    async def check(self, client: httpx.AsyncClient, way: str, secret: str) -> Reached:
        secret = secret.strip()
        if way == BOT_TOKEN:
            return await self._who(secret)
        await self._probe(secret)
        return Reached(WEBHOOK_WORKSPACE)

    async def _who(self, token: str) -> Reached:
        """auth.test: the workspace's name and id."""
        try:
            answer = await self._web(token).auth_test()
        except SlackApiError as error:
            raise AlertsRefused(
                f"Slack refused this token ({_said(error)}). Copy the Bot User "
                "OAuth Token from OAuth & Permissions in your app."
            ) from error
        except Exception as error:
            raise AlertsRefused(
                f"Could not reach Slack ({type(error).__name__}). Try again."
            ) from error
        team_id = answer.get("team_id")
        return Reached(
            str(answer.get("team") or "Slack"), str(team_id) if team_id else None
        )

    async def _probe(self, url: str) -> None:
        try:
            answer = await self._hook(url).send_dict({"text": ""})
        except Exception as error:
            raise AlertsRefused(
                f"Could not reach Slack ({type(error).__name__}). Try again."
            ) from error
        if answer.status_code == 400 and "no_text" in (answer.body or ""):
            return
        raise AlertsRefused(
            f"Slack does not know this webhook ({answer.status_code}"
            f"{': ' + answer.body if answer.body else ''}). Copy it again from "
            "Incoming Webhooks in your app."
        )

    async def destinations(
        self, client: httpx.AsyncClient, way: str, secret: str
    ) -> list[Destination]:
        """A bot token's channels; private ones appear once the bot is
        invited. Empty for a webhook."""
        if way != BOT_TOKEN:
            return []
        token = secret.strip()
        try:
            return await self._list(token, "public_channel,private_channel")
        except SlackApiError as error:
            # The manifest asks for channels:read only; without groups:read
            # Slack refuses private channels, so list the public ones.
            if _said(error) != "missing_scope":
                raise AlertsRefused(
                    f"Slack refused the channel list ({_said(error)})."
                ) from error
        try:
            return await self._list(token, "public_channel")
        except SlackApiError as error:
            raise AlertsRefused(
                f"Slack refused the channel list ({_said(error)})."
            ) from error

    async def _list(self, token: str, types: str) -> list[Destination]:
        web = self._web(token)
        found: list[Destination] = []
        cursor: str | None = None
        while len(found) < MAX_CHANNELS:
            answer: Any = await web.conversations_list(
                types=types, exclude_archived=True, limit=200, cursor=cursor
            )
            for c in answer.get("channels") or []:
                found.append(
                    Destination(
                        str(c.get("id") or ""),
                        str(c.get("name") or ""),
                        bool(c.get("is_private")),
                    )
                )
            cursor = (answer.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        return sorted(found, key=lambda c: c.name)

    async def post(
        self,
        client: httpx.AsyncClient,
        way: str,
        secret: str,
        destination: str | None,
        text: str,
    ) -> str | None:
        try:
            if way == WEBHOOK:
                answer = await self._hook(secret).send(text=text)
                return (
                    None
                    if answer.status_code == 200
                    else f"Slack answered {answer.status_code}"
                )
            if not destination:
                return "no channel named"
            await self._web(secret).chat_postMessage(
                channel=destination.lstrip("#"), text=text
            )
        except SlackApiError as error:
            return f"Slack refused: {_said(error)}"
        except Exception as error:
            return f"Could not reach Slack ({type(error).__name__})"
        return None
