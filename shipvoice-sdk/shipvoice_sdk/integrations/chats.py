"""Chat channels an integration may carry (clean-Core step 13): the people
and the account's own lines on each platform, the conversations between
them, sending and reading messages, and the signed events the service posts
when a message arrives.

The host keeps the conversations an agent answers, who may be messaged, and
where the events are sent. The plugin reaches its vendor and turns its
answers into the plain shapes here.

The HTTP client is the one the host lends ('Context.http', an
httpx.AsyncClient). The SDK names it for type checking only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from shipvoice_sdk.integrations.crm import Session

if TYPE_CHECKING:
    import httpx


class ChatsRefused(Exception):
    """The service answered with an error, or not at all (status 0)."""

    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail or code or f"The service answered {status}.")
        self.status = status
        self.code = code


class EventRefused(Exception):
    """An event that is not signed with the secret, or cannot be read."""


@dataclass(frozen=True)
class ChatUser:
    """A person, or one of the account's own lines (kind 'agent')."""

    id: str
    handle: str
    kind: str


@dataclass(frozen=True)
class ChatMessage:
    """The fields of a message the host reads, on any platform."""

    id: str
    platform: str
    status: str
    created_at: str
    content: dict[str, Any] = field(default_factory=dict)
    sent_by: ChatUser | None = None
    # The account's line it came to, or was sent to.
    line: ChatUser | None = None
    space_id: str = ""


@dataclass(frozen=True)
class ChatEvent:
    """One signed event: its type, and the message it is about, if any."""

    type: str
    message: ChatMessage | None = None


@runtime_checkable
class Chats(Protocol):
    """Chat channels in one connected account."""

    # The platforms a message can travel on, as the vendor names them.
    platforms: tuple[str, ...]

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session: ...

    async def user(
        self, client: httpx.AsyncClient, s: Session, platform: str, handle: str
    ) -> ChatUser:
        """The user with this handle on this platform, made when new."""
        ...

    async def space(
        self,
        client: httpx.AsyncClient,
        s: Session,
        platform: str,
        participant_ids: list[str],
    ) -> str:
        """The id of the conversation between these users, made when new."""
        ...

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
    ) -> ChatMessage: ...

    async def typing(
        self,
        client: httpx.AsyncClient,
        s: Session,
        space_id: str,
        sender_id: str,
        on: bool = True,
    ) -> None: ...

    async def read(
        self, client: httpx.AsyncClient, s: Session, message_id: str
    ) -> None: ...

    async def messages(
        self,
        client: httpx.AsyncClient,
        s: Session,
        *,
        platform: str | None = None,
        direction: str | None = None,
        page_size: int = 20,
    ) -> list[ChatMessage]:
        """Messages, newest first."""
        ...

    async def message(
        self, client: httpx.AsyncClient, s: Session, message_id: str
    ) -> ChatMessage: ...

    async def subscribe(
        self, client: httpx.AsyncClient, s: Session, url: str, events: list[str]
    ) -> tuple[str, str]:
        """Events sent to this address: the subscription's id and its signing
        secret, which the service shows only once."""
        ...

    async def unsubscribe(
        self, client: httpx.AsyncClient, s: Session, subscription_id: str
    ) -> None: ...

    def event(self, body: bytes, headers: Mapping[str, str], secret: str) -> ChatEvent:
        """One posted event, its signature checked. Raises EventRefused."""
        ...
