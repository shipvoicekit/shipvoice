"""The queue's own webhooks: signed, tried again, and never in a call's way."""

from __future__ import annotations

import json

import pytest
from aiohttp import web

from shipvoice.queue import _webhooks, signature
from shipvoice.queue._webhooks import Webhooks


@pytest.fixture
async def receiver(monkeypatch):
    got: list[tuple[bytes, str]] = []
    answers = [500, 200]

    async def take(request: web.Request) -> web.Response:
        body = await request.read()
        got.append((body, request.headers["X-Shipvoice-Signature"]))
        return web.Response(status=answers.pop(0) if answers else 200)

    app = web.Application()
    app.router.add_post("/hooks", take)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    monkeypatch.setenv("SHIPVOICE_QUEUE_WEBHOOK_URL", f"http://127.0.0.1:{port}/hooks")
    monkeypatch.setenv("SHIPVOICE_QUEUE_WEBHOOK_SECRET", "s3cret")
    monkeypatch.setattr(_webhooks, "_WAITS_S", (0.01, 0.01, 0.01))
    yield got
    await runner.cleanup()


async def test_an_event_arrives_signed_after_a_failed_try(receiver):
    hooks = Webhooks()
    hooks.emit("call.waiting", call_id="a", position=2)
    await hooks.flush()
    (first, _), (body, signed) = receiver
    assert first == body  # the same id, so a receiver can drop the repeat
    assert signed == signature(body, "s3cret")
    event = json.loads(body)
    assert (event["event"], event["call_id"], event["position"]) == (
        "call.waiting",
        "a",
        2,
    )
    assert event["id"].startswith("evt_") and event["at"]


async def test_nothing_goes_out_unsigned(receiver, monkeypatch, caplog):
    monkeypatch.delenv("SHIPVOICE_QUEUE_WEBHOOK_SECRET")
    hooks = Webhooks()
    hooks.emit("call.waiting")
    await hooks.flush()
    assert receiver == []
    assert "SHIPVOICE_QUEUE_WEBHOOK_SECRET" in caplog.text


async def test_a_receiver_that_is_gone_is_given_up_on(receiver, monkeypatch, caplog):
    monkeypatch.setenv("SHIPVOICE_QUEUE_WEBHOOK_URL", "http://127.0.0.1:1/hooks")
    hooks = Webhooks()
    hooks.emit("call.left", reason="hung_up")
    await hooks.flush()
    assert "call.left was not delivered" in caplog.text
