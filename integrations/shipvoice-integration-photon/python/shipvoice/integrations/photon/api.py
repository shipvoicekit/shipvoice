"""Photon's API, for one client's Photon project.

Photon reaches people on iMessage, SMS, WhatsApp, Telegram and email, and
carries calls over SIP. Every call here goes through Photon's own Python SDK
(photonhq-api, Apache-2.0), so each request is built from the SDK's typed
inputs and each answer is checked against its models. The SDK sends the API
version it was generated for (2026-07-01) on every request, and an
Idempotency-Key on every POST.

The SDK is handed the httpx client the host lends (its address guard, and
the fakes in tests), never one of its own.

A project API key (pho_sk_...) is scoped to one project; the project's id
(pho_prj_...) is in every path.

Messages, users and spaces come back from the SDK as unions over every
platform and every state. The host reads the same few fields of each, so
they are narrowed here to the SDK's ChatMessage and ChatUser.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from photon_api import DEFAULT_API_VERSION, ApiError, AsyncPhoton, PhotonError
from photon_api.generated import models
from photon_api.rpc_generated import (
    CreateOrGetSpaceHeader,
    CreateOrGetSpaceInput,
    CreateOrGetSpacePath,
    CreateOrGetUserInput,
    CreateOrGetUserPath,
    CreateWebhookDestinationInput,
    CreateWebhookDestinationPath,
    DeleteWebhookDestinationInput,
    DeleteWebhookDestinationPath,
    GetMessageInput,
    GetMessagePath,
    GetProjectImessagePlatformInput,
    GetProjectImessagePlatformPath,
    GetProjectInput,
    GetProjectPath,
    ListMessagesInput,
    ListMessagesPath,
    ListMessagesQuery,
    ListResourcesInput,
    ListResourcesPath,
    ListResourcesQuery,
    MarkMessageReadHeader,
    MarkMessageReadInput,
    MarkMessageReadPath,
    SendMessageHeader,
    SendMessageInput,
    SendMessagePath,
    SetSpaceTypingInput,
    SetSpaceTypingPath,
)
from shipvoice.sdk.integrations import ChatMessage, ChatsRefused, ChatUser

# The API version this SDK speaks, which is also the one webhook deliveries
# follow.
VERSION = DEFAULT_API_VERSION
TIMEOUT_S = 15.0
# One retry: a message on a call should not wait out several backoffs.
ATTEMPTS = 2

# The channels a message can travel on, as Photon names them.
PLATFORMS = ("imessage", "sms", "whatsapp", "whatsapp_business", "telegram", "email")


PhotonRefused = ChatsRefused


def _refused(error: PhotonError) -> PhotonRefused:
    if not isinstance(error, ApiError):
        return PhotonRefused(0, "UNREACHABLE", "Photon did not answer.")
    body = error.body if isinstance(error.body, dict) else {}
    return PhotonRefused(
        error.status,
        str(body.get("code") or ""),
        str(body.get("detail") or body.get("title") or ""),
    )


def _plain(found: Any) -> dict[str, Any]:
    """An SDK answer as JSON, whichever member of a union it is."""
    if hasattr(found, "model_dump"):
        dumped = found.model_dump(mode="json", by_alias=True)
        return dumped if isinstance(dumped, dict) else {}
    return dict(found) if isinstance(found, Mapping) else {}


def user_of(found: Any) -> ChatUser | None:
    raw = _plain(found)
    if not raw.get("id"):
        return None
    return ChatUser(
        id=str(raw["id"]),
        handle=str(raw.get("handle") or ""),
        kind=str(raw.get("kind") or ""),
    )


def message_of(found: Any) -> ChatMessage:
    raw = _plain(found)
    space = raw.get("space") or {}
    content = raw.get("content")
    return ChatMessage(
        id=str(raw.get("id") or ""),
        platform=str(raw.get("platform") or ""),
        status=str(raw.get("status") or ""),
        created_at=str(raw.get("createdAt") or ""),
        content=content if isinstance(content, dict) else {},
        sent_by=user_of(raw.get("sentBy") or {}),
        line=user_of(raw.get("receivedBy") or raw.get("addressedTo") or {}),
        space_id=str(space.get("id") or "") if isinstance(space, dict) else "",
    )


class PhotonApi:
    """The calls the host makes, for one project and its API key."""

    def __init__(
        self, client: httpx.AsyncClient, *, project_id: str, api_key: str
    ) -> None:
        self.project_id = project_id.strip()
        self._sdk = AsyncPhoton(
            headers={"Authorization": f"Bearer {api_key.strip()}"},
            timeout=TIMEOUT_S,
            max_attempts=ATTEMPTS,
            client=client,
        )

    @classmethod
    def of(cls, client: httpx.AsyncClient, values: Mapping[str, str]) -> PhotonApi:
        return cls(client, project_id=values["project_id"], api_key=values["api_key"])

    # The project and what it has connected.

    async def project(self) -> models.Project:
        try:
            return await self._sdk.projects.get(
                GetProjectInput(path=GetProjectPath(projectId=self.project_id))
            )
        except PhotonError as error:
            raise _refused(error) from error

    async def resources(self) -> list[models.Resource]:
        """The project's lines, numbers, bots and domains that are in use."""
        try:
            page = await self._sdk.projects.platforms.list_resources(
                ListResourcesInput(
                    path=ListResourcesPath(projectId=self.project_id),
                    query=ListResourcesQuery(state="active", pageSize=100),
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
        return list(page.resources)

    async def imessage_mode(self) -> str | None:
        """'shared' or 'dedicated': how the project has iMessage."""
        try:
            found = await self._sdk.projects.platforms.get_imessage(
                GetProjectImessagePlatformInput(
                    path=GetProjectImessagePlatformPath(projectId=self.project_id)
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
        return str(_plain(found).get("mode") or "") or None

    # People, conversations and messages.

    async def user(self, platform: str, handle: str) -> ChatUser:
        """The user with this handle on this platform, made when new."""
        try:
            found = await self._sdk.projects.create_or_get_user(
                CreateOrGetUserInput(
                    path=CreateOrGetUserPath(id=self.project_id),
                    body=models.CreateOrGetUserRequest(
                        platform=models.Platform(platform), handle=handle
                    ),
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
        made = user_of(found)
        if made is None:
            raise PhotonRefused(200, "NO_ID", "Photon returned a user with no ID.")
        return made

    async def space(self, platform: str, participant_ids: list[str]) -> str:
        """The ID of the conversation between these users, made when new."""
        try:
            found = await self._sdk.projects.create_or_get_space(
                CreateOrGetSpaceInput(
                    path=CreateOrGetSpacePath(id=self.project_id),
                    body=models.CreateOrGetSpaceRequest(
                        platform=models.Platform(platform),
                        participantIds=participant_ids,
                    ),
                    headers=CreateOrGetSpaceHeader(
                        **{
                            "Idempotency-Key": f"space-{platform}-"
                            + "-".join(sorted(participant_ids))
                        }
                    ),
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
        made = str(_plain(found).get("id") or "")
        if not made:
            raise PhotonRefused(200, "NO_ID", "Photon returned a space with no ID.")
        return made

    async def send_text(
        self,
        *,
        space_id: str,
        sender_id: str,
        text: str,
        parent_id: str | None = None,
        subject: str | None = None,
        idempotency: str | None = None,
    ) -> ChatMessage:
        """Send plain text into a conversation as one of the agent's users.
        A subject goes with an email."""
        body = models.SendMessageRequest(
            spaceId=space_id,
            senderId=sender_id,
            content=models.SendTextContent(type="text", format="plain", text=text),
        )
        if parent_id:
            body.parentMessageId = parent_id
        if subject is not None:
            body.email = models.SendEmailOptions(subject=subject)
        try:
            sent = await self._sdk.projects.send_message(
                SendMessageInput(
                    path=SendMessagePath(id=self.project_id),
                    body=body,
                    headers=SendMessageHeader(**{"Idempotency-Key": idempotency})
                    if idempotency
                    else None,
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
        return message_of(sent)

    async def typing(self, space_id: str, sender_id: str, on: bool = True) -> None:
        try:
            await self._sdk.projects.set_space_typing(
                SetSpaceTypingInput(
                    path=SetSpaceTypingPath(id=self.project_id, spaceId=space_id),
                    body=models.SetSpaceTypingRequest(senderId=sender_id, typing=on),
                )
            )
        except PhotonError as error:
            raise _refused(error) from error

    async def read(self, message_id: str) -> None:
        try:
            await self._sdk.projects.mark_message_read(
                MarkMessageReadInput(
                    path=MarkMessageReadPath(id=self.project_id, messageId=message_id),
                    headers=MarkMessageReadHeader(
                        **{"Idempotency-Key": f"read-{message_id}"}
                    ),
                )
            )
        except PhotonError as error:
            raise _refused(error) from error

    async def messages(
        self,
        *,
        platform: str | None = None,
        direction: str | None = None,
        page_size: int = 20,
    ) -> list[ChatMessage]:
        """Messages, newest first."""
        query = ListMessagesQuery(pageSize=page_size)
        if platform:
            query.platform = models.Platform(platform)
        if direction:
            query.direction = models.MessageDirection(direction)
        try:
            page = await self._sdk.projects.list_messages(
                ListMessagesInput(
                    path=ListMessagesPath(id=self.project_id), query=query
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
        return [message_of(item) for item in page.items]

    async def message(self, message_id: str) -> ChatMessage:
        try:
            found = await self._sdk.projects.get_message(
                GetMessageInput(
                    path=GetMessagePath(id=self.project_id, messageId=message_id)
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
        if found is None:
            raise PhotonRefused(404, "NOT_FOUND", "Photon has no such message.")
        return message_of(found)

    # Events Photon posts to the host.

    async def subscribe(self, url: str, events: list[str]) -> tuple[str, str]:
        """A webhook destination for these events: its id and its signing
        secret, which Photon shows only this once."""
        try:
            made = await self._sdk.projects.create_webhook_destination(
                CreateWebhookDestinationInput(
                    path=CreateWebhookDestinationPath(projectId=self.project_id),
                    body=models.CreateWebhookDestinationRequest(
                        name="ShipVoice",
                        url=url,
                        apiVersion=VERSION,
                        enabledEvents=events,
                    ),
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
        destination = _plain(made.destination)
        return str(destination.get("destinationId") or ""), str(
            made.signingSecret or ""
        )

    async def unsubscribe(self, destination_id: str) -> None:
        try:
            await self._sdk.projects.delete_webhook_destination(
                DeleteWebhookDestinationInput(
                    path=DeleteWebhookDestinationPath(
                        projectId=self.project_id, destinationId=destination_id
                    )
                )
            )
        except PhotonError as error:
            raise _refused(error) from error
