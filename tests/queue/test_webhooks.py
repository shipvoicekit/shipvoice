"""The queue's own webhooks: from the backend's outbox, signed, tried again, sent once."""

from __future__ import annotations

import asyncio
import json

import pytest
from aiohttp import web

from shipvoice.queue import Call, Rules, signature
from shipvoice.queue._store import SQLiteStore
from shipvoice.queue._webhooks import Sender


@pytest.fixture
async def receiver(monkeypatch):
    got: list[tuple[bytes, str]] = []
    answers = [500]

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
    yield got
    await runner.cleanup()


@pytest.fixture
async def store(tmp_path):
    made = SQLiteStore("front-desk", Rules(seats=0), tmp_path / "q.db")
    await made.open()
    return made


async def test_an_event_arrives_signed_after_a_failed_try(receiver, store):
    await store.join(
        Call("a", "room-a", "sip_1", "John Doe", "+14165550134"), "token-a1"
    )
    sender = Sender(store)
    await sender.send()  # the receiver answers 500
    await asyncio.sleep(1.1)  # the next try waits a second
    await sender.send()
    await sender.send()
    await sender.aclose()
    (first, _), (body, signed) = receiver
    assert first == body and signed == signature(body, "s3cret")
    event = json.loads(body)
    assert event["event"] == "call.waiting" and event["position"] == 1
    assert event["caller"] == {
        "identity": "sip_1",
        "name": "John Doe",
        "number": "+14165550134",
    }
    assert event["id"].startswith("evt_") and event["at"].endswith("+00:00")


async def test_without_a_url_the_outbox_just_empties(store, monkeypatch):
    monkeypatch.delenv("SHIPVOICE_QUEUE_WEBHOOK_URL", raising=False)
    await store.join(Call("a"), "token-a1")
    await Sender(store).send()
    assert await store.outbox() == []


async def test_a_caller_after_hours_sends_call_closed_with_the_opening(tmp_path):
    from datetime import UTC, datetime, timedelta

    from shipvoice.queue import Hours

    today = datetime.now(UTC).date()
    always = {d: [("00:00", "24:00")] for d in Hours.weekdays("09:00", "17:00").weekly}
    always |= {"sat": [("00:00", "24:00")], "sun": [("00:00", "24:00")]}
    hours = Hours(always, closed=[today.isoformat()])  # closed today only
    made = SQLiteStore("front-desk", Rules(seats=1, hours=hours), tmp_path / "q.db")
    await made.open()
    await made.join(Call("a", number="+14165550134"), "token-a1")
    (closed,) = [e for e in await made.outbox() if e.event == "call.closed"]
    tomorrow = (today + timedelta(days=1)).isoformat()
    assert closed.payload["opens_at"] == f"{tomorrow}T00:00:00+00:00"
    assert closed.payload["offered"] is True
