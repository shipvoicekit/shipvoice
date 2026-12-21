"""An integration is a place alerts are posted: an object with the Alerts
methods, on Integration.alerts."""

from __future__ import annotations

from typing import Any

from shipvoice_sdk.integrations import (
    Alerts,
    AlertsRefused,
    Destination,
    Integration,
    Outcome,
    Reached,
)


class Fake:
    ways = ("webhook",)

    def refuses(self, way: str, secret: str) -> str | None:
        return None if secret.startswith("https://") else "Paste the webhook URL."

    async def check(self, client: Any, way: str, secret: str) -> Reached:
        return Reached("#alerts")

    async def destinations(
        self, client: Any, way: str, secret: str
    ) -> list[Destination]:
        return []

    async def post(
        self, client: Any, way: str, secret: str, destination: str | None, text: str
    ) -> str | None:
        return None


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_an_object_with_the_alerts_methods_is_alerts_on_its_integration():
    fake = Fake()
    assert isinstance(fake, Alerts)
    assert Integration(id="chat", name="Chat", test=_ok, alerts=fake).alerts is fake
    assert fake.refuses("webhook", "x") == "Paste the webhook URL."


def test_a_refusal_carries_its_reason():
    assert AlertsRefused("Bad token.").reason == "Bad token."
