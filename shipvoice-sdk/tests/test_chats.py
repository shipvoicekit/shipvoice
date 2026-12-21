"""An integration offers chat channels: an object with the Chats methods, on
Integration.chats."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.integrations import (
    ChatEvent,
    ChatMessage,
    Chats,
    ChatsRefused,
    ChatUser,
    EventRefused,
    Integration,
    Outcome,
    Session,
)


class Fake:
    platforms = ("sms",)

    async def open(self, client: Any, values: Mapping[str, str]) -> Session:
        return Session(token=values["api_key"])

    async def user(
        self, client: Any, s: Session, platform: str, handle: str
    ) -> ChatUser:
        return ChatUser("u1", handle, "human")

    async def space(
        self, client: Any, s: Session, platform: str, participant_ids: list[str]
    ) -> str:
        return "s1"

    async def send_text(self, client: Any, s: Session, **kw: Any) -> ChatMessage:
        return ChatMessage("m1", "sms", "accepted", "")

    async def typing(
        self, client: Any, s: Session, space_id: str, sender_id: str, on: bool = True
    ) -> None:
        return None

    async def read(self, client: Any, s: Session, message_id: str) -> None:
        return None

    async def messages(self, client: Any, s: Session, **kw: Any) -> list[ChatMessage]:
        return []

    async def message(self, client: Any, s: Session, message_id: str) -> ChatMessage:
        return ChatMessage(message_id, "sms", "delivered", "")

    async def subscribe(
        self, client: Any, s: Session, url: str, events: list[str]
    ) -> tuple[str, str]:
        return "sub1", "secret"

    async def unsubscribe(self, client: Any, s: Session, subscription_id: str) -> None:
        return None

    def event(self, body: bytes, headers: Mapping[str, str], secret: str) -> ChatEvent:
        if secret != "secret":
            raise EventRefused("not signed")
        return ChatEvent("message.received")


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_an_object_with_the_chats_methods_is_chats_on_its_integration():
    fake = Fake()
    assert isinstance(fake, Chats)
    assert Integration(id="chat", name="Chat", test=_ok, chats=fake).chats is fake
    assert Integration(id="chat", name="Chat", test=_ok).chats is None


def test_a_refusal_keeps_the_status_and_code():
    refused = ChatsRefused(401, "unauthenticated", "Bad key.")
    assert (refused.status, refused.code, str(refused)) == (
        401,
        "unauthenticated",
        "Bad key.",
    )
    assert str(ChatsRefused(0, "", "")) == "The service answered 0."
