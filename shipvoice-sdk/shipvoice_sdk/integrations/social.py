"""A client's account on a social network (Social, clean-Core step 15): where
the network posts the account's events, the account's own posts, replies and
direct messages, and a person's public name.

The host keeps the sign-in (the network's OAuth and its refresh), the
account's row, its spend cap, and Captain, which decides what is said. It
hands the plugin a fresh access token for each request.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable


class SocialRefused(Exception):
    """The network said no, or did not answer (status 0), in its own words."""

    def __init__(self, status: int, said: str) -> None:
        super().__init__(said)
        self.status = status


@runtime_checkable
class SocialAccount(Protocol):
    """One client's account, or the host's app on the network."""

    async def create_webhook(self, url: str) -> str:
        """The app's webhook at this address: its id. Asked as the app."""
        ...

    async def delete_webhook(self, webhook_id: str) -> None: ...

    async def subscribe(self, event: str, user_id: str, webhook_id: str) -> str:
        """The account's events of this kind sent to the webhook: the id."""
        ...

    async def unsubscribe(self, subscription_id: str) -> None: ...

    async def post(self, text: str, media_ids: list[str] | None = None) -> str:
        """A post of the account's own: the network's id for it."""
        ...

    async def reply(self, text: str, in_reply_to: str) -> str: ...

    async def upload_media(self, data: bytes, *, gif: bool) -> str:
        """One image or GIF, once the network has processed it: its id."""
        ...

    async def user(self, user_id: str) -> dict[str, str]:
        """Someone's name, handle and picture, as the account sees them."""
        ...

    async def direct_message(self, participant_id: str, text: str) -> str: ...


@runtime_checkable
class Social(Protocol):
    """The network: an account to act through, and the checks on what its
    webhook sends."""

    # The events an account subscribes to.
    events: tuple[str, ...]

    def account(
        self,
        *,
        bearer_token: str | None = None,
        access_token: str | None = None,
        session: Any = None,
    ) -> SocialAccount:
        """The app (bearer_token) or one account (access_token). 'session' is
        the HTTP session the plugin's client may use; tests mount a fake
        network on it."""
        ...

    def verified(self, secret: str, body: bytes, headers: Mapping[str, str]) -> bool:
        """Whether an event is signed with the app's secret over its body."""
        ...

    def challenge(self, secret: str, token: str) -> dict[str, str] | None:
        """The answer to the network's webhook check, or None for a token
        that is not its shape."""
        ...
