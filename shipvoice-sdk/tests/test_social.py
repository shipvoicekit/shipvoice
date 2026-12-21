"""An integration carries a client's account on a social network: an object
with the Social methods, on Integration.social."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from shipvoice_sdk.integrations import Integration, Outcome, Social, SocialAccount


class Account:
    async def create_webhook(self, url: str) -> str:
        return "hook1"

    async def delete_webhook(self, webhook_id: str) -> None:
        return None

    async def subscribe(self, event: str, user_id: str, webhook_id: str) -> str:
        return f"{event}:{user_id}"

    async def unsubscribe(self, subscription_id: str) -> None:
        return None

    async def post(self, text: str, media_ids: list[str] | None = None) -> str:
        return "p1"

    async def reply(self, text: str, in_reply_to: str) -> str:
        return "p2"

    async def upload_media(self, data: bytes, *, gif: bool) -> str:
        return "m1"

    async def user(self, user_id: str) -> dict[str, str]:
        return {"name": "Kai"}

    async def direct_message(self, participant_id: str, text: str) -> str:
        return "d1"


class Network:
    events = ("post.mention.create",)

    def account(
        self,
        *,
        bearer_token: str | None = None,
        access_token: str | None = None,
        session: Any = None,
    ) -> Account:
        return Account()

    def verified(self, secret: str, body: bytes, headers: Mapping[str, str]) -> bool:
        return headers.get("signature") == secret

    def challenge(self, secret: str, token: str) -> dict[str, str] | None:
        return {"response_token": token} if token else None


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_a_network_and_its_accounts_ride_on_the_integration():
    network = Network()
    plugin = Integration(id="network", name="Network", test=_ok, social=network)
    assert isinstance(plugin.social, Social)
    assert isinstance(plugin.social.account(access_token="t"), SocialAccount)


def test_the_webhook_checks_are_the_networks():
    network = Network()
    assert network.verified("s", b"{}", {"signature": "s"})
    assert network.challenge("s", "") is None
