"""Photon behind ShipVoice's Chats capability."""

from __future__ import annotations

import json
from collections.abc import Mapping

import httpx
from photon_api import WebhookVerificationError, verify_webhook
from shipvoice.integrations.photon.api import PLATFORMS, PhotonApi, message_of
from shipvoice.sdk.integrations import (
    ChatEvent,
    ChatMessage,
    ChatUser,
    EventRefused,
    Session,
)


def _api(client: httpx.AsyncClient, s: Session) -> PhotonApi:
    return PhotonApi(client, project_id=s.extra["project_id"], api_key=s.token)


class PhotonChats:
    platforms = PLATFORMS

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        return Session(
            token=(values.get("api_key") or "").strip(),
            extra={"project_id": (values.get("project_id") or "").strip()},
        )

    async def user(
        self, client: httpx.AsyncClient, s: Session, platform: str, handle: str
    ) -> ChatUser:
        return await _api(client, s).user(platform, handle)

    async def space(
        self,
        client: httpx.AsyncClient,
        s: Session,
        platform: str,
        participant_ids: list[str],
    ) -> str:
        return await _api(client, s).space(platform, participant_ids)

    async def send_text(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        space_id: str,
        sender_id: str,
        text: str,
        parent_id: str | None = None,
        subject: str | None = None,
        idempotency: str | None = None,
    ) -> ChatMessage:
        return await _api(client, s).send_text(
            space_id=space_id,
            sender_id=sender_id,
            text=text,
            parent_id=parent_id,
            subject=subject,
            idempotency=idempotency,
        )

    async def typing(
        self,
        client: httpx.AsyncClient,
        s: Session,
        space_id: str,
        sender_id: str,
        on: bool = True,
    ) -> None:
        await _api(client, s).typing(space_id, sender_id, on)

    async def read(
        self, client: httpx.AsyncClient, s: Session, message_id: str
    ) -> None:
        await _api(client, s).read(message_id)

    async def messages(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        platform: str | None = None,
        direction: str | None = None,
        page_size: int = 20,
    ) -> list[ChatMessage]:
        return await _api(client, s).messages(
            platform=platform, direction=direction, page_size=page_size
        )

    async def message(
        self, client: httpx.AsyncClient, s: Session, message_id: str
    ) -> ChatMessage:
        return await _api(client, s).message(message_id)

    async def subscribe(
        self, client: httpx.AsyncClient, s: Session, url: str, events: list[str]
    ) -> tuple[str, str]:
        return await _api(client, s).subscribe(url, events)

    async def unsubscribe(
        self, client: httpx.AsyncClient, s: Session, subscription_id: str
    ) -> None:
        await _api(client, s).unsubscribe(subscription_id)

    def event(self, body: bytes, headers: Mapping[str, str], secret: str) -> ChatEvent:
        """A Standard Webhooks delivery, checked with Photon's own verifier."""
        try:
            verify_webhook(body, dict(headers), secret=secret)
            event = json.loads(body)
        except (WebhookVerificationError, ValueError) as error:
            raise EventRefused("The event is not signed with this secret.") from error
        if not isinstance(event, dict):
            raise EventRefused("The event cannot be read.")
        kind = str(event.get("type") or "")
        if kind != "message.received":
            return ChatEvent(kind)
        found = (event.get("data") or {}).get("object") or {}
        return ChatEvent(kind, message_of(found))
