"""Photon through ShipVoice's Chats capability, against Photon's API stood in
for with httpx's MockTransport, answering as its OpenAPI document (version
2026-07-01) says."""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from shipvoice.integrations.photon import CHATS, plugin
from shipvoice.integrations.photon import test as check_key
from shipvoice.sdk.integrations import Chats, ChatsRefused, EventRefused
from shipvoice.sdk.integrations.testing import load_integration
from standardwebhooks.webhooks import Webhook

PROJECT = "pho_prj_00000000000000000000000001"
KEY = "pho_sk_test_key"
LINE = "pho_usr_00000000000000000000000001"
SPACE = "pho_spc_00000000000000000000000001"
CALLER = "+15555550188"
VALUES = {"project_id": PROJECT, "api_key": KEY}


class Photon:
    """Photon's API, as far as this package reaches it."""

    def __init__(self) -> None:
        self.secret = "whsec_" + base64.b64encode(secrets.token_bytes(24)).decode()
        self.subscribed: list[dict[str, Any]] = []
        self.unsubscribed: list[str] = []
        self.sent: list[dict[str, Any]] = []
        self.mode = "shared"
        self.lines: list[dict[str, Any]] = [
            {"id": "pho_res_1", "type": "cosmos_line", "abilities": ["sms"]}
        ]
        self.received: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Photon-Version"] == "2026-07-01"
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(
                401, json={"code": "unauthenticated", "detail": "Bad key."}
            )
        path = request.url.path.removeprefix(f"/v1/projects/{PROJECT}")
        if request.method == "POST" and path in ("/messages", "/spaces"):
            # A retried send is not a second message. Users need no key:
            # Photon returns the same one for the same handle.
            assert request.headers.get("Idempotency-Key")
        if path == "":
            return httpx.Response(200, json={"id": PROJECT, "name": "Northwind"})
        if path == "/platforms/resources":
            return httpx.Response(200, json={"resources": self.lines})
        if path == "/platforms/imessage":
            return httpx.Response(200, json={"mode": self.mode})
        if path == "/webhooks/destinations" and request.method == "POST":
            self.subscribed.append(json.loads(request.content))
            return httpx.Response(
                201,
                json={
                    "destination": {"destinationId": "pho_whd_1"},
                    "signingSecret": self.secret,
                },
            )
        if path.startswith("/webhooks/destinations/") and request.method == "DELETE":
            self.unsubscribed.append(path.rsplit("/", 1)[1])
            return httpx.Response(204)
        if path == "/users":
            asked = json.loads(request.content)
            return httpx.Response(
                200, json={"id": f"pho_usr_{asked['platform']}", **asked}
            )
        if path == "/spaces":
            return httpx.Response(200, json={"id": "pho_spc_call"})
        if path == "/messages" and request.method == "POST":
            self.sent.append(json.loads(request.content))
            return httpx.Response(
                202, json={"id": f"pho_msg_{len(self.sent):026d}", "status": "accepted"}
            )
        if path == "/messages" and request.method == "GET":
            platform = request.url.params.get("platform")
            return httpx.Response(
                200,
                json={"items": [m for m in self.received if m["platform"] == platform]},
            )
        if path.startswith("/messages/"):
            return httpx.Response(200, json={"id": path[10:], "status": "delivered"})
        return httpx.Response(404, json={"code": "not_found", "detail": "No."})


def _message(text: str, *, platform: str = "imessage", id_: str = "m1") -> dict:
    return {
        "id": f"pho_msg_{id_}",
        "platform": platform,
        "createdAt": "2026-12-05T10:00:00.000Z",
        "content": {"type": "text", "format": "plain", "text": text},
        "sentBy": {"id": "pho_usr_caller", "handle": CALLER, "kind": "human"},
        "receivedBy": {"id": LINE, "handle": "+15555550100", "kind": "agent"},
        "space": {"id": SPACE, "kind": "direct"},
    }


def test_the_connect_test_names_each_channel_the_project_has():
    photon = Photon()
    photon.lines = [
        {"id": "r1", "abilities": ["sms", "pstn_voice"]},
        {"id": "r2", "abilities": ["telegram"]},
    ]

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(photon)) as c:
            return await check_key(c, VALUES)

    outcome = asyncio.run(go())
    assert outcome.ok
    reached = {r.name: r.ok for r in outcome.reaches}
    assert reached == {
        "iMessage (shared line)": True,
        "SMS": True,
        "WhatsApp Business": False,
        "Telegram": True,
        "Email": False,
        "Phone calls": True,
    }
    assert "Northwind" in outcome.message


def test_a_wrong_key_says_how_to_make_the_right_one():
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(Photon())) as c:
            return await check_key(c, {**VALUES, "api_key": "pho_sk_wrong"})

    outcome = asyncio.run(go())
    assert not outcome.ok
    assert "401" in outcome.message and "project API key" in outcome.message


def test_a_project_id_that_is_not_photons_is_caught_before_asking():
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(Photon())) as c:
            return await check_key(c, {**VALUES, "project_id": "prj_1"})

    assert "pho_prj_" in asyncio.run(go()).message


def _run(photon: Photon, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(photon)) as client:
            s = await CHATS.open(client, VALUES)
            return await body(client, s)

    return asyncio.run(go())


def test_the_plugin_loads_and_offers_chats():
    assert load_integration("photon") is plugin
    assert isinstance(plugin.chats, Chats)
    assert "imessage" in CHATS.platforms


def test_a_caller_gets_a_user_a_conversation_and_a_message():
    photon = Photon()

    async def body(c: httpx.AsyncClient, s: Any) -> Any:
        person = await CHATS.user(c, s, "sms", CALLER)
        space = await CHATS.space(c, s, "sms", [LINE, person.id])
        sent = await CHATS.send_text(
            c, s, space_id=space, sender_id=LINE, text="Hello", idempotency="k1"
        )
        return person, space, sent

    person, space, sent = _run(photon, body)
    assert (person.id, person.handle) == ("pho_usr_sms", CALLER)
    assert space == "pho_spc_call"
    assert sent.status == "accepted"
    assert photon.sent[0]["content"]["text"] == "Hello"


def test_messages_read_back_with_their_line_and_sender():
    photon = Photon()
    photon.received = [_message("Is the clinic open?")]

    async def body(c: httpx.AsyncClient, s: Any) -> Any:
        return await CHATS.messages(c, s, platform="imessage"), await CHATS.message(
            c, s, "pho_msg_x"
        )

    listed, one = _run(photon, body)
    (m,) = listed
    assert m.content["text"] == "Is the clinic open?"
    assert (m.sent_by.handle if m.sent_by else None) == CALLER
    assert (m.line.id if m.line else None) == LINE and m.space_id == SPACE
    assert one.status == "delivered"


def test_a_wrong_key_is_refused_with_its_status():
    async def body(c: httpx.AsyncClient, s: Any) -> Any:
        bad = await CHATS.open(c, {**VALUES, "api_key": "pho_sk_wrong"})
        try:
            await CHATS.message(c, bad, "m1")
        except ChatsRefused as refused:
            return refused.status, refused.code
        return None

    assert _run(Photon(), body) == (401, "unauthenticated")


def test_a_subscription_returns_its_id_and_its_secret():
    photon = Photon()

    async def body(c: httpx.AsyncClient, s: Any) -> Any:
        return await CHATS.subscribe(c, s, "https://hooks.test/p", ["message.received"])

    made = _run(photon, body)
    assert made == ("pho_whd_1", photon.secret)
    assert photon.subscribed[0]["enabledEvents"] == ["message.received"]


def _signed(secret: str, event: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    body = json.dumps(event).encode()
    msg_id = "msg_1"
    now = datetime.fromtimestamp(time.time(), UTC)
    signature = Webhook(secret).sign(msg_id, now, body.decode())
    headers = {
        "webhook-id": msg_id,
        "webhook-timestamp": str(int(now.timestamp())),
        "webhook-signature": signature,
    }
    return body, headers


def test_a_signed_message_event_reads_as_its_message():
    secret = Photon().secret
    body, headers = _signed(
        secret,
        {"type": "message.received", "data": {"object": _message("Book me in")}},
    )
    event = CHATS.event(body, headers, secret)
    assert event.type == "message.received"
    assert event.message is not None and event.message.content["text"] == "Book me in"


def test_an_event_signed_with_another_secret_is_refused():
    body, headers = _signed(Photon().secret, {"type": "message.received"})
    other = "whsec_" + base64.b64encode(secrets.token_bytes(24)).decode()
    with pytest.raises(EventRefused):
        CHATS.event(body, headers, other)
