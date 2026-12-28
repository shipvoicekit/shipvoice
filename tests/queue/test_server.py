"""The queue as JSON: who may read it, and what others may report."""

from __future__ import annotations

import base64
import hashlib
import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from livekit import api

from shipvoice.queue import Queue, signature
from shipvoice.queue._server import Board, make_app, serve
from shipvoice.queue._store import Call, SQLiteStore

SECRET = "a-test-secret"
KEY, KEY_SECRET = "devkey", "secret-that-is-long-enough-for-tests"


@pytest.fixture
def board(tmp_path, monkeypatch) -> Board:
    monkeypatch.setenv("SHIPVOICE_QUEUE_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("LIVEKIT_API_KEY", KEY)
    monkeypatch.setenv("LIVEKIT_API_SECRET", KEY_SECRET)
    monkeypatch.delenv("SHIPVOICE_QUEUE_TOKEN", raising=False)
    monkeypatch.delenv("SHIPVOICE_QUEUE_WEBHOOK_URL", raising=False)
    return Board("front-desk", 1, SQLiteStore("front-desk", 1, tmp_path / "queue.db"))


@pytest.fixture
def client(board):
    with TestClient(make_app(board, token=""), base_url="http://localhost") as made:
        yield made


def post(client: TestClient, payload: dict, secret: str = SECRET):
    body = json.dumps(payload).encode()
    headers = {"X-Shipvoice-Signature": signature(body, secret)}
    return client.post("/events", content=body, headers=headers)


async def test_the_board_shows_who_talks_and_who_waits(board, client):
    john = Call("a", "room-a", "sip_1", "John Doe", "+14165550134")
    await board.store.step(john, "t", join=True)
    await board.store.step(Call("b", "room-b", "web-user"), "t", join=True)
    shown = client.get("/queue").json()
    assert shown["queue"] == {"id": "front-desk", "name": "front-desk"}
    assert shown["seats"] == {"inUse": 1, "max": 1}
    (talking,), (waiting,) = shown["active"], shown["callers"]
    assert (talking["name"], talking["number"], talking["with"]) == (
        "John Doe",
        "+14165550134",
        "ai",
    )
    # A caller from the web has no number, so their identity stands in for it.
    assert (waiting["number"], waiting["position"], waiting["stage"]) == (
        "web-user",
        1,
        "ai",
    )
    assert shown["history"][-1]["waiting"] == 1


async def test_a_call_handed_to_a_person_moves_to_them_and_leaves(board, client):
    await board.store.step(Call("a", "room-a", number="+14165550134"), "t", join=True)
    # Pro may know the call by another id: the room says it is the same one.
    call = {"call_id": "pro-1", "room": "room-a", "caller": {"number": "+14165550134"}}
    assert (
        post(client, {"event": "call.ringing", "person": "Kai", **call}).status_code
        == 204
    )
    shown = client.get("/queue").json()
    assert shown["active"] == []
    assert shown["callers"][0]["ringing"] == {"personId": "Kai"}
    assert shown["people"][0]["status"] == "ringing"
    post(client, {"event": "call.with_person", "person": "Kai", **call})
    shown = client.get("/queue").json()
    assert shown["callers"] == []
    assert shown["active"][0]["with"] == {"personId": "Kai"}
    assert shown["people"][0]["status"] == "on_call"
    post(client, {"event": "call.ended", "call_id": "pro-1"})
    assert client.get("/queue").json()["people"] == []


def test_events_need_the_right_signature_and_a_person(client, monkeypatch):
    ringing = {"event": "call.ringing", "call_id": "a", "person": "Kai"}
    assert post(client, ringing, secret="wrong").status_code == 401
    assert client.post("/events", json=ringing).status_code == 401
    assert post(client, {**ringing, "person": ""}).status_code == 422
    assert post(client, {**ringing, "event": "call.barge_in"}).status_code == 422
    assert client.post("/events", content=b"x" * 70_000).status_code == 413
    monkeypatch.delenv("SHIPVOICE_QUEUE_WEBHOOK_SECRET")
    assert post(client, ringing).status_code == 503


def test_a_room_livekit_closed_takes_its_call_off_the_board(client):
    call = {"call_id": "a", "room": "room-a", "person": "Kai"}
    post(client, {"event": "call.with_person", **call})
    body = json.dumps({"event": "room_finished", "room": {"name": "room-a"}})
    digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    signed = api.AccessToken(KEY, KEY_SECRET).with_sha256(digest).to_jwt()
    forged = api.AccessToken(KEY, "x" * 40).with_sha256(digest).to_jwt()
    url, body_ = "/livekit", body.encode()
    refused = client.post(url, content=body_, headers={"Authorization": forged})
    assert refused.status_code == 401
    assert len(client.get("/queue").json()["people"]) == 1
    taken = client.post(url, content=body_, headers={"Authorization": signed})
    assert taken.status_code == 204
    assert client.get("/queue").json()["people"] == []


def test_reading_needs_the_token(tmp_path, monkeypatch):
    queue = Queue("q", seats=1, url=f"sqlite:///{tmp_path / 'q.db'}", max_waiting=5)
    monkeypatch.delenv("SHIPVOICE_QUEUE_TOKEN", raising=False)
    with pytest.raises(ValueError, match="SHIPVOICE_QUEUE_TOKEN"):
        queue.router()
    monkeypatch.setenv("SHIPVOICE_QUEUE_TOKEN", "tok")
    app = FastAPI()
    app.include_router(queue.router(), prefix="/queue-api")
    with TestClient(app) as client:
        assert client.get("/queue-api/queue").status_code == 401
        good = client.get("/queue-api/queue", headers={"Authorization": "Bearer tok"})
        assert good.json()["settings"]["maxWaiting"] == 5
        # The point for the chart comes from the router's own lifespan.
        time.sleep(0.2)
        again = client.get("/queue-api/queue", headers={"Authorization": "Bearer tok"})
        assert len(again.json()["history"]) == 2


def test_a_router_reads_a_store_of_yours_and_closes_it_when_the_app_stops(tmp_path):
    closed = []

    class Mine(SQLiteStore):
        async def aclose(self) -> None:
            closed.append(self)

    queue = Queue(
        "q", seats=4, store=lambda name, seats: Mine(name, seats, tmp_path / "q.db")
    )
    app = FastAPI()
    app.include_router(queue.router(token=""))
    with TestClient(app) as client:
        assert client.get("/queue").json()["seats"] == {"inUse": 0, "max": 4}
        assert closed == []
    assert len(closed) == 1


def test_settings_never_show_a_secret(client, monkeypatch):
    monkeypatch.setenv(
        "SHIPVOICE_QUEUE_WEBHOOK_URL", "https://u:p@hooks.example.com/k3y?token=t0k"
    )
    settings = client.get("/queue").json()["settings"]
    assert settings["webhookHost"] == "hooks.example.com"
    assert settings["secretSet"] is True
    assert "k3y" not in json.dumps(settings) and SECRET not in json.dumps(settings)


def test_only_pages_you_name_or_run_here_may_read(board):
    app = make_app(board, token="", origins=["https://console.example.com"])
    client = TestClient(app, base_url="http://localhost")
    allow = "access-control-allow-origin"
    for origin, allowed in {
        "http://localhost:5173": True,
        "https://console.example.com": True,
        "https://localhost.example.com": False,
    }.items():
        answer = client.get("/queue", headers={"Origin": origin})
        assert (allow in answer.headers) is allowed
    # A website whose name points at this machine gets nothing.
    assert client.get("/queue", headers={"Host": "evil.example"}).status_code == 400


def test_serve_refuses_to_open_up_without_a_token(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_QUEUE_TOKEN", raising=False)
    said = serve("q", 1, host="0.0.0.0", port=1, origins=[])
    assert "SHIPVOICE_QUEUE_TOKEN" in said
