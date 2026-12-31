"""The queue's API: what agents ask, what the page reads, what others report."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from livekit import api

from shipvoice.queue import Booked, Queue, _server, signature
from shipvoice.queue._server import make_app, serve
from shipvoice.queue.testing import opens_soon

SECRET = "a-test-secret"
KEY, KEY_SECRET = "devkey", "secret-that-is-long-enough-for-tests"
AUTH = {"Authorization": "Bearer tok"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("SHIPVOICE_QUEUE_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("LIVEKIT_API_KEY", KEY)
    monkeypatch.setenv("LIVEKIT_API_SECRET", KEY_SECRET)
    monkeypatch.setenv("SHIPVOICE_QUEUE_TOKEN", "tok")
    monkeypatch.delenv("SHIPVOICE_QUEUE_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("SHIPVOICE_QUEUE_SIP_TRUNK", raising=False)
    monkeypatch.setattr(_server, "SWEEP_S", 0.02)


class Dialer:
    """Stands in for the phone line: answers, or fails as told."""

    def __init__(self, fail: int = 0) -> None:
        self.rang: list[Booked] = []
        self.at: list[float] = []
        self.fail = fail

    async def __call__(self, booked: Booked) -> str:
        self.rang.append(booked)
        self.at.append(time.monotonic())
        if self.fail:
            self.fail -= 1
            raise TimeoutError
        return f"queue-callback-{booked.id}"


def app_for(tmp_path, **given: Any) -> TestClient:
    given.setdefault("dialer", None)
    queue = Queue("front-desk", db=f"sqlite:///{tmp_path / 'q.db'}", **given)
    app = FastAPI()
    app.include_router(queue.router(), prefix="/queue-api")
    return TestClient(app, base_url="http://localhost")


def join(client: TestClient, call_id: str, **call: Any) -> dict[str, Any]:
    body = {
        "queue": "front-desk",
        "call_id": call_id,
        "token": f"token-{call_id}-x",
        **call,
    }
    answer = client.post("/queue-api/calls", json=body, headers=AUTH)
    assert answer.status_code == 200, answer.text
    return answer.json()


def act(client: TestClient, call_id: str, what: str, **body: Any) -> dict[str, Any]:
    body = {"queue": "front-desk", "token": f"token-{call_id}-x", **body}
    answer = client.post(f"/queue-api/calls/{call_id}/{what}", json=body, headers=AUTH)
    assert answer.status_code == 200, answer.text
    return answer.json()


def board(client: TestClient) -> dict[str, Any]:
    return client.get("/queue-api/queue", headers=AUTH).json()


def until(check: Any, s: float = 5) -> None:
    ends = time.monotonic() + s
    while not check():
        assert time.monotonic() < ends, "it never happened"
        time.sleep(0.02)


def test_the_backend_seats_and_lines_up_calls(tmp_path):
    with app_for(tmp_path, seats=1) as client:
        john = {
            "room": "room-a",
            "identity": "sip_1",
            "name": "John Doe",
            "number": "+14165550134",
        }
        assert join(client, "a", **john) == {"action": "seat"}
        assert join(client, "b", identity="web-user") == {
            "action": "say",
            "position": 1,
            "text": "You are number 1 in line.",
        }
        assert act(client, "b", "beat") == {"action": "wait", "position": 1}
        shown = board(client)
        assert shown["seats"] == {"inUse": 1, "max": 1}
        (talking,), (waiting,) = shown["active"], shown["callers"]
        assert (talking["name"], talking["number"], talking["with"]) == (
            "John Doe",
            "+14165550134",
            "ai",
        )
        assert (waiting["number"], waiting["position"]) == ("web-user", 1)
        assert act(client, "a", "left") == {"changed": True}
        assert act(client, "a", "left") == {"changed": False}
        assert act(client, "b", "beat") == {"action": "seat"}


def test_every_route_but_the_signed_ones_asks_for_the_token(tmp_path, monkeypatch):
    with app_for(tmp_path, seats=1) as client:
        assert client.get("/queue-api/queue").status_code == 401
        body = {"queue": "front-desk", "call_id": "a", "token": "token-aa"}
        assert client.post("/queue-api/calls", json=body).status_code == 401
        wrong = {**body, "queue": "sales"}
        assert (
            client.post("/queue-api/calls", json=wrong, headers=AUTH).status_code == 404
        )
    monkeypatch.delenv("SHIPVOICE_QUEUE_TOKEN")
    with pytest.raises(ValueError, match="SHIPVOICE_QUEUE_TOKEN"):
        Queue("q", seats=1, dialer=None).router()


def test_no_trunk_no_callback_offer(tmp_path):
    with app_for(tmp_path, seats=0, offer_callback_after=0) as client:
        assert join(client, "a", number="+14165550134")["action"] == "say"
        change = client.patch(
            "/queue-api/queue/rules", json={"offer_callback_after": 5}, headers=AUTH
        )
        assert change.status_code == 409
        assert board(client)["settings"]["callbackAfterSeconds"] is None


def test_a_callback_keeps_the_place_and_rings_when_a_seat_frees(tmp_path):
    dialer = Dialer()
    with app_for(tmp_path, seats=1, offer_callback_after=0, dialer=dialer) as client:
        join(client, "a")
        offer = join(client, "b", room="room-b", name="John Doe", number="+14165550134")
        assert offer["action"] == "offer_callback" and "Press 1" in offer["text"]
        booked = act(client, "b", "callback", accepted=True)
        act(client, "b", "left")  # off the line: it may ring
        assert booked["booked"] is True
        join(client, "c", number="+15550000303")
        (waiting,) = board(client)["callbacks"]
        assert (waiting["number"], waiting["state"]) == ("+14165550134", "pending")
        act(client, "a", "left")
        until(lambda: dialer.rang)
        assert dialer.rang[0].call.number == "+14165550134"
        # The callback holds the seat while it rings: the newer caller still waits.
        assert act(client, "c", "beat")["action"] in ("say", "wait")
        assert board(client)["seats"]["inUse"] == 1
        # The agent the dialer sent joins with the callback and gets the seat at once.
        answer = join(
            client, "job-2", room="queue-callback-1", callback_id=booked["callback_id"]
        )
        assert answer == {"action": "seat"}
        assert board(client)["callbacks"] == []


def test_a_callback_nobody_answers_is_tried_again_then_dropped(tmp_path):
    dialer = Dialer(fail=5)
    with app_for(
        tmp_path, seats=1, offer_callback_after=0, dialer=dialer,
        callback_retry_after=1.5,
    ) as client:  # fmt: skip
        join(client, "a")
        join(client, "b", number="+14165550134")
        act(client, "b", "callback", accepted=True)
        act(client, "b", "left")  # off the line: it may ring
        act(client, "a", "left")
        until(lambda: len(dialer.rang) == 2)
        until(lambda: board(client)["callbacks"] == [])
        time.sleep(0.1)
        assert len(dialer.rang) == 2
        assert (
            dialer.at[1] - dialer.at[0] >= 1.5
        )  # a busy line is not rung straight back
        assert board(client)["seats"]["inUse"] == 0


def test_callback_tries_1_rings_once_and_gives_up(tmp_path):
    dialer = Dialer(fail=5)
    with app_for(
        tmp_path, seats=1, offer_callback_after=0, dialer=dialer, callback_tries=1
    ) as client:
        join(client, "a")
        join(client, "b", number="+14165550134")
        act(client, "b", "callback", accepted=True)
        act(client, "b", "left")  # off the line: it may ring
        act(client, "a", "left")
        until(lambda: board(client)["callbacks"] == [])
        time.sleep(0.3)
        assert len(dialer.rang) == 1


def test_a_callback_rings_at_least_once():
    with pytest.raises(ValueError, match="at least once"):
        Queue("q", seats=1, dialer=None, callback_tries=0)


def test_seats_change_while_it_runs(tmp_path):
    with app_for(tmp_path, seats=0) as client:
        join(client, "a")
        changed = client.patch(
            "/queue-api/queue/rules", json={"seats": 1}, headers=AUTH
        )
        assert changed.json()["seats"] == 1
        assert act(client, "a", "beat") == {"action": "seat"}


def post_event(client: TestClient, payload: dict[str, Any], secret: str = SECRET):
    body = json.dumps(payload).encode()
    headers = {"X-Shipvoice-Signature": signature(body, secret)}
    return client.post("/queue-api/events", content=body, headers=headers)


def test_a_call_handed_to_a_person_moves_to_them_and_leaves(tmp_path):
    with app_for(tmp_path, seats=1) as client:
        call = {
            "call_id": "pro-1",
            "room": "room-a",
            "caller": {"number": "+14165550134"},
        }
        assert (
            post_event(
                client, {"event": "call.ringing", "person": "Kai", **call}
            ).status_code
            == 204
        )
        assert board(client)["people"][0]["status"] == "ringing"
        post_event(client, {"event": "call.with_person", "person": "Kai", **call})
        shown = board(client)
        assert shown["active"][0]["with"] == {"personId": "Kai"}
        assert shown["people"][0]["status"] == "on_call"
        post_event(client, {"event": "call.ended", "call_id": "pro-1"})
        assert board(client)["people"] == []


def test_events_need_the_right_signature_and_a_person(tmp_path, monkeypatch):
    with app_for(tmp_path, seats=1) as client:
        ringing = {"event": "call.ringing", "call_id": "a", "person": "Kai"}
        assert post_event(client, ringing, secret="wrong").status_code == 401
        assert post_event(client, {**ringing, "person": ""}).status_code == 422
        assert (
            post_event(client, {**ringing, "event": "call.barge_in"}).status_code == 422
        )
        too_big = client.post("/queue-api/events", content=b"x" * 70_000)
        assert too_big.status_code == 413
        monkeypatch.delenv("SHIPVOICE_QUEUE_WEBHOOK_SECRET")
        assert post_event(client, ringing).status_code == 503


def test_a_room_livekit_closed_frees_its_seat(tmp_path):
    with app_for(tmp_path, seats=1) as client:
        join(client, "a", room="room-a")
        join(client, "b", room="room-b")
        body = json.dumps({"event": "room_finished", "room": {"name": "room-a"}})
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        signed = api.AccessToken(KEY, KEY_SECRET).with_sha256(digest).to_jwt()
        forged = api.AccessToken(KEY, "x" * 40).with_sha256(digest).to_jwt()
        url = "/queue-api/livekit"
        refused = client.post(url, content=body, headers={"Authorization": forged})
        assert refused.status_code == 401
        taken = client.post(url, content=body, headers={"Authorization": signed})
        assert taken.status_code == 204
        assert act(client, "b", "beat") == {"action": "seat"}
        assert act(client, "a", "beat")["reason"] == "room_finished"


def test_settings_never_show_a_secret(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "SHIPVOICE_QUEUE_WEBHOOK_URL", "https://u:p@hooks.example.com/k3y?token=t0k"
    )
    with app_for(tmp_path, seats=1, max_waiting=5) as client:
        settings = board(client)["settings"]
        assert settings["webhookHost"] == "hooks.example.com"
        assert settings["maxWaiting"] == 5 and settings["secretSet"] is True
        assert "k3y" not in json.dumps(settings) and SECRET not in json.dumps(settings)


def test_only_pages_you_name_or_run_here_may_read(tmp_path):
    queue = Queue("q", seats=1, db=f"sqlite:///{tmp_path / 'q.db'}", dialer=None)
    app = make_app(queue, token="", origins=["https://console.example.com"])
    with TestClient(app, base_url="http://localhost") as client:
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


def test_serve_refuses_what_would_go_wrong(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_QUEUE_TOKEN", raising=False)
    monkeypatch.delenv("SHIPVOICE_QUEUE_DB", raising=False)
    said = serve("q", 1, host="0.0.0.0", port=1, origins=[])
    assert "SHIPVOICE_QUEUE_TOKEN" in said
    said = serve("q", 1, host="127.0.0.1", port=1, origins=[], workers=2)
    assert "Postgres" in said


async def test_the_router_lifespan_runs_inside_the_apps_own(tmp_path):
    ran: list[str] = []

    import contextlib

    @contextlib.asynccontextmanager
    async def mine(_: FastAPI):
        ran.append("app up")
        yield
        ran.append("app down")

    queue = Queue("q", seats=1, db=f"sqlite:///{tmp_path / 'q.db'}", dialer=None)
    app = FastAPI(lifespan=mine)
    app.include_router(queue.router(token=""))
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/queue").json()["seats"] == {"inUse": 0, "max": 1}
    assert ran == ["app up", "app down"]
    await asyncio.sleep(0)


HOURS = {
    "timezone": "America/Toronto",
    "weekly": {d: [["09:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri")},
    "closed": ["2026-12-25"],
}


def test_hours_change_while_it_runs_and_the_page_shows_them(tmp_path):
    with app_for(tmp_path, seats=1) as client:
        assert board(client)["hours"] is None
        changed = client.patch(
            "/queue-api/queue/rules",
            json={"hours": HOURS, "blocked_numbers": ["+18253603702", "+1900*"]},
            headers=AUTH,
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["hours"] == HOURS
        assert changed.json()["blockedNumbers"] == ["+18253603702", "+1900*"]
        shown = board(client)["hours"]
        assert shown["timeZone"] == "America/Toronto"
        assert shown["nextChange"] is not None
        assert shown["today"] in ([], [{"opens": "09:00", "closes": "17:00"}])
        off = client.patch("/queue-api/queue/rules", json={"hours": None}, headers=AUTH)
        assert off.json()["hours"] is None and board(client)["hours"] is None


def test_bad_hours_and_numbers_are_refused_with_the_reason(tmp_path):
    with app_for(tmp_path, seats=1) as client:
        bad = {**HOURS, "weekly": {"mon": [["17:00", "09:00"]]}}
        refused = client.patch(
            "/queue-api/queue/rules", json={"hours": bad}, headers=AUTH
        )
        assert refused.status_code == 422 and "before" in refused.text
        refused = client.patch(
            "/queue-api/queue/rules", json={"blocked_numbers": ["900*"]}, headers=AUTH
        )
        assert refused.status_code == 422 and "prefix" in refused.text


def test_closed_a_caller_is_offered_a_callback_that_rings_at_opening(tmp_path):
    dialer = Dialer()
    soon = opens_soon().json()
    with app_for(tmp_path, seats=1, offer_callback_after=60, dialer=dialer) as client:
        client.patch("/queue-api/queue/rules", json={"hours": soon}, headers=AUTH)
        assert board(client)["hours"]["open"] is False
        offer = join(client, "a", number="+14165550134")
        assert offer["action"] == "offer_callback" and offer["reason"] == "closed"
        assert act(client, "a", "callback", accepted=True)["booked"] is True
        act(client, "a", "left")  # off the line: it may ring
        time.sleep(0.2)
        assert dialer.rang == []  # closed: it waits
        client.patch("/queue-api/queue/rules", json={"hours": None}, headers=AUTH)
        until(lambda: dialer.rang)
        assert dialer.rang[0].call.number == "+14165550134"


def test_the_caller_keys_in_the_number_the_callback_rings(tmp_path):
    dialer = Dialer()
    with app_for(
        tmp_path, seats=0, offer_callback_after=0, dialer=dialer,
        blocked_numbers=["+18253603702"],
    ) as client:  # fmt: skip
        join(client, "a", number="+14165550134")
        refused = act(client, "a", "callback", accepted=True, number="8253603702")
        assert refused == {"booked": False, "callback_id": None, "reason": "blocked"}
        bad = act(client, "a", "callback", accepted=True, number="12")
        assert bad["reason"] == "invalid"
        made = act(client, "a", "callback", accepted=True, number="(647) 555-0199")
        assert made["booked"] is True
        (waiting,) = board(client)["callbacks"]
        assert waiting["number"] == "+16475550199"


def test_a_slow_webhook_receiver_never_holds_up_a_callback(tmp_path, monkeypatch):
    from shipvoice.queue import _webhooks

    async def slow(self) -> None:
        await asyncio.sleep(5)  # a receiver that takes its time

    monkeypatch.setattr(_webhooks.Sender, "send", slow)
    dialer = Dialer()
    with app_for(tmp_path, seats=1, offer_callback_after=0, dialer=dialer) as client:
        join(client, "a")
        join(client, "b", number="+14165550110")
        act(client, "b", "callback", accepted=True)
        act(client, "b", "left")  # off the line: it may ring
        act(client, "a", "left")
        until(lambda: dialer.rang, s=1.5)


def test_patch_can_turn_the_callback_offer_on(tmp_path):
    dialer = Dialer()
    with app_for(tmp_path, seats=0, offer_callback_after=None, dialer=dialer) as client:
        assert join(client, "a", number="+14165550111")["action"] != "offer_callback"
        client.patch(
            "/queue-api/queue/rules", json={"offer_callback_after": 0}, headers=AUTH
        )
        assert act(client, "a", "beat")["action"] == "offer_callback"


def test_patch_refuses_null_where_a_value_is_needed(tmp_path):
    with app_for(tmp_path, seats=1) as client:
        for body in (
            {"seats": None},
            {"announce_every": None},
            {"callback_countries": ["x"]},
        ):
            answer = client.patch("/queue-api/queue/rules", json=body, headers=AUTH)
            assert answer.status_code == 422, (body, answer.text)


def test_a_database_that_is_down_does_not_hold_up_the_app(monkeypatch):
    monkeypatch.setattr(_server, "OPEN_WAIT_S", 0.2)
    queue = Queue(
        "front-desk", seats=1, dialer=None, db="postgresql://nobody@127.0.0.1:1/none"
    )
    app = FastAPI()

    @app.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(queue.router(), prefix="/queue-api")
    started = time.monotonic()
    with TestClient(app, base_url="http://localhost") as client:
        assert time.monotonic() - started < 2
        assert client.get("/ping").json() == {"ok": True}
        assert client.get("/queue-api/queue", headers=AUTH).status_code == 503


def test_the_router_in_an_app_with_its_own_lifespan(tmp_path):
    import contextlib

    ran: list[str] = []

    @contextlib.asynccontextmanager
    async def own(_: FastAPI):
        ran.append("start")
        yield
        ran.append("stop")

    queue = Queue(
        "front-desk", seats=1, dialer=None, db=f"sqlite:///{tmp_path / 'q.db'}"
    )
    app = FastAPI(lifespan=own)
    app.include_router(queue.router(), prefix="/queue-api")
    with TestClient(app, base_url="http://localhost") as client:
        assert join(client, "a") == {"action": "seat"}
        assert board(client)["seats"] == {"inUse": 1, "max": 1}
    assert ran == ["start", "stop"]
