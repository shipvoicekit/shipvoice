"""One X account, or the host's X app, through xdk, X's official Python SDK
(SocialAccount).

xdk is synchronous (requests), so each call runs on a worker thread with a
15 second timeout and one retry on 429 or 5xx. A client is made per call
with the token it needs: the app's bearer token for the webhook itself, the
signed-in account's access token for everything the account does. xdk is
never handed a refresh token; the host refreshes and gives a fresh access
token each time.

An X refusal is raised as XRefused with X's own status and words, so the
caller can say what X said.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, TypeVar, cast

import requests
from shipvoice.sdk.integrations import SocialRefused
from xdk import ApiError, Client
from xdk.activity.models import CreateSubscriptionRequest
from xdk.direct_messages.models import CreateByParticipantIdRequest
from xdk.media.models import UploadRequest as UploadMedia
from xdk.posts.models import CreateRequest as CreatePost
from xdk.schemas import (
    CreateActivitySubscriptionFilter,
    CreatePostsMedia,
    CreatePostsReply,
)
from xdk.webhooks.models import CreateRequest as CreateWebhook

TIMEOUT_S = 15.0
RETRIES = 1
# How long a GIF may stay in X's processing before the post goes without it.
PROCESSING_S = 60.0
# What the account is told about: a post that mentions it, a reply to one of
# its posts, and a direct message to it.
Event = Literal["post.mention.create", "post.reply.create", "dm.received"]
EVENTS: tuple[Event, ...] = ("post.mention.create", "post.reply.create", "dm.received")

T = TypeVar("T")


# X said no, or did not answer (status 0).
XRefused = SocialRefused


@dataclass(frozen=True)
class XApi:
    """What the host asks of X for one client."""

    bearer_token: str | None = None
    access_token: str | None = None
    # Tests mount a fake X on this session; None is xdk's own.
    session: requests.Session | None = None

    def _client(self, *, as_app: bool) -> Client:
        client = Client(
            bearer_token=self.bearer_token if as_app else None,
            access_token=None if as_app else self.access_token,
            timeout=TIMEOUT_S,
            max_retries=RETRIES,
        )
        if self.session is not None:
            client.session = self.session
        return client

    async def _run(self, call: Callable[[], T]) -> T:
        try:
            return await asyncio.to_thread(call)
        except ApiError as error:
            said = error.detail or error.title or str(error)
            # X's own reasons, which its detail line leaves out.
            data = error.data if isinstance(error.data, dict) else {}
            reasons = [
                str(e["message"])
                for e in data.get("errors") or []
                if isinstance(e, dict) and e.get("message")
            ]
            if reasons:
                said = f"{said} {' '.join(reasons)}"
            raise XRefused(error.status_code or 0, said) from None
        except requests.RequestException as error:
            raise XRefused(0, type(error).__name__) from None

    # The app's webhook: where X posts this client's events.

    async def create_webhook(self, url: str) -> str:
        made = await self._run(
            lambda: self._client(as_app=True).webhooks.create(CreateWebhook(url=url))
        )
        if made.data is None or not made.data.id:
            raise XRefused(0, "X made no webhook.")
        return str(made.data.id)

    async def delete_webhook(self, webhook_id: str) -> None:
        await self._run(lambda: self._client(as_app=True).webhooks.delete(webhook_id))

    # The account's subscriptions to its own activity.

    async def subscribe(self, event: str, user_id: str, webhook_id: str) -> str:
        body = CreateSubscriptionRequest(
            event_type=cast(Event, event),
            filter=CreateActivitySubscriptionFilter(user_id=user_id),
            webhook_id=webhook_id,
            tag=event,
        )
        made = await self._run(
            lambda: self._client(as_app=False).activity.create_subscription(body)
        )
        found = made.data.subscription if made.data else None
        found_id = _id_of(found)
        if not found_id:
            raise XRefused(0, f"X made no subscription for {event}.")
        return found_id

    async def unsubscribe(self, subscription_id: str) -> None:
        await self._run(
            lambda: self._client(as_app=False).activity.delete_subscription(
                subscription_id
            )
        )

    # What the account says.

    async def reply(self, text: str, in_reply_to: str) -> str:
        body = CreatePost(
            text=text, reply=CreatePostsReply(in_reply_to_tweet_id=in_reply_to)
        )
        made = await self._run(lambda: self._client(as_app=False).posts.create(body))
        if made.data is None:
            raise XRefused(0, "X kept no post.")
        return str(made.data.id)

    async def upload_media(self, data: bytes, *, gif: bool) -> str:
        """One image or GIF for a post: X's media id, once X has
        processed it."""
        body = UploadMedia(
            media=base64.b64encode(data).decode(),
            media_category="tweet_gif" if gif else "tweet_image",
        )
        made = await self._run(lambda: self._client(as_app=False).media.upload(body))
        if made.data is None or not made.data.id:
            raise XRefused(0, "X kept no image.")
        media_id = made.data.id
        info = made.data.processing_info
        waited = 0.0
        while info is not None and info.state in ("pending", "in_progress"):
            if waited >= PROCESSING_S:
                raise XRefused(0, "X was still processing the image.")
            pause = float(info.check_after_secs or 1)
            await asyncio.sleep(pause)
            waited += pause
            status = await self._run(
                lambda: self._client(as_app=False).media.get_upload_status(media_id)
            )
            info = status.data.processing_info if status.data else None
        if info is not None and info.state == "failed":
            raise XRefused(0, "X could not process the image.")
        return str(media_id)

    async def post(self, text: str, media_ids: list[str] | None = None) -> str:
        """A post of the account's own, with up to one image or GIF: X's id for it."""
        body = CreatePost(
            text=text,
            media=CreatePostsMedia(media_ids=media_ids) if media_ids else None,
        )
        made = await self._run(lambda: self._client(as_app=False).posts.create(body))
        if made.data is None:
            raise XRefused(0, "X kept no post.")
        return str(made.data.id)

    async def user(self, user_id: str) -> dict[str, str]:
        """Someone's name, handle and picture, as the account sees them."""
        found = await self._run(
            lambda: self._client(as_app=False).users.get_by_id(
                user_id, user_fields=["name", "username", "profile_image_url"]
            )
        )
        data = found.data
        if data is None:
            raise XRefused(0, "X has no such user.")
        named = {
            "name": data.name,
            "username": data.username,
            "profile_image_url": data.profile_image_url,
        }
        return {k: str(v) for k, v in named.items() if v}

    async def direct_message(self, participant_id: str, text: str) -> str:
        body = CreateByParticipantIdRequest(text=text)
        made = await self._run(
            lambda: self._client(as_app=False).direct_messages.create_by_participant_id(
                participant_id, body
            )
        )
        if made.data is None:
            raise XRefused(0, "X kept no message.")
        return str(made.data.dm_event_id)


def _id_of(found: Any) -> str | None:
    """A subscription's id: 'subscription_id' in xdk 0.14.0."""
    value = getattr(found, "subscription_id", None) if found is not None else None
    return str(value) if value else None
