"""Phone calls on the Daily transport, against the fake daily-python SDK from test_daily.

A fake Twilio posts to the voice URL; the fake Daily client fires ``dialin-ready`` after the
agent joins, and the test plays the caller joining, pressing keys and hanging up.
"""

from __future__ import annotations

import asyncio
import threading

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext

import shipvoice.anysfu.transports.daily.transport as tr
from shipvoice.anysfu._core.runner import CallRunner
from shipvoice.anysfu.transports.daily import Room
from shipvoice.anysfu.transports.daily.phone import (
    VOICE_PATH,
    PhoneConfig,
    PhoneLine,
    caller_from_twilio,
    dial_twiml,
    phone_setup,
    twilio_signature,
)
from tests.anysfu.test_daily import FakeClient, FakeSDK, wait_for

PUBLIC = "https://agent.example.com"
TOKEN = "tok123"


@pytest.fixture
def fake_sdk(monkeypatch):
    sdk = FakeSDK()
    monkeypatch.setattr(tr, "_sdk", sdk)
    join = FakeClient.join

    def join_and_ready(
        self, url, meeting_token=None, client_settings=None, completion=None
    ):
        join(self, url, meeting_token, client_settings, completion)
        self.later(self.events.on_dialin_ready, {"sipEndpoint": f"sip:{url}.0@x"})

    monkeypatch.setattr(FakeClient, "join", join_and_ready)
    sdk.Daily.init()
    yield sdk
    sdk.Daily.deinit()


class PhoneREST:
    def __init__(self) -> None:
        self.rooms: list[tuple[str, str | None]] = []
        self.deleted: list[str] = []

    async def create_room(
        self, *, ttl_s: int = 0, sip_dial_in: str | None = None, **_
    ) -> Room:
        name = f"r{len(self.rooms) + 1}"
        self.rooms.append((name, sip_dial_in))
        return Room(
            name=name, url=f"https://x.daily.co/{name}", sip_endpoint=f"{name}.0@x.sip"
        )

    async def meeting_token(
        self, room: str, *, user_name: str, owner: bool = False, **_
    ) -> str:
        return f"tok-{room}"

    async def delete_room(self, room: str) -> None:
        self.deleted.append(room)


class Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.callers: dict[str, rtc.RemoteParticipant] = {}
        self.digits: list[tuple[str, int, str]] = []
        self.shutdowns = 0


def agent_server(jobs: Jobs) -> AgentServer:
    server = AgentServer()

    @server.rtc_session()
    async def entrypoint(ctx: JobContext):
        async def on_shutdown(_reason: str) -> None:
            with jobs.lock:
                jobs.shutdowns += 1

        def on_dtmf(ev: rtc.SipDTMF) -> None:
            with jobs.lock:
                who = ev.participant.identity if ev.participant else ""
                jobs.digits.append((ev.digit, ev.code, who))

        ctx.add_shutdown_callback(on_shutdown)
        ctx.room.on("sip_dtmf_received", on_dtmf)
        session = AgentSession()
        await session.start(agent=Agent(instructions="test"), room=ctx.room)
        await ctx.connect()
        caller = next(iter(ctx.room.remote_participants.values()))
        with jobs.lock:
            jobs.callers[ctx.job.room.name] = caller

    return server


class Phone:
    """A PhoneLine behind a real aiohttp server, and a fake Twilio to call it."""

    def __init__(self, line: PhoneLine, client: TestClient, runner: CallRunner) -> None:
        self.line, self.client, self.runner = line, client, runner

    async def ring(self, sid: str, frm: str = "+15550001111", **headers: str):
        params = {"CallSid": sid, "From": frm, "To": "+18005550000"}
        resp = await self.client.post(
            f"{VOICE_PATH}/{TOKEN}", data=params, headers=headers
        )
        return resp.status, await resp.text()


@pytest.fixture
async def phone(fake_sdk):
    jobs = Jobs()
    rest = PhoneREST()
    runner = CallRunner(agent_server(jobs))
    await runner.start()
    line = PhoneLine(
        runner=runner,
        rest=rest,
        config=PhoneConfig(TOKEN),
        public_url=PUBLIC,
        no_show_s=30.0,
    )
    app = web.Application()
    app.add_routes(line.routes())
    client = TestClient(TestServer(app))
    await client.start_server()
    p = Phone(line, client, runner)
    p.jobs, p.rest, p.sdk = jobs, rest, fake_sdk  # type: ignore[attr-defined]
    yield p
    await line.aclose()
    await client.close()
    await runner.aclose()


def client_for(sdk: FakeSDK, room: str) -> FakeClient:
    return next(c for c in sdk.clients if c.token == f"tok-{room}")


# -- tests -------------------------------------------------------------------------------


def test_twilio_signature_matches_twilio_docs():
    params = {
        "CallSid": "CA1234567890ABCDE",
        "Caller": "+14158675309",
        "Digits": "1234",
        "From": "+14158675309",
        "To": "+18005551212",
    }
    url = "https://mycompany.com/myapp.php?foo=1&bar=2"
    assert twilio_signature(url, params, "12345") == "RSOYDt4T1cUTdK1PDd93/VVr8B8="


def test_caller_looks_like_a_livekit_sip_caller():
    c = caller_from_twilio(
        {"CallSid": "CA1", "From": "+15551234567", "To": "+18005550000"}
    )
    assert c.identity == "sip_+15551234567"
    assert c.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
    assert c.attributes["sip.phoneNumber"] == "+15551234567"
    assert c.attributes["sip.trunkPhoneNumber"] == "+18005550000"
    assert c.attributes["sip.callID"] == "CA1"


def test_dial_twiml_sends_the_call_to_the_room():
    xml = dial_twiml("room.0@me.sip-us.daily.co")
    assert '<Dial answerOnBridge="true"><Sip>sip:room.0@me.sip-us.daily.co</Sip>' in xml


async def test_a_call_gets_its_own_room_and_job(phone):
    status, xml = await phone.ring("CAaaaaaaaaaaaaaa1")
    assert status == 200 and "sip:r1.0@x.sip" in xml
    assert phone.rest.rooms == [("r1", "Phone +15550001111")]
    client = client_for(phone.sdk, "r1")

    client.person_joins("pstn-1", "Phone +15550001111")
    await wait_for(lambda: phone.jobs.callers)
    ((name, caller),) = phone.jobs.callers.items()
    assert caller.identity == "sip_+15550001111"
    assert caller.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
    assert caller.attributes["sip.phoneNumber"] == "+15550001111"
    assert caller.attributes["sip.trunkPhoneNumber"] == "+18005550000"

    client.person_leaves("pstn-1")  # the caller hangs up
    await wait_for(lambda: phone.jobs.shutdowns == 1)
    await wait_for(lambda: phone.rest.deleted == ["r1"])
    assert client.released and not phone.line.calls


async def test_keypad_digits_reach_the_job(phone):
    await phone.ring("CAbbbbbbbbbbbbbb2")
    client = client_for(phone.sdk, "r1")
    client.person_joins("pstn-1")
    await wait_for(lambda: phone.jobs.callers)
    for tone in ("1", "#"):
        client.later(
            client.events.on_dtmf_event, {"tone": tone, "method": "telephone-event"}
        )
    await wait_for(lambda: len(phone.jobs.digits) == 2)
    assert phone.jobs.digits == [
        ("1", 1, "sip_+15550001111"),
        ("#", 11, "sip_+15550001111"),
    ]


async def test_two_calls_at_once(phone):
    (s1, x1), (s2, x2) = await asyncio.gather(
        phone.ring("CAcccccccccccccc1", "+15550000001"),
        phone.ring("CAcccccccccccccc2", "+15550000002"),
    )
    assert s1 == s2 == 200
    assert {"sip:r1.0@x.sip" in x1 + x2, "sip:r2.0@x.sip" in x1 + x2} == {True}
    for room in ("r1", "r2"):
        client_for(phone.sdk, room).person_joins(f"pstn-{room}")
    await wait_for(lambda: len(phone.jobs.callers) == 2)
    numbers = {c.attributes["sip.phoneNumber"] for c in phone.jobs.callers.values()}
    assert numbers == {"+15550000001", "+15550000002"}

    client_for(phone.sdk, "r2").person_leaves("pstn-r2")
    await wait_for(lambda: phone.rest.deleted == ["r2"])
    assert phone.jobs.shutdowns == 1  # the other call goes on
    client_for(phone.sdk, "r1").person_leaves("pstn-r1")
    await wait_for(lambda: sorted(phone.rest.deleted) == ["r1", "r2"])


async def test_a_room_nobody_dials_into_is_deleted(phone):
    phone.line.no_show_s = 0.5
    await phone.ring("CAdddddddddddddd1")
    await wait_for(lambda: phone.rest.deleted == ["r1"], timeout=5)
    assert client_for(phone.sdk, "r1").released and not phone.line.calls


async def test_wrong_token_is_not_found(phone):
    resp = await phone.client.post(f"{VOICE_PATH}/nope", data={"CallSid": "CA1"})
    assert resp.status == 404 and phone.rest.rooms == []


async def test_twilio_signature_is_checked_when_the_auth_token_is_set(phone):
    phone.line.config.twilio_auth_token = "secret"
    status, _ = await phone.ring("CAeeeeeeeeeeeeee1", **{"X-Twilio-Signature": "bad"})
    assert status == 403 and phone.rest.rooms == []

    params = {
        "CallSid": "CAeeeeeeeeeeeeee2",
        "From": "+15550001111",
        "To": "+18005550000",
    }
    good = twilio_signature(f"{PUBLIC}{VOICE_PATH}/{TOKEN}", params, "secret")
    status, xml = await phone.ring("CAeeeeeeeeeeeeee2", **{"X-Twilio-Signature": good})
    assert status == 200 and "sip:r1.0@x.sip" in xml


def test_phone_setup_saves_a_token_once(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DAILY_API_KEY=k\n")
    lines: list[str] = []
    saved = phone_setup(env_path=env, environ={}, out=lines.append)
    token = saved["DAILY_PHONE_TOKEN"]
    assert f"DAILY_PHONE_TOKEN={token}" in env.read_text()
    assert "DAILY_API_KEY=k" in env.read_text()
    assert token not in "\n".join(lines)  # the token is only in the file
    again = phone_setup(
        env_path=env, environ={"DAILY_PHONE_TOKEN": token}, out=lines.append
    )
    assert again == {}


# -- capacity --------------------------------------------------------------------------------


async def test_a_full_box_answers_twilio_with_503(phone):
    phone.runner.capacity.max_calls = 0
    status, text = await phone.ring("CAfull000000000001")
    assert status == 503 and "max_calls" in text
    assert phone.rest.rooms == []  # no room made for a call we can't take


async def test_a_phone_call_holds_its_place_from_ring_to_hang_up(phone):
    cap = phone.runner.capacity
    cap.max_calls = 1
    status, _ = await phone.ring("CAhold000000000001")
    assert status == 200 and cap.active == 1 and cap.running == 0  # ringing: place held
    status, _ = await phone.ring("CAhold000000000002")
    assert status == 503  # the one place is taken
    client = client_for(phone.sdk, "r1")
    client.person_joins("pstn-1")
    await wait_for(lambda: cap.running == 1)
    assert cap.active == 1
    client.person_leaves("pstn-1")
    await wait_for(lambda: cap.running == 0 and cap.active == 0)


# -- many servers ----------------------------------------------------------------------------


async def test_twilio_asks_this_server_about_its_own_calls(phone):
    box = "https://lb.example.com/box2"
    line = PhoneLine(
        runner=phone.runner,
        rest=phone.rest,
        config=PhoneConfig(TOKEN, twilio_auth_token="secret"),
        public_url=PUBLIC,
        box_url=box,
    )
    # what Twilio calls back about a call this server holds comes here, not to any server
    assert line.refer_url.startswith(box + "/") and line.transfer_done_url.startswith(
        box + "/"
    )
    # Twilio signs the URL it called: the shared one, or this server's own
    app = web.Application()
    app.add_routes(line.routes())
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        params = {
            "CallSid": "CAffffffffffffff1",
            "From": "+15550001111",
            "To": "+18005550000",
        }
        for base in (PUBLIC, box):
            sig = twilio_signature(f"{base}{VOICE_PATH}/{TOKEN}", params, "secret")
            r = await client.post(
                f"{VOICE_PATH}/{TOKEN}",
                data=params,
                headers={"X-Twilio-Signature": sig},
            )
            assert r.status == 200
            params["CallSid"] = "CAffffffffffffff2"
        sig = twilio_signature(
            f"https://other.example{VOICE_PATH}/{TOKEN}", params, "secret"
        )
        r = await client.post(
            f"{VOICE_PATH}/{TOKEN}", data=params, headers={"X-Twilio-Signature": sig}
        )
        assert r.status == 403
    finally:
        await line.aclose()
        await client.close()
