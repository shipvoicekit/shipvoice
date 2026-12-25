"""Slack through ShipVoice's alerts capability, against Slack's Web API and
one incoming webhook served on a local port."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from slack_sdk.web.async_client import AsyncWebClient
from slack_sdk.webhook.async_client import AsyncWebhookClient

from shipvoice.plugins.slack import ALERTS, SlackAlerts, plugin
from shipvoice.plugins.slack import test as check_values
from shipvoice.sdk.plugins import Alerts, AlertsRefused
from shipvoice.sdk.plugins.testing import load_integration

GOOD_TOKEN = "xoxb-good-token-1234"
SLACK_HOOK = "https://hooks.slack.com/services/T000/B000/good"


class SlackServer:
    """Slack's Web API and one incoming webhook, as far as this package uses them."""

    def __init__(self) -> None:
        self.posted: list[dict[str, Any]] = []
        self.hooked: list[dict[str, Any]] = []
        self.private_scope = True
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def _answer(self, status: int, body: Any) -> None:
                raw = body if isinstance(body, str) else json.dumps(body)
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(raw.encode())

            def do_GET(self) -> None:
                self.do_POST()

            def do_POST(self) -> None:
                size = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(size).decode()
                path, _, query = self.path.partition("?")
                if "json" in (self.headers.get("content-type") or ""):
                    body = json.loads(raw or "{}") or {}
                else:
                    body = {k: v[0] for k, v in parse_qs(raw or query).items()}
                self.path = path
                token = (self.headers.get("authorization") or "").removeprefix(
                    "Bearer "
                )
                if self.path.startswith("/hook/"):
                    if self.path != "/hook/good":
                        return self._answer(404, "no_service")
                    if not body.get("text"):
                        return self._answer(400, "no_text")
                    outer.hooked.append(body)
                    return self._answer(200, "ok")
                if token != GOOD_TOKEN:
                    return self._answer(200, {"ok": False, "error": "invalid_auth"})
                method = self.path.removeprefix("/api/")
                if method == "auth.test":
                    return self._answer(
                        200, {"ok": True, "team": "Kai's agency", "team_id": "T1"}
                    )
                if method == "conversations.list":
                    if "private_channel" in body.get("types", "") and not (
                        outer.private_scope
                    ):
                        return self._answer(
                            200, {"ok": False, "error": "missing_scope"}
                        )
                    channels = [
                        {"id": "C1", "name": "voice-alerts", "is_private": False},
                        {"id": "C2", "name": "ops", "is_private": False},
                    ]
                    if "private_channel" in body.get("types", ""):
                        channels.append(
                            {"id": "G3", "name": "on-call", "is_private": True}
                        )
                    return self._answer(200, {"ok": True, "channels": channels})
                if method == "chat.postMessage":
                    if body.get("channel") == "missing":
                        return self._answer(
                            200, {"ok": False, "error": "channel_not_found"}
                        )
                    outer.posted.append(body)
                    return self._answer(200, {"ok": True, "ts": "1.0"})
                return self._answer(200, {"ok": False, "error": "unknown_method"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def web(self, token: str) -> AsyncWebClient:
        return AsyncWebClient(token=token, base_url=f"{self.base}/api/")

    def hook(self, url: str) -> AsyncWebhookClient:
        return AsyncWebhookClient(f"{self.base}/hook/{url.rsplit('/', 1)[-1]}")


@pytest.fixture
def slack() -> SlackServer:
    return SlackServer()


def _alerts(server: SlackServer) -> SlackAlerts:
    return SlackAlerts(web=server.web, hook=server.hook)


def _run(body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient() as client:
            return await body(client)

    return asyncio.run(go())


def test_the_plugin_loads_and_offers_alerts():
    assert load_integration("slack") is plugin
    assert isinstance(plugin.alerts, Alerts)
    assert ALERTS.ways == ("bot_token", "webhook")


def test_a_bot_token_is_checked_with_auth_test(slack):
    found = _run(lambda c: _alerts(slack).check(c, "bot_token", GOOD_TOKEN))
    assert (found.name, found.id) == ("Kai's agency", "T1")
    with pytest.raises(AlertsRefused, match="invalid_auth"):
        _run(lambda c: _alerts(slack).check(c, "bot_token", "xoxb-wrong"))


def test_a_webhook_is_checked_without_posting(slack):
    found = _run(lambda c: _alerts(slack).check(c, "webhook", SLACK_HOOK))
    assert found.name == "Slack" and slack.hooked == []
    with pytest.raises(AlertsRefused, match="does not know this webhook"):
        _run(
            lambda c: _alerts(slack).check(
                c, "webhook", SLACK_HOOK.replace("good", "bad")
            )
        )


def test_a_secret_of_the_wrong_shape_is_refused_before_asking():
    assert "hooks.slack.com" in (
        ALERTS.refuses("webhook", "https://example.com/x") or ""
    )
    assert ALERTS.refuses("webhook", SLACK_HOOK) is None
    assert "xoxb-" in (ALERTS.refuses("bot_token", "xoxp-user") or "")


def test_channels_list_private_ones_and_fall_back_to_public_without_the_scope(slack):
    found = _run(lambda c: _alerts(slack).destinations(c, "bot_token", GOOD_TOKEN))
    assert [d.name for d in found] == ["on-call", "ops", "voice-alerts"]
    slack.private_scope = False
    public = _run(lambda c: _alerts(slack).destinations(c, "bot_token", GOOD_TOKEN))
    assert [d.name for d in public] == ["ops", "voice-alerts"]
    assert _run(lambda c: _alerts(slack).destinations(c, "webhook", SLACK_HOOK)) == []


def test_a_post_reaches_its_channel_and_a_failure_is_said_not_raised(slack):
    alerts = _alerts(slack)
    assert (
        _run(lambda c: alerts.post(c, "bot_token", GOOD_TOKEN, "#ops", "Calls failing"))
        is None
    )
    assert slack.posted[0]["channel"] == "ops"
    missing = _run(lambda c: alerts.post(c, "bot_token", GOOD_TOKEN, "missing", "x"))
    assert missing == "Slack refused: channel_not_found"
    assert _run(lambda c: alerts.post(c, "webhook", SLACK_HOOK, None, "Hi")) is None
    assert slack.hooked[0]["text"] == "Hi"


def test_the_test_names_the_workspace(slack, monkeypatch):
    import shipvoice.plugins.slack as module

    monkeypatch.setattr(module, "ALERTS", _alerts(slack))
    found = _run(lambda c: check_values(c, {"bot_token": GOOD_TOKEN}))
    assert found.ok and "Kai's agency" in found.message


@pytest.mark.parametrize("name", ["webhook", "webhook_url"])
def test_the_test_reads_the_webhook(slack, monkeypatch, name):
    import shipvoice.plugins.slack as module

    monkeypatch.setattr(module, "ALERTS", _alerts(slack))
    assert _run(lambda c: check_values(c, {name: SLACK_HOOK})).ok
    assert not _run(lambda c: check_values(c, {name: "https://x.example"})).ok
