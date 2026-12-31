"""Calling out on the Cloudflare transport, agent first, against a fake Twilio and a fake
Cloudflare: Twilio calls the SIP address with ``destination=out-<dial id>``, the webhook
answers it, that leg's TwiML dials the customer, and the agent starts when Twilio says the
customer answered. Every Twilio request is signed; tests sign them as Twilio would."""

import asyncio
import json
import re
import threading

import pytest
from aiohttp.test_utils import TestClient, TestServer
from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext

from shipvoice.anysfu.transports import cloudflare
from shipvoice.anysfu.transports.cloudflare import phone as phone_mod
from shipvoice.anysfu.transports.cloudflare.phone import (
    DialConfig,
    DialControl,
    caller_from_state,
    phone_setup,
    twilio_from_env,
    twilio_leg,
)
from shipvoice.anysfu.transports.cloudflare.server import _dial
from shipvoice.anysfu.transports.daily.twilio import twilio_signature
from tests.anysfu.test_cloudflare_phone import (
    CONFIG_OBJ,
    PUBLIC,
    FakeCloudflare,
    SetupApi,
    end_job,
    send_event,
    wait_for,
)

CUSTOMER = "+15550100001"
OTHER = "+15550100002"
OURS = "+15550100009"
AUTH_TOKEN = "twilio-auth-token"
TOKEN = "tok-123"  # CONFIG_OBJ's TwiML token
SIP = "sip:u1@sip.rtc.live.cloudflare.com"


class FakeTwilio:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.updates: list[tuple[str, str, str]] = []
        self.fail: Exception | None = None

    async def create_call(self, **kw) -> str:
        if self.fail is not None:
            raise self.fail
        self.calls.append(kw)
        return f"CA{len(self.calls)}"

    async def update_call(self, sid: str, *, twiml: str = "", status: str = "") -> None:
        self.updates.append((sid, twiml, status))

    async def aclose(self) -> None:
        pass


class Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.ctx: dict = {}
        self.callers: dict[str, dict] = {}
        self.metadata: dict[str, str] = {}
        self.shutdowns = 0


def make_config(**kw) -> DialConfig:
    return DialConfig(account_sid="AC0", auth_token=AUTH_TOKEN, from_number=OURS, **kw)


async def start(dial_config: DialConfig, box_url: str | None = None):
    jobs = Jobs()
    server = AgentServer()

    @server.rtc_session()
    async def entrypoint(ctx: JobContext):
        async def on_shutdown(reason: str) -> None:
            with jobs.lock:
                jobs.shutdowns += 1

        ctx.add_shutdown_callback(on_shutdown)
        session = AgentSession()
        await session.start(agent=Agent(instructions="test"), room=ctx.room)
        await ctx.connect()
        p = await ctx.wait_for_participant(
            kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP
        )
        with jobs.lock:
            jobs.callers[ctx.job.room.name] = {
                "identity": p.identity,
                "attributes": dict(p.attributes),
            }
            jobs.metadata[ctx.job.room.name] = ctx.job.metadata
            jobs.ctx[ctx.job.room.name] = (asyncio.get_running_loop(), ctx)

    cf = FakeCloudflare()
    cf._pending = []
    tw = FakeTwilio()
    app = cloudflare.create_app(
        server,
        app_id="app-1",
        public_url=PUBLIC,
        box_url=box_url,
        sfu=cf,
        phone=CONFIG_OBJ,
        playground=False,
        dial=dial_config,
        twilio=tw,
    )
    client = TestClient(TestServer(app))
    await client.start_server()
    cf.base = str(client.make_url("")).rstrip("/").replace("http://", "ws://")
    return client, cf, tw, jobs


@pytest.fixture
async def env():
    client, cf, tw, jobs = await start(make_config(allow=("+1555",)))
    yield client, cf, tw, jobs
    await client.close()
    await cf.http.close()


def line(client):
    from shipvoice.anysfu.transports.cloudflare.server import _STATE

    return client.server.app[_STATE].phone


def capacity(client):
    from shipvoice.anysfu._core.serve import CAPACITY

    return client.server.app[CAPACITY]


# -- Twilio, signed ----------------------------------------------------------------------------


async def twilio_post(client, path: str, form: dict, sign: bool = True, key=AUTH_TOKEN):
    headers = {"X-Twilio-Signature": twilio_signature(PUBLIC + path, form, key)}
    return await client.post(path, data=form, headers=headers if sign else {})


async def dial(client, cf, number=CUSTOMER, call_id="call-9", metadata=None):
    cf._pending.append(call_id)  # the fake SFU names the agent's track after the call
    body: dict = {"phone_number": number}
    if metadata is not None:
        body["metadata"] = metadata
    r = await client.post(f"/sip/dial/{TOKEN}", json=body)
    return r.status, (await r.json() if r.content_type == "application/json" else {})


async def bridged(client, dial_id: str, sid="CA1", **kw) -> str:
    """Twilio: Cloudflare answered the leg to the SIP address, what now?"""
    r = await twilio_post(
        client,
        f"/sip/twiml/{TOKEN}?dial={dial_id}&step=bridged",
        {"CallSid": sid, "CallStatus": "in-progress"},
        **kw,
    )
    assert r.status == 200
    return await r.text()


async def customer(client, dial_id: str, value: str, sid="CA-cust", parent="CA1", **kw):
    """Twilio: a status callback of the customer's <Dial> leg."""
    return await twilio_post(
        client,
        f"/sip/status/{TOKEN}?dial={dial_id}&leg=customer",
        {"CallStatus": value, "CallSid": sid, "ParentCallSid": parent},
        **kw,
    )


async def result(client, dial_id: str, value: str) -> str:
    """Twilio: the <Dial> to the customer ended (its action)."""
    r = await twilio_post(
        client,
        f"/sip/twiml/{TOKEN}?dial={dial_id}&step=result",
        {"CallSid": "CA1", "DialCallStatus": value, "DialCallSid": "CA-cust"},
    )
    assert r.status == 200
    return await r.text()


async def bridge_status(client, dial_id: str, value: str, sid="CA1"):
    return await twilio_post(
        client,
        f"/sip/status/{TOKEN}?dial={dial_id}&leg=bridge",
        {"CallStatus": value, "CallSid": sid},
    )


async def egress_marked(client, dial_id: str) -> None:
    """The fake SFU logs egress before the server marks it: wait for the mark too."""
    await wait_for(
        lambda: (d := line(client).dials.get(dial_id)) is None or "egress" in d.t.marks
    )


async def bridge(client, cf):
    """Dial, and let Cloudflare answer the SIP leg; the customer is not rung yet."""
    code, body = await dial(client, cf)
    assert code == 200, body
    dial_id = body["dial"]
    await send_event(
        client, cf, "sip.incoming_call", "call-9", destination=f"out-{dial_id}"
    )
    await wait_for(lambda: any(e[0] == "egress" for e in cf.log))
    await egress_marked(client, dial_id)
    return dial_id


async def talking(client, cf, jobs):
    dial_id = await bridge(client, cf)
    await bridged(client, dial_id)
    assert (await customer(client, dial_id, "in-progress")).status == 204
    await wait_for(lambda: len(jobs.callers) == 1)
    return dial_id


async def gone(client):
    await wait_for(lambda: not line(client).dials and capacity(client).active == 0)


# -- configuration ---------------------------------------------------------------------------


def test_config_reads_daily_style_settings():
    env = {
        "TWILIO_ACCOUNT_SID": "AC0",
        "TWILIO_AUTH_TOKEN": AUTH_TOKEN,
        "TWILIO_PHONE_NUMBER": OURS,
        "CF_PHONE_ALLOW": "+1555, +44",
        "CF_PHONE_MAX_CALL_S": "600",
    }
    cfg = DialConfig.from_env(env)
    assert cfg.allow == ("+1555", "+44") and cfg.max_call_s == 600
    assert cfg.allows(CUSTOMER) and not cfg.allows("+3355501000")
    assert DialConfig.from_env({**env, "CF_PHONE_ALLOW": ""}).allows("+3355501000")


@pytest.mark.parametrize(
    "missing", ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER"]
)
def test_calling_out_needs_the_auth_token_too(missing):
    # without TWILIO_AUTH_TOKEN no Twilio request could be checked, so no calling out
    env = {
        "TWILIO_ACCOUNT_SID": "AC0",
        "TWILIO_AUTH_TOKEN": AUTH_TOKEN,
        "TWILIO_PHONE_NUMBER": OURS,
    }
    del env[missing]
    assert DialConfig.from_env(env) is None


def test_from_number_must_be_e164():
    env = {
        "TWILIO_ACCOUNT_SID": "AC0",
        "TWILIO_AUTH_TOKEN": AUTH_TOKEN,
        "TWILIO_PHONE_NUMBER": "555-0100",
    }
    assert DialConfig.from_env(env) is None


# -- the whole call --------------------------------------------------------------------------


async def test_agent_first_end_to_end(env):
    client, cf, tw, jobs = env
    code, body = await dial(client, cf, metadata={"reason": "reminder"})
    assert code == 200 and body == {
        "call_sid": "CA1",
        "dial": body["dial"],
        "to": CUSTOMER,
    }
    dial_id = body["dial"]
    assert len(dial_id) == 32  # 128 random bits

    # Twilio calls the SIP address, not the customer
    (call,) = tw.calls
    assert call["to"] == f"{SIP};transport=tls;destination=out-{dial_id}"
    assert call["from_"] == OURS
    assert call["sip_auth_username"] == "u1" and call["sip_auth_password"]
    assert call["url"] == f"{PUBLIC}/sip/twiml/{TOKEN}?dial={dial_id}&step=bridged"
    assert call["status_callback"] == (
        f"{PUBLIC}/sip/status/{TOKEN}?dial={dial_id}&leg=bridge"
    )
    assert call["timeout_s"] == phone_mod.BRIDGE_TIMEOUT_S
    assert capacity(client).active == 1

    # Cloudflare answers: accepted, both audio directions open, but no agent yet
    await send_event(
        client, cf, "sip.incoming_call", "call-9", destination=f"out-{dial_id}"
    )
    await wait_for(lambda: any(e[0] == "egress" for e in cf.log))
    await egress_marked(client, dial_id)
    assert [e[0] for e in cf.log if e[0] in ("ingest", "accept", "egress")] == [
        "ingest",
        "accept",
        "egress",
    ]
    assert jobs.callers == {}

    # the bridged leg dials the customer
    twiml = await bridged(client, dial_id)
    assert "<Number " in twiml and f">{CUSTOMER}</Number>" in twiml
    assert f'callerId="{OURS}"' in twiml and 'timeout="30"' in twiml
    assert 'timeLimit="3600"' in twiml
    assert f"dial={dial_id}&amp;leg=customer" in twiml
    assert f"dial={dial_id}&amp;step=result" in twiml

    # ringing: ringback is on the line, and still nobody listens to it
    t = line(client).dials[dial_id].t
    t.audio_input.push_pcm(b"\xd5" * 160)  # a ringback packet: dropped, no session yet
    assert t.audio_input._queue.qsize() == 0
    assert jobs.callers == {}

    # picked up: now the agent runs, with the customer as the SIP participant, as on Daily
    assert (await customer(client, dial_id, "in-progress")).status == 204
    await wait_for(lambda: len(jobs.callers) == 1)
    (caller,) = jobs.callers.values()
    assert caller["identity"] == f"sip_{CUSTOMER}"
    assert caller["attributes"]["sip.phoneNumber"] == CUSTOMER
    assert caller["attributes"]["sip.trunkPhoneNumber"] == OURS
    assert json.loads(next(iter(jobs.metadata.values()))) == {
        "phone_number": CUSTOMER,
        "reason": "reminder",
    }
    d = line(client).dials[dial_id]
    assert d.state == "talking" and d.customer_sid == "CA-cust"
    # setup happened before the customer's pickup (setup_ms counts from it)
    assert all(
        t.marks[k] < t.marks["answered"] for k in ("accept", "egress", "bridged")
    )

    # the customer hangs up: the <Dial> ends, Twilio drops the SIP leg, we end Cloudflare's
    assert "<Hangup/>" in await result(client, dial_id, "completed")
    await wait_for(lambda: ("terminate", "call-9", "agent_hangup") in cf.log)
    await send_event(client, cf, "sip.call_ended", "call-9", reason="caller_bye")
    await wait_for(lambda: jobs.shutdowns == 1)
    await gone(client)


async def test_string_metadata_is_used_as_it_is(env):
    client, cf, tw, jobs = env
    await dial(client, cf, metadata="plain text")
    dial_id = next(iter(line(client).dials))
    assert line(client).dials[dial_id].metadata == "plain text"
    await bridge_status(client, dial_id, "canceled")
    await gone(client)


@pytest.mark.parametrize("final", ["no-answer", "busy", "failed", "canceled"])
async def test_customer_never_answers(env, final):
    client, cf, tw, jobs = env
    dial_id = await bridge(client, cf)
    await bridged(client, dial_id)
    await customer(client, dial_id, "ringing")
    assert "<Hangup/>" in await result(client, dial_id, final)
    await wait_for(lambda: ("terminate", "call-9", "agent_hangup") in cf.log)
    await gone(client)
    assert jobs.callers == {}  # the agent never ran, so never spoke
    assert ("CA1", "", "canceled") in tw.updates  # the leg we made is hung up


async def test_cloudflare_never_answers_the_bridge(env):
    client, cf, tw, jobs = env
    code, body = await dial(client, cf)
    assert (await bridge_status(client, body["dial"], "failed")).status == 204
    await gone(client)
    assert not any(e[0] == "accept" for e in cf.log)
    assert jobs.callers == {}


async def test_nobody_answers_in_time(env, monkeypatch):
    client, cf, tw, jobs = env
    monkeypatch.setattr(phone_mod, "ANSWER_GRACE_S", -44.9)  # 15 + 30 - 44.9 = 0.1 s
    dial_id = await bridge(client, cf)
    await bridged(client, dial_id)
    await gone(client)
    assert jobs.callers == {}
    assert ("CA1", "", "canceled") in tw.updates
    assert ("terminate", "call-9", "agent_hangup") in cf.log


async def test_cloudflare_ends_while_ringing(env):
    client, cf, tw, jobs = env
    dial_id = await bridge(client, cf)
    await bridged(client, dial_id)
    await send_event(client, cf, "sip.call_ended", "call-9", reason="sfu_error")
    await gone(client)
    assert jobs.callers == {}
    assert ("CA1", "", "canceled") in tw.updates  # stop ringing the customer


async def test_hangup_from_the_agent_ends_both_legs(env):
    client, cf, tw, jobs = env
    dial_id = await talking(client, cf, jobs)
    d = line(client).dials[dial_id]
    await DialControl(line(client), d).hangup()
    assert ("terminate", "call-9", "agent_hangup") in cf.log
    assert ("CA1", "", "completed") in tw.updates  # Twilio drops the <Dial> with it
    await wait_for(lambda: jobs.shutdowns == 1)
    await gone(client)


async def test_the_agent_ending_hangs_up_twilio_too(env):
    client, cf, tw, jobs = env
    await talking(client, cf, jobs)
    end_job(jobs, next(iter(jobs.ctx)))
    await wait_for(lambda: ("terminate", "call-9", "agent_hangup") in cf.log)
    await gone(client)
    assert ("CA1", "", "completed") in tw.updates


async def test_transfer_moves_the_customer_leg(env):
    client, cf, tw, jobs = env
    dial_id = await talking(client, cf, jobs)
    d = line(client).dials[dial_id]
    await DialControl(line(client), d).transfer(f"tel:{OTHER}")
    (upd,) = tw.updates
    assert upd[0] == "CA-cust" and f"<Number>{OTHER}</Number>" in upd[1]
    assert 'timeout="20"' in upd[1] and "step=transferred" in upd[1]
    # the customer left the <Dial>: its action hangs up the SIP leg, the agent ends
    assert "<Hangup/>" in await result(client, dial_id, "completed")
    await wait_for(lambda: ("terminate", "call-9", "agent_hangup") in cf.log)
    await send_event(client, cf, "sip.call_ended", "call-9", reason="agent_hangup")
    await wait_for(lambda: jobs.shutdowns == 1)
    await gone(client)
    assert len(tw.updates) == 1  # the customer's leg is theirs now: never hung up


async def test_transfer_follows_the_allow_list(env):
    client, cf, tw, jobs = env
    dial_id = await talking(client, cf, jobs)
    control = DialControl(line(client), line(client).dials[dial_id])
    with pytest.raises(PermissionError):
        await control.transfer("+445550100003")
    with pytest.raises(PermissionError):
        await control.transfer("sip:desk@pbx.example.com")
    with pytest.raises(ValueError):
        await control.transfer("call my boss")
    assert tw.updates == []
    await control.hangup()
    await gone(client)


async def test_no_keypad_digits(env):
    client, cf, tw, jobs = env
    dial_id = await talking(client, cf, jobs)
    control = DialControl(line(client), line(client).dials[dial_id])
    with pytest.raises(NotImplementedError):
        await control.send_dtmf("1")
    await control.hangup()
    await gone(client)


# -- review fixes: each found while reviewing the proof of concept ---------------------------


async def test_answered_twice_starts_the_agent_once(env):
    client, cf, tw, jobs = env
    dial_id = await talking(client, cf, jobs)
    assert (await customer(client, dial_id, "in-progress")).status == 204
    await asyncio.sleep(0.3)
    assert len(jobs.callers) == 1 and capacity(client).active == 1
    await DialControl(line(client), line(client).dials[dial_id]).hangup()
    await gone(client)


async def test_bridged_twice_dials_the_customer_once(env):
    client, cf, tw, jobs = env
    dial_id = await bridge(client, cf)
    assert "<Number " in await bridged(client, dial_id)
    assert "<Hangup/>" in await bridged(client, dial_id)
    await bridge_status(client, dial_id, "canceled")
    await gone(client)


async def test_a_second_webhook_for_the_same_dial_is_rejected(env):
    client, cf, tw, jobs = env
    dial_id = await bridge(client, cf)
    await send_event(
        client, cf, "sip.incoming_call", "call-10", destination=f"out-{dial_id}"
    )
    await wait_for(lambda: cf.rejected.get("call-10") == 404)
    await bridge_status(client, dial_id, "canceled")
    await gone(client)


async def test_unsigned_or_badly_signed_twilio_requests_change_nothing(env):
    client, cf, tw, jobs = env
    dial_id = await bridge(client, cf)
    # TwiML: hangs up, and the customer is not dialed
    assert "<Hangup/>" in await bridged(client, dial_id, sign=False)
    assert "<Hangup/>" in await bridged(client, dial_id, key="not-the-token")
    assert line(client).dials[dial_id].state == "taken"
    assert "<Number " in await bridged(client, dial_id)
    # status: refused, and the agent does not start
    assert (await customer(client, dial_id, "in-progress", sign=False)).status == 403
    assert (await customer(client, dial_id, "in-progress", key="x")).status == 403
    await asyncio.sleep(0.2)
    assert jobs.callers == {}
    # a final status with no signature does not end the call either
    r = await client.post(
        f"/sip/status/{TOKEN}?dial={dial_id}&leg=bridge",
        data={"CallStatus": "failed", "CallSid": "CA1"},
    )
    assert r.status == 403 and dial_id in line(client).dials
    await bridge_status(client, dial_id, "canceled")
    await gone(client)


async def test_requests_must_belong_to_the_call_we_made(env):
    client, cf, tw, jobs = env
    dial_id = await bridge(client, cf)
    # signed, but about another Twilio call: ignored
    assert "<Hangup/>" in await bridged(client, dial_id, sid="CA-other")
    await bridged(client, dial_id)
    await customer(client, dial_id, "in-progress", parent="CA-other")
    await bridge_status(client, dial_id, "failed", sid="CA-other")
    await asyncio.sleep(0.2)
    assert jobs.callers == {} and line(client).dials[dial_id].state == "calling"
    await customer(client, dial_id, "in-progress")
    await wait_for(lambda: len(jobs.callers) == 1)
    await DialControl(line(client), line(client).dials[dial_id]).hangup()
    await gone(client)


async def test_a_used_dial_id_is_dead(env):
    client, cf, tw, jobs = env
    dial_id = await talking(client, cf, jobs)
    await DialControl(line(client), line(client).dials[dial_id]).hangup()
    await gone(client)
    assert "<Hangup/>" in await bridged(client, dial_id)
    await send_event(
        client, cf, "sip.incoming_call", "call-11", destination=f"out-{dial_id}"
    )
    await wait_for(lambda: cf.rejected.get("call-11") == 404)


async def test_only_the_token_holder_can_dial(env):
    client, cf, tw, jobs = env
    for path in ("/sip/dial/wrong", "/sip/dial/"):
        r = await client.post(path, json={"phone_number": CUSTOMER})
        assert r.status == 404
    r = await client.post("/api/dial", json={"phone_number": CUSTOMER})
    assert r.status in (404, 405)
    assert tw.calls == []


@pytest.mark.parametrize(
    "number,code",
    [
        ("5550100001", 400),  # no +
        ("+1 555 010 0001", 400),  # spaces: not normalized behind the caller's back
        ("+0555010000", 400),
        ("+1555", 400),  # too short
        ("+3355501000", 403),  # not on CF_PHONE_ALLOW
    ],
)
async def test_numbers_are_checked(env, number, code):
    client, cf, tw, jobs = env
    status, body = await dial(client, cf, number=number)
    assert status == code and "error" in body
    assert tw.calls == [] and capacity(client).active == 0


async def test_dial_refused_with_many_servers():
    client, cf, tw, jobs = await start(make_config(), box_url="https://box-1.example")
    try:
        status, body = await dial(client, cf)
        assert status == 503 and "one server" in body["error"]
        assert tw.calls == []
    finally:
        await client.close()
        await cf.http.close()


async def test_twilio_error_lets_the_place_go(env):
    client, cf, tw, jobs = env
    tw.fail = RuntimeError("Twilio said no")
    status, body = await dial(client, cf)
    assert status == 502 and "Twilio said no" in body["error"]
    await gone(client)


async def test_stopping_hangs_up_every_call():
    client, cf, tw, jobs = await start(make_config())
    ringing_id = ""
    try:
        await talking(client, cf, jobs)
        cf._pending.append("call-20")
        r = await client.post(f"/sip/dial/{TOKEN}", json={"phone_number": OTHER})
        ringing_id = (await r.json())["dial"]
    finally:
        await client.close()  # stops the server
        await cf.http.close()
    assert ("CA1", "", "completed") in tw.updates  # the call in progress
    assert ("CA2", "", "canceled") in tw.updates  # the call still ringing Cloudflare
    assert ("terminate", "call-9", "agent_hangup") in cf.log
    assert ringing_id


async def test_no_numbers_in_the_new_logs(env, caplog):
    client, cf, tw, jobs = env
    caplog.set_level("INFO")
    dial_id = await talking(client, cf, jobs)
    await DialControl(line(client), line(client).dials[dial_id]).hangup()
    await gone(client)
    # the phone line's own lines (the runner's "caller sip_..." line is as for inbound)
    text = "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name == "shipvoice.anysfu.cloudflare.phone"
    )
    assert "dial " in text and CUSTOMER not in text


# -- the dial command, as on Daily -----------------------------------------------------------


def test_dial_command_needs_a_number(monkeypatch, capsys):
    monkeypatch.setenv("CF_SIP_TWIML_TOKEN", TOKEN)
    assert _dial([], 1) == 2
    assert "usage: dial +15551234567" in capsys.readouterr().out


def test_dial_command_without_a_server(monkeypatch, capsys):
    monkeypatch.setenv("CF_SIP_TWIML_TOKEN", TOKEN)
    assert _dial([CUSTOMER, "--metadata", "{}"], 1) == 1
    assert "no agent server on port 1" in capsys.readouterr().out


# -- phone-setup waits for a new address -----------------------------------------------------


async def test_phone_setup_waits_after_creating_an_address(tmp_path, monkeypatch):
    slept: list[float] = []
    existing = None

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr(phone_mod.asyncio, "sleep", fake_sleep)
    lines: list[str] = []
    await phone_setup(
        SetupApi(existing),
        env_path=tmp_path / ".env",
        public_url=PUBLIC,
        environ={},
        out=lines.append,
        settle_s=phone_mod.NEW_ADDRESS_WAIT_S,
    )
    assert slept == [90]
    assert "CF_SIP_CONFIG_ID" in (tmp_path / ".env").read_text()  # saved before waiting
    # reusing an address that exists: no wait
    environ = dict(
        line.split("=", 1) for line in (tmp_path / ".env").read_text().splitlines()
    )
    existing = {"id": "cfg-new", "sipUri": SIP, "username": "unew"}
    await phone_setup(
        SetupApi(existing),
        env_path=tmp_path / ".env",
        environ=environ,
        out=lines.append,
        settle_s=phone_mod.NEW_ADDRESS_WAIT_S,
    )
    assert slept == [90]


async def transfer_result(client, dial_id: str, value: str, sid="CA-cust", **kw) -> str:
    """Twilio: the transfer's <Dial> ended (its action, on the customer's leg)."""
    r = await twilio_post(
        client,
        f"/sip/twiml/{TOKEN}?dial={dial_id}&step=transferred",
        {"CallSid": sid, "DialCallStatus": value},
        **kw,
    )
    assert r.status == 200
    return await r.text()


async def transferred(client, cf, tw, jobs) -> str:
    dial_id = await talking(client, cf, jobs)
    await DialControl(line(client), line(client).dials[dial_id]).transfer(OTHER)
    await result(client, dial_id, "completed")
    await send_event(client, cf, "sip.call_ended", "call-9", reason="agent_hangup")
    await gone(client)
    return dial_id


@pytest.mark.parametrize("status", ["no-answer", "busy", "failed"])
async def test_transfer_nobody_answers(env, status):
    client, cf, tw, jobs = env
    dial_id = await transferred(client, cf, tw, jobs)
    body = await transfer_result(client, dial_id, status)
    assert "<Say>Sorry, nobody is available right now.</Say><Hangup/>" in body
    # once only
    assert "<Say>" not in await transfer_result(client, dial_id, status)


async def test_transfer_answered_ends_quietly(env):
    client, cf, tw, jobs = env
    dial_id = await transferred(client, cf, tw, jobs)
    body = await transfer_result(client, dial_id, "completed")
    assert "<Hangup/>" in body and "<Say>" not in body
    assert not line(client).transfers


async def test_transfer_result_must_be_signed_and_ours(env):
    client, cf, tw, jobs = env
    dial_id = await transferred(client, cf, tw, jobs)
    assert "<Say>" not in await transfer_result(client, dial_id, "busy", sign=False)
    assert "<Say>" not in await transfer_result(client, dial_id, "busy", sid="CA-other")
    assert "<Say>" not in await transfer_result(client, "0" * 32, "busy")
    # the real one still works
    assert "<Say>" in await transfer_result(client, dial_id, "busy")


async def test_outbound_calls_trim_the_first_reply(env):
    client, cf, tw, jobs = env
    await talking(client, cf, jobs)
    (d,) = line(client).dials.values()
    assert d.t.audio_output._trimming


# -- an incoming call the agent ends -----------------------------------------------------------

LEG = "CA" + "0123456789abcdef" * 2


async def incoming(client, cf, jobs, call_id="call-1") -> str:
    """A caller, through the TwiML route: what it returns is what Cloudflare is told."""
    r = await client.post(f"/sip/twiml/{TOKEN}", data={"To": OURS, "CallSid": LEG})
    destination = re.search(r"destination=([^<;]*)", await r.text()).group(1)
    assert destination == f"{OURS[1:]}.{LEG}"
    assert (
        await send_event(
            client, cf, "sip.incoming_call", call_id, destination=destination
        )
        == 204
    )
    await wait_for(lambda: len(jobs.ctx) == 1)
    return next(iter(jobs.ctx))


async def test_the_agent_hanging_up_hangs_up_the_caller_on_twilio(env):
    client, cf, tw, jobs = env
    room = await incoming(client, cf, jobs)
    end_job(jobs, room)
    await wait_for(lambda: tw.updates == [(LEG, "", "completed")])
    assert ("terminate", "call-1", "agent_hangup") in cf.log


async def test_a_caller_who_hung_up_needs_nothing_from_twilio(env):
    client, cf, tw, jobs = env
    await incoming(client, cf, jobs)
    await send_event(client, cf, "sip.call_ended")
    await wait_for(lambda: jobs.shutdowns == 1 and not line(client).calls)
    assert tw.updates == []


async def test_stopping_the_server_hangs_up_the_caller_on_twilio(env):
    client, cf, tw, jobs = env
    await incoming(client, cf, jobs)
    await line(client).aclose()
    assert tw.updates == [(LEG, "", "completed")]


def test_the_twilio_leg_in_the_destination():
    assert twilio_leg(f"15550100009.{LEG}") == LEG
    assert twilio_leg("15550100009") == twilio_leg("support.eu") == ""
    c = caller_from_state("call-1", {"destination": f"15550100009.{LEG}"})
    assert c.attributes["sip.trunkPhoneNumber"] == "+15550100009"
    assert twilio_from_env({"TWILIO_ACCOUNT_SID": "AC0"}) is None
    env = {"TWILIO_ACCOUNT_SID": "AC0", "TWILIO_AUTH_TOKEN": "t"}
    assert twilio_from_env(env) is not None
