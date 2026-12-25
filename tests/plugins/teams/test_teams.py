"""Teams through ShipVoice's alerts capability, against a workflow webhook
stood in for with httpx's MockTransport."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from shipvoice.plugins.teams import ALERTS, plugin
from shipvoice.plugins.teams import test as check_values
from shipvoice.sdk.plugins import Alerts, AlertsRefused
from shipvoice.sdk.plugins.testing import load_integration

HOOK = "https://prod-12.westus.logic.azure.com/workflows/abc/triggers/manual/paths/invoke?sig=good"


class Workflow:
    def __init__(self, status: int = 202) -> None:
        self.status = status
        self.posted: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.posted.append(json.loads(request.content))
        return httpx.Response(self.status)


def _run(workflow: Workflow, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(workflow)) as c:
            return await body(c)

    return asyncio.run(go())


def test_the_plugin_loads_and_offers_alerts():
    assert load_integration("teams") is plugin
    assert isinstance(plugin.alerts, Alerts)


def test_only_a_teams_workflow_address_is_taken_and_nothing_is_posted_to_check():
    workflow = Workflow()
    assert (
        _run(workflow, lambda c: ALERTS.check(c, "webhook", HOOK)).name
        == "Teams channel"
    )
    with pytest.raises(AlertsRefused, match="Teams workflow webhook"):
        _run(workflow, lambda c: ALERTS.check(c, "webhook", "https://example.com/hook"))
    assert workflow.posted == []


def test_an_alert_posts_an_adaptive_card_with_its_words():
    workflow = Workflow()
    said = _run(
        workflow, lambda c: ALERTS.post(c, "webhook", HOOK, None, "Calls failing")
    )
    assert said is None
    (posted,) = workflow.posted
    attachment = posted["attachments"][0]
    assert attachment["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert attachment["content"]["body"][0]["text"] == "Calls failing"


def test_a_refused_post_is_said_not_raised():
    said = _run(Workflow(400), lambda c: ALERTS.post(c, "webhook", HOOK, None, "x"))
    assert said == "Teams answered 400"


@pytest.mark.parametrize("name", ["webhook", "webhook_url"])
def test_the_test_reads_the_address(name):
    ok = asyncio.run(check_values(httpx.AsyncClient(), {name: HOOK}))
    bad = asyncio.run(check_values(httpx.AsyncClient(), {name: "http://x"}))
    assert ok.ok and not bad.ok
