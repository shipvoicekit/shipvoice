"""Where a team hears its alerts (clean-Core step 12): a chat tool's
workspace or channel, reached with a bot token or one webhook.

The host keeps the connection sealed, the rules, who hears what and when.
The plugin checks the token or webhook with its vendor, lists the places a
bot can post, and posts one message.

The HTTP client is the one the host lends ('Context.http', an
httpx.AsyncClient); a plugin on its vendor's own SDK may leave it unused.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    import httpx


class AlertsRefused(Exception):
    """The vendor did not accept the token or webhook; the reason is in
    plain words the person connecting can act on."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def webhook_of(values: Mapping[str, str]) -> str:
    """The webhook in a connection's values: 'webhook', as in
    SHIPVOICE_<ID>_WEBHOOK, or 'webhook_url'. Empty when there is none."""
    return (values.get("webhook") or values.get("webhook_url") or "").strip()


@dataclass(frozen=True)
class Reached:
    """What a token or webhook reaches: its workspace or channel's name, and
    the vendor's id for it when it gives one."""

    name: str
    id: str | None = None


@dataclass(frozen=True)
class Destination:
    """A place a bot can post, such as a channel."""

    id: str
    name: str
    private: bool = False


@runtime_checkable
class Alerts(Protocol):
    """A chat tool alerts are posted to."""

    # How the person connects it, such as 'bot_token' or 'webhook'.
    ways: tuple[str, ...]

    def refuses(self, way: str, secret: str) -> str | None:
        """What is wrong with the secret's shape, in plain words, before
        asking the vendor; None when it looks right."""
        ...

    async def check(self, client: httpx.AsyncClient, way: str, secret: str) -> Reached:
        """Ask the vendor without posting. Raises AlertsRefused."""
        ...

    async def destinations(
        self, client: httpx.AsyncClient, way: str, secret: str
    ) -> list[Destination]:
        """The places a bot token can post; empty for a webhook. Raises
        AlertsRefused."""
        ...

    async def post(
        self,
        client: httpx.AsyncClient,
        way: str,
        secret: str,
        destination: str | None,
        text: str,
    ) -> str | None:
        """Post one message. None when the vendor took it, else what went
        wrong. Never raises."""
        ...
