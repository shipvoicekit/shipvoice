"""Transfer, hang-up, keypad digits out and calling out on Daily phone calls.

The agent code is LiveKit's own: ``ctx.transfer_sip_participant``, ``ctx.delete_room``,
``ctx.api.sip.create_sip_participant`` with the number from ``ctx.job.metadata``. A fake
Twilio REST API records what the line asks of it; the fake Daily client records SIP REFERs
and digits sent.
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from livekit import api, rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext

from shipvoice.anysfu._core.runner import CallRunner
from shipvoice.anysfu.transports.daily.phone import (
    DIAL_PATH,
    REFER_PATH,
    TRANSFER_DONE_PATH,
    VOICE_PATH,
    PhoneConfig,
    PhoneLine,
    refer_target,
    transfer_target,
    transfer_twiml,
)
from tests.anysfu.test_daily import FakeClient, wait_for
from tests.anysfu.test_daily_phone import (  # noqa: F401
    PUBLIC,
    TOKEN,
    PhoneREST,
    client_for,
    fake_sdk,
)

OUR_NUMBER = "+18005550000"


class FakeTwilio:
    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.updated: list[tuple[str, dict[str, str]]] = []

    async def create_call(self, **kw: Any) -> str:
        self.created.append(kw)
        return f"CAout{len(self.created):012d}"

    async def update_call(self, sid: str, *, twiml: str = "", status: str = "") -> None:
        self.updated.append((sid, {"twiml": twiml, "status": status}))

    async def aclose(self) -> None:
        pass


class Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.ctx: dict[str, tuple[JobContext, asyncio.AbstractEventLoop]] = {}
        self.dialed: dict[str, Any] = {}


def agent_server(jobs: Jobs) -> AgentServer:
    server = AgentServer()

    @server.rtc_session()
    async def entrypoint(ctx: JobContext):
        session = AgentSession()
        await session.start(agent=Agent(instructions="test"), room=ctx.room)
        await ctx.connect()
        meta = json.loads(ctx.job.metadata or "{}")
        if meta.get("phone_number"):
            # LiveKit's outbound example, unchanged
            info = await ctx.api.sip.create_sip_participant(
                api.CreateSIPParticipantRequest(
                    room_name=ctx.room.name,
                    sip_trunk_id="ST_unused",
                    sip_call_to=meta["phone_number"],
                    participant_identity="callee",
                    wait_until_answered=True,
                )
            )
            p = await ctx.wait_for_participant(identity="callee")
            with jobs.lock:
                jobs.dialed[ctx.job.room.name] = (info, p, meta)
        with jobs.lock:
            jobs.ctx[ctx.job.room.name] = (ctx, asyncio.get_running_loop())

    return server


async def on_job(jobs: Jobs, fn) -> Any:
    """Run ``fn(ctx)`` (a coroutine function) on the one job's loop."""
    await wait_for(lambda: jobs.ctx)
    ((ctx, loop),) = jobs.ctx.values()

    async def run() -> Any:
        return await fn(ctx)

    return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(run(), loop))


@pytest.fixture
def daily_calls(monkeypatch):
    """The fake Daily client's telephony calls: SIP REFER and DTMF out."""
    log: dict[str, Any] = {"refer": [], "dtmf": [], "refer_error": None}

    def sip_refer(self, settings, completion=None):
        log["refer"].append(settings)
        self.later(completion, log["refer_error"])

    def send_dtmf(self, settings, completion=None):
        log["dtmf"].append(settings)
        self.later(completion, None)

    monkeypatch.setattr(FakeClient, "sip_refer", sip_refer, raising=False)
    monkeypatch.setattr(FakeClient, "send_dtmf", send_dtmf, raising=False)
    return log


@pytest.fixture
async def line(fake_sdk, daily_calls):  # noqa: F811
    jobs = Jobs()
    rest = PhoneREST()
    twilio = FakeTwilio()
    runner = CallRunner(agent_server(jobs))
    await runner.start()
    config = PhoneConfig(TOKEN, twilio_phone_number=OUR_NUMBER)
    pl = PhoneLine(
        runner=runner,
        rest=rest,
        config=config,
        public_url=PUBLIC,
        no_show_s=30.0,
        twilio=twilio,  # type: ignore[arg-type]
    )
    app = web.Application()
    app.add_routes(pl.routes())
    client = TestClient(TestServer(app))
    await client.start_server()
    pl.test = (client, jobs, rest, twilio, fake_sdk, daily_calls)  # type: ignore[attr-defined]
    yield pl
    await pl.aclose()
    await client.close()
    await runner.aclose()


async def inbound_call(line: PhoneLine) -> FakeClient:
    client, jobs, *_ = line.test  # type: ignore[attr-defined]
    params = {"CallSid": "CAin0000000001", "From": "+15550001111", "To": OUR_NUMBER}
    resp = await client.post(f"{VOICE_PATH}/{TOKEN}", data=params)
    xml = await resp.text()
    assert f'referUrl="{PUBLIC}{REFER_PATH}/{TOKEN}"' in xml
    daily = client_for(line.test[4], "r1")  # type: ignore[attr-defined]
    daily.person_joins("pstn-1")
    await wait_for(lambda: jobs.ctx)
    return daily


# -- pure helpers --------------------------------------------------------------------------


def test_transfer_targets():
    assert transfer_target("tel:+15551234567") == "+15551234567"
    assert transfer_target("sip:desk@pbx.example.com") == "sip:desk@pbx.example.com"
    with pytest.raises(ValueError):
        transfer_target("5551234567")
    assert "<Number>+15551234567</Number>" in transfer_twiml("+15551234567")
    assert "<Sip>sip:desk@pbx.example.com</Sip>" in transfer_twiml(
        "sip:desk@pbx.example.com"
    )
    assert (
        refer_target("<sip:+15551234567@agent.example.com;transport=udp>")
        == "+15551234567"
    )
    assert refer_target("<sip:desk@pbx.example.com>") == "sip:desk@pbx.example.com"


# -- transfer ------------------------------------------------------------------------------


async def test_transfer_sends_a_sip_refer_and_twilio_dials_the_target(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    await inbound_call(line)

    async def transfer(ctx: JobContext) -> None:
        caller = next(iter(ctx.room.remote_participants.values()))
        await ctx.transfer_sip_participant(caller, "tel:+15559990000")

    await on_job(jobs, transfer)
    assert calls["refer"] == [
        {"sessionId": "pstn-1", "toEndPoint": "sip:+15559990000@agent.example.com"}
    ]
    # Twilio got the REFER and asks the referUrl what to do
    resp = await client.post(
        f"{REFER_PATH}/{TOKEN}",
        data={
            "CallSid": "CAin0000000001",
            "ReferTransferTarget": "<sip:+15559990000@agent.example.com>",
        },
    )
    xml = await resp.text()
    assert f'<Dial action="{PUBLIC}{TRANSFER_DONE_PATH}/{TOKEN}">' in xml
    assert "<Number>+15559990000</Number>" in xml
    assert twilio.updated == []

    # the target doesn't pick up: the caller is told, then the call ends
    for status, said in (("no-answer", True), ("busy", True), ("completed", False)):
        resp = await client.post(
            f"{TRANSFER_DONE_PATH}/{TOKEN}",
            data={"CallSid": "CAin0000000001", "DialCallStatus": status},
        )
        xml = await resp.text()
        assert ("didn't answer" in xml) is said and "<Hangup/>" in xml


async def test_transfer_through_ctx_api_sip(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    await inbound_call(line)

    async def transfer(ctx: JobContext) -> None:
        await ctx.api.sip.transfer_sip_participant(
            api.TransferSIPParticipantRequest(
                room_name=ctx.room.name,
                participant_identity="sip_+15550001111",
                transfer_to="sip:desk@pbx.example.com",
            )
        )

    await on_job(jobs, transfer)
    assert calls["refer"][0]["toEndPoint"] == "sip:desk@pbx.example.com"


async def test_a_failed_refer_moves_the_call_with_twilio_rest(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    calls["refer_error"] = "refer not allowed"
    await inbound_call(line)

    async def transfer(ctx: JobContext) -> None:
        await ctx.transfer_sip_participant("sip_+15550001111", "+15559990000")

    await on_job(jobs, transfer)
    ((sid, upd),) = twilio.updated
    assert sid == "CAin0000000001" and "<Number>+15559990000</Number>" in upd["twiml"]
    await wait_for(lambda: rest.deleted == ["r1"])  # the agent is off the call


async def test_transfers_outside_the_allow_list_are_refused(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    line.config.allow = ("+1",)
    await inbound_call(line)

    async def transfer(ctx: JobContext) -> None:
        await ctx.transfer_sip_participant("sip_+15550001111", "+445551234567")

    with pytest.raises(api.TwirpError, match="DAILY_PHONE_ALLOW"):
        await on_job(jobs, transfer)

    # a SIP address needs its own place in the list
    async def to_sip(ctx: JobContext) -> None:
        await ctx.transfer_sip_participant(
            "sip_+15550001111", "sip:desk@pbx.example.com"
        )

    with pytest.raises(api.TwirpError, match="DAILY_PHONE_ALLOW"):
        await on_job(jobs, to_sip)
    assert calls["refer"] == []
    for target in ("<sip:+445551234567@h>", "<sip:desk@pbx.example.com>"):
        resp = await client.post(
            f"{REFER_PATH}/{TOKEN}",
            data={"CallSid": "x", "ReferTransferTarget": target},
        )
        assert "<Hangup/>" in await resp.text()


# -- hang up and digits ---------------------------------------------------------------------


async def test_delete_room_hangs_up(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    daily = await inbound_call(line)
    await on_job(jobs, lambda ctx: ctx.delete_room())
    await wait_for(lambda: rest.deleted == ["r1"])
    assert twilio.updated == [("CAin0000000001", {"twiml": "", "status": "completed"})]
    assert daily.released and not line.calls


async def test_publish_dtmf_plays_digits_to_the_caller(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    await inbound_call(line)
    await on_job(
        jobs, lambda ctx: ctx.room.local_participant.publish_dtmf(code=1, digit="1")
    )
    assert calls["dtmf"] == [{"sessionId": "pstn-1", "tones": "1"}]


async def test_an_inbound_call_cannot_add_another_phone_participant(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    await inbound_call(line)

    async def add(ctx: JobContext) -> None:
        await ctx.add_sip_participant(
            call_to="+15557770000", trunk_id="ST_x", participant_identity="third"
        )

    with pytest.raises(api.TwirpError, match="one phone participant"):
        await on_job(jobs, add)


# -- calling out ---------------------------------------------------------------------------


async def test_dial_rings_the_number_and_the_job_gets_the_answered_call(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    resp = await client.post(
        f"{DIAL_PATH}/{TOKEN}", json={"phone_number": "+15552223333"}
    )
    assert resp.status == 200
    out = await resp.json()
    assert out == {"call_sid": "CAout000000000001", "room": "r1", "to": "+15552223333"}
    ((created,),) = [twilio.created]
    assert created["to"] == "+15552223333" and created["from_"] == OUR_NUMBER
    assert created["url"].startswith(f"{PUBLIC}{VOICE_PATH}/{TOKEN}?dial=")
    assert rest.rooms == [("r1", "Phone +15552223333")]

    # they answer: Twilio fetches the URL and gets the room that is already waiting
    path = created["url"][len(PUBLIC) :]
    answered = {
        "CallSid": "CAout000000000001",
        "From": OUR_NUMBER,
        "To": "+15552223333",
        "Direction": "outbound-api",
    }
    xml = await (await client.post(path, data=answered)).text()
    assert "sip:r1.0@x.sip" in xml and len(rest.rooms) == 1

    client_for(sdk, "r1").person_joins("pstn-out")
    await wait_for(lambda: jobs.dialed)
    ((info, p, meta),) = jobs.dialed.values()
    assert meta == {"phone_number": "+15552223333"}
    assert (
        info.participant_identity == "callee"
        and info.sip_call_id == "CAout000000000001"
    )
    assert p.identity == "callee" and p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
    assert p.attributes["sip.phoneNumber"] == "+15552223333"
    assert p.attributes["sip.trunkPhoneNumber"] == OUR_NUMBER


async def test_dial_checks_the_number(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    resp = await client.post(
        f"{DIAL_PATH}/{TOKEN}", json={"phone_number": "5552223333"}
    )
    assert resp.status == 400
    line.config.allow = ("+1",)
    resp = await client.post(
        f"{DIAL_PATH}/{TOKEN}", json={"phone_number": "+445552223333"}
    )
    assert resp.status == 403
    resp = await client.post(f"{DIAL_PATH}/nope", json={"phone_number": "+15552223333"})
    assert resp.status == 404
    assert twilio.created == [] and rest.rooms == []


async def test_dial_needs_twilio(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    line.twilio = None
    resp = await client.post(
        f"{DIAL_PATH}/{TOKEN}", json={"phone_number": "+15552223333"}
    )
    assert resp.status == 400 and "TWILIO_ACCOUNT_SID" in (await resp.json())["error"]


async def test_an_unanswered_call_frees_its_room(line):
    client, jobs, rest, twilio, sdk, calls = line.test
    line.no_show_s = 0.2
    import shipvoice.anysfu.transports.daily.phone as ph

    ph.RING_S, ring = 0, ph.RING_S
    try:
        await client.post(f"{DIAL_PATH}/{TOKEN}", json={"phone_number": "+15552223333"})
        await wait_for(lambda: rest.deleted == ["r1"], timeout=5)
        assert not line.dialing and not line.calls
    finally:
        ph.RING_S = ring


def test_config_from_env():
    env = {
        "DAILY_PHONE_TOKEN": "t",
        "TWILIO_ACCOUNT_SID": "AC1",
        "TWILIO_AUTH_TOKEN": "a",
        "TWILIO_PHONE_NUMBER": OUR_NUMBER,
        "DAILY_PHONE_ALLOW": "+1, +44",
        "DAILY_PHONE_MAX_CALL_S": "600",
    }
    c = PhoneConfig.from_env(env)
    assert c is not None and c.allow == ("+1", "+44") and c.max_call_s == 600
    assert c.twilio_rest() is not None
    assert c.allows("+15551234567") and not c.allows("+61255512345")
    assert PhoneConfig.from_env({"DAILY_PHONE_TOKEN": "t"}).twilio_rest() is None
