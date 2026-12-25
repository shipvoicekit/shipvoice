"""Discord through ShipVoice's alerts capability, against a channel webhook
stood in for with httpx's MockTransport."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from shipvoice.plugins.discord import ALERTS, plugin
from shipvoice.plugins.discord import test as check_values
from shipvoice.sdk.plugins import Alerts, AlertsRefused
from shipvoice.sdk.plugins.testing import load_integration

HOOK = "https://discord.com/api/webhooks/1234567890/good-token-abcd"


class Webhook:
    """Discord's webhook endpoint: GET says what the hook is, POST posts."""

    def __init__(self) -> None:
        self.posted: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if not str(request.url).endswith("/good-token-abcd"):
            return httpx.Response(404, json={"message": "Unknown Webhook"})
        if request.method == "GET":
            return httpx.Response(200, json={"name": "Alerts", "channel_id": "555"})
        self.posted.append(json.loads(request.content))
        return httpx.Response(204)


def _run(hook: Webhook, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(hook)) as c:
            return await body(c)

    return asyncio.run(go())


def test_the_plugin_loads_and_offers_alerts():
    assert load_integration("discord") is plugin
    assert isinstance(plugin.alerts, Alerts)


def test_a_webhook_is_checked_without_posting():
    hook = Webhook()
    found = _run(hook, lambda c: ALERTS.check(c, "webhook", HOOK))
    assert (found.name, found.id) == ("Alerts", "555") and hook.posted == []
    with pytest.raises(AlertsRefused, match="does not know this webhook"):
        _run(hook, lambda c: ALERTS.check(c, "webhook", HOOK.replace("good", "gone")))


def test_a_url_of_another_host_is_refused_before_asking():
    assert ALERTS.refuses("webhook", "https://example.com/x")
    assert ALERTS.refuses("webhook", HOOK) is None


def test_an_alert_posts_its_words_with_mentions_off():
    hook = Webhook()
    assert (
        _run(
            hook,
            lambda c: ALERTS.post(c, "webhook", HOOK, None, "@everyone calls failing"),
        )
        is None
    )
    (posted,) = hook.posted
    assert posted["content"] == "@everyone calls failing"
    assert posted["allowed_mentions"] == {"parse": []}


def test_a_refused_post_is_said_not_raised():
    gone = HOOK.replace("good", "gone")
    assert (
        _run(Webhook(), lambda c: ALERTS.post(c, "webhook", gone, None, "x"))
        == "Discord answered 404"
    )


@pytest.mark.parametrize("name", ["webhook", "webhook_url"])
def test_the_test_names_the_webhook(name):
    found = _run(Webhook(), lambda c: check_values(c, {name: HOOK}))
    assert found.ok and "Alerts" in found.message
