"""Phone calls on the Cloudflare transport, against a fake Cloudflare: the signed SIP webhook,
the answer order, the caller as a SIP participant in LiveKit's own job, hang-ups on either
side, concurrent calls, G.711 decoding, the webhook sync and phone-setup."""

import asyncio
import json
import threading
import time

import aiohttp
import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer
from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext

from shipvoice.anysfu.transports import cloudflare
from shipvoice.anysfu.transports.cloudflare import CloudflareError, packet
from shipvoice.anysfu.transports.cloudflare import server as cf_server
from shipvoice.anysfu.transports.cloudflare.phone import (
    ALAW,
    ULAW,
    WEBHOOK_PATH,
    G711AudioInput,
    PhoneConfig,
    caller_from_state,
    dial_sip_twiml,
    phone_setup,
    sign,
    sip_user,
    sync_webhook,
    update_env_file,
    verify_signature,
)

PUBLIC = "https://public.example"
SECRET = "ab" * 32
APP, CONFIG = "app-1", "cfg-1"
PASSWORD = "pw-" + "z" * 20
CONFIG_OBJ = PhoneConfig(
    config_id=CONFIG,
    signing_secret=SECRET,
    sip_uri="sips:u1@sip.rtc.live.cloudflare.com",
    username="u1",
    password=PASSWORD,
    twiml_token="tok-123",
)


# -- pure functions --------------------------------------------------------------------------


def headers(
    event_id: str, body: bytes, ts: int | None = None, secret: str = SECRET
) -> dict:
    ts = int(time.time()) if ts is None else ts
    return {
        "Webhook-Id": event_id,
        "Webhook-Timestamp": str(ts),
        "Webhook-Signature": sign(event_id, ts, body, secret),
    }


def test_signature():
    body = b'{"id":"e1"}'
    assert verify_signature(headers("e1", body), body, SECRET)
    assert not verify_signature(
        headers("e1", body), body + b" ", SECRET
    )  # tampered body
    assert not verify_signature(headers("e1", body, secret="cd" * 32), body, SECRET)
    assert not verify_signature(
        headers("e1", body, ts=int(time.time()) - 301), body, SECRET
    )
    assert not verify_signature({}, body, SECRET)


def test_caller_from_state():
    assert sip_user('"Bob" <sip:+12025550123@example.com>;tag=9') == "+12025550123"
    assert sip_user("sips:anon@x") == "anon"
    assert sip_user("") == ""
    c = caller_from_state(
        "call-abcdef12",
        {"sipFrom": "sip:+12363040676@pstn.twilio.com", "destination": "18253603702"},
    )
    assert c.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
    assert c.identity == "sip_+12363040676"
    assert c.attributes == {
        "sip.callID": "call-abcdef12",
        "sip.callStatus": "active",
        "sip.phoneNumber": "+12363040676",
        "sip.trunkPhoneNumber": "+18253603702",
    }
    # sipTo is the SIP address's username, not the number dialed: no trunk number from it
    c = caller_from_state("call-1", {"sipTo": "sips:u1@sip.rtc.live.cloudflare.com"})
    assert (
        "sip.phoneNumber" not in c.attributes
        and "sip.trunkPhoneNumber" not in c.attributes
    )
    assert c.identity == "sip_call-1"


def encode(x: np.ndarray, table: np.ndarray) -> bytes:
    """Nearest G.711 code for each sample (slow, fine for a test)."""
    return (
        np.abs(table[None, :].astype(int) - x[:, None])
        .argmin(axis=1)
        .astype(np.uint8)
        .tobytes()
    )


def tone8k(seconds: float) -> np.ndarray:
    n = np.arange(int(8000 * seconds))
    return (np.sin(2 * np.pi * 440 * n / 8000) * 6000).astype(int)


@pytest.mark.parametrize("law,table", [("alaw", ALAW), ("ulaw", ULAW)])
async def test_g711_detects_law(law, table):
    inp = G711AudioInput(law="auto")
    inp.start()
    data = encode(tone8k(0.6), table)
    for i in range(0, len(data), 160):
        inp.push_pcm(data[i : i + 160], i // 160 + 1)
    assert inp.law == law
    assert inp.stats.packets == 30


def test_g711_rejects_unknown_law():
    with pytest.raises(ValueError):
        G711AudioInput(law="opus")


def test_dial_sip_twiml():
    xml = dial_sip_twiml(
        "sips:u1@sip.rtc.live.cloudflare.com", "u1", 'p<"&', "18253603702"
    )
    assert '<Sip username="u1"' in xml and "password='p&lt;\"&amp;'" in xml
    assert (
        "sip:u1@sip.rtc.live.cloudflare.com;transport=tls;destination=18253603702</Sip>"
        in xml
    )


def test_phone_config_from_env():
    assert PhoneConfig.from_env({"CF_SIP_CONFIG_ID": "x"}) is None
    cfg = PhoneConfig.from_env(
        {"CF_SIP_CONFIG_ID": "x", "CF_SIP_SIGNING_SECRET": SECRET}
    )
    assert cfg is not None and cfg.config_id == "x" and cfg.law == "auto"


# -- fake Cloudflare -------------------------------------------------------------------------


class FakeCloudflare:
    """Plays the SFU (dials the adapter sockets back, like Cloudflare) and the SIP API."""

    def __init__(self) -> None:
        self.http = aiohttp.ClientSession()
        self.base = ""
        self.log: list[tuple] = []
        self.ingest: dict[
            str, aiohttp.ClientWebSocketResponse
        ] = {}  # SIP call id -> socket
        self.egress: dict[str, aiohttp.ClientWebSocketResponse] = {}
        self.closed: list[str] = []
        self.webhook_url = "https://old.example/sip/webhook"
        self.accept_error: Exception | None = None
        self.accepted: set[str] = set()
        self.status: dict[str, str] = {}
        self.rejected: dict[str, int] = {}
        self.callers = {
            "call-1": "sip:+12363040676@pstn.twilio.com",
            "call-2": "sip:+15550000002@pstn.twilio.com",
        }

    async def _dial(self, endpoint: str) -> aiohttp.ClientWebSocketResponse:
        return await self.http.ws_connect(
            endpoint.replace("wss://public.example", self.base)
        )

    # SFU: the call id rides in the track name (agent track) or the caller session
    async def adapter_ingest(self, track_name, endpoint):
        call = self._pending.pop(0)
        self.log.append(("ingest", call, track_name))
        self.ingest[call] = await self._dial(endpoint)
        return f"ingest-{call}", f"agent-session-{call}"

    async def adapter_egress(self, session_id, track_name, endpoint):
        call = session_id.removeprefix("caller-session-")
        self.log.append(("egress", call, session_id, track_name))
        self.egress[call] = await self._dial(endpoint)
        return f"egress-{call}"

    async def close_adapters(self, ids):
        self.closed += ids
        for adapter_id in ids:
            kind, call = adapter_id.split("-", 1)
            ws = (self.ingest if kind == "ingest" else self.egress).get(call)
            if ws is not None:
                await ws.close()

    # SIP
    _pending: list[str]

    async def sip_get_config(self, config_id):
        self.log.append(("get_config", config_id))
        return {"id": config_id, "webhook": {"url": self.webhook_url}}

    async def sip_update_webhook(self, config_id, url, signing_secret):
        self.log.append(("update_webhook", config_id, url))
        self.webhook_url = url

    async def sip_call(self, call_id):
        self.log.append(("get_call", call_id))
        return {
            "callId": call_id,
            "status": self.status.get(
                call_id,
                "SIP_CALL_STATUS_CONNECTED"
                if call_id in self.accepted
                else "SIP_CALL_STATUS_PENDING",
            ),
            "sipFrom": self.callers.get(call_id, ""),
            "sipTo": "sips:u1@sip.rtc.live.cloudflare.com",
            "callsIngress": {
                "sessionId": f"caller-session-{call_id}",
                "trackName": "caller",
            },
        }

    async def sip_accept(self, call_id, mix):
        self.log.append(("accept", call_id, mix))
        if self.accept_error:
            raise self.accept_error
        self.accepted.add(call_id)
        return {"status": "SIP_CALL_STATUS_ACCEPTED"}

    async def sip_reject(self, call_id, status_code=480, reason=""):
        self.log.append(("reject", call_id))
        self.rejected[call_id] = status_code

    async def sip_terminate(self, call_id, reason="agent_hangup"):
        self.log.append(("terminate", call_id, reason))

    def steps(self, call: str, kinds=("ingest", "accept", "egress")) -> list[tuple]:
        return [e for e in self.log if e[0] in kinds and e[1] == call]


class Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.ctx: dict[str, tuple[asyncio.AbstractEventLoop, JobContext]] = {}
        self.callers: dict[str, dict] = {}
        self.shutdowns = 0


@pytest.fixture
async def env():
    jobs = Jobs()
    server = AgentServer()

    @server.rtc_session()
    async def entrypoint(ctx: JobContext):
        async def on_shutdown(reason: str) -> None:
            with jobs.lock:
                jobs.shutdowns += 1

        ctx.add_shutdown_callback(on_shutdown)
        session = AgentSession()  # no STT/LLM/TTS: no API keys
        await session.start(agent=Agent(instructions="test"), room=ctx.room)
        await ctx.connect()
        # read the caller the way a LiveKit SIP agent does
        p = await ctx.wait_for_participant(
            kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP
        )
        with jobs.lock:
            jobs.callers[ctx.job.room.name] = {
                "identity": p.identity,
                "kind": p.kind,
                "attributes": dict(p.attributes),
            }
            jobs.ctx[ctx.job.room.name] = (asyncio.get_running_loop(), ctx)

    cf = FakeCloudflare()
    cf._pending = []
    app = cloudflare.create_app(
        server,
        app_id=APP,
        public_url=PUBLIC,
        sfu=cf,
        phone=CONFIG_OBJ,
        playground=False,
    )
    client = TestClient(TestServer(app))
    await client.start_server()
    cf.base = str(client.make_url("")).rstrip("/").replace("http://", "ws://")
    yield client, cf, jobs
    await client.close()
    await cf.http.close()


async def send_event(client, cf, kind: str, call_id: str = "call-1", **extra) -> int:
    if kind == "sip.incoming_call":
        cf._pending.append(call_id)
    event = {
        "id": f"{kind}:{call_id}",
        "type": kind,
        "createdAtMs": 0,
        "appId": APP,
        "sipConfigId": CONFIG,
        "callId": call_id,
        **extra,
    }
    body = json.dumps(event).encode()
    r = await client.post(WEBHOOK_PATH, data=body, headers=headers(event["id"], body))
    return r.status


async def wait_for(cond, timeout=10.0):
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met")


def end_job(jobs: Jobs, room: str) -> None:
    loop, ctx = jobs.ctx[room]
    loop.call_soon_threadsafe(ctx.shutdown, "agent done")


# -- the line --------------------------------------------------------------------------------


async def test_webhook_is_synced_on_startup(env):
    _, cf, _ = env
    assert ("update_webhook", CONFIG, PUBLIC + WEBHOOK_PATH) in cf.log


async def test_sync_webhook_leaves_a_matching_url():
    class Api:
        log: list = []

        async def sip_get_config(self, cid):
            return {"webhook": {"url": PUBLIC + WEBHOOK_PATH}}

        async def sip_update_webhook(self, *a):
            self.log.append(a)

    api = Api()
    assert await sync_webhook(api, CONFIG_OBJ, PUBLIC + "/") == PUBLIC + WEBHOOK_PATH
    assert api.log == []


async def test_rejects_bad_webhooks(env):
    client, cf, _ = env
    body = json.dumps(
        {"id": "x", "type": "sip.incoming_call", "appId": APP, "sipConfigId": CONFIG}
    ).encode()
    r = await client.post(WEBHOOK_PATH, data=body, headers={"Webhook-Id": "x"})
    assert r.status == 401  # unsigned
    r = await client.post(
        WEBHOOK_PATH, data=body, headers=headers("x", body, secret="cd" * 32)
    )
    assert r.status == 401  # signed with another secret
    other = json.dumps(
        {
            "id": "y",
            "type": "sip.incoming_call",
            "appId": APP,
            "sipConfigId": "someone-else",
            "callId": "c",
        }
    ).encode()
    r = await client.post(WEBHOOK_PATH, data=other, headers=headers("y", other))
    assert r.status == 400  # another SIP address
    await asyncio.sleep(0.1)
    assert not any(e[0] in ("accept", "ingest") for e in cf.log)


async def test_answers_with_caller_and_agent_hangs_up(env):
    client, cf, jobs = env
    assert await send_event(client, cf, "sip.incoming_call") == 204
    assert (
        await send_event(client, cf, "sip.incoming_call") == 204
    )  # a retry is ignored
    await wait_for(lambda: len(jobs.callers) == 1)
    assert [e[0] for e in cf.steps("call-1")] == ["ingest", "accept", "egress"]

    # ingest first, accept with the agent track mixed in, then egress on callsIngress
    ingest, accept, egress = cf.steps("call-1")
    assert accept[2] == [{"sessionId": "agent-session-call-1", "trackName": ingest[2]}]
    assert egress[2:] == ("caller-session-call-1", "caller")

    # the entrypoint saw a SIP participant with the caller's number
    room, caller = next(iter(jobs.callers.items()))
    assert caller["kind"] == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
    assert caller["identity"] == "sip_+12363040676"
    assert caller["attributes"]["sip.phoneNumber"] == "+12363040676"
    assert caller["attributes"]["sip.callID"] == "call-1"

    # caller audio (raw G.711, as Cloudflare forwards it) reaches the agent
    data = encode(tone8k(0.4), ALAW)
    for i in range(0, len(data), 160):
        await cf.egress["call-1"].send_bytes(
            packet.encode(
                packet.Packet(payload=data[i : i + 160], sequence_number=i // 160 + 1)
            )
        )
    for _ in range(200):
        calls = await (await client.get("/api/phone/tok-123")).json()
        if calls and calls["call-1"]["inbound"]["packets"] == 20:
            break
        await asyncio.sleep(0.02)
    assert calls["call-1"]["inbound"]["packets"] == 20
    assert set(calls["call-1"]["setup_ms"]) == {
        "ingest",
        "accept",
        "connected",
        "egress",
    }

    # the agent ends the call: terminate the SIP leg and close both adapters
    end_job(jobs, room)
    await wait_for(lambda: ("terminate", "call-1", "agent_hangup") in cf.log)
    await wait_for(lambda: sorted(cf.closed) == ["egress-call-1", "ingest-call-1"])
    await wait_for(lambda: jobs.shutdowns == 1)


async def test_caller_hangs_up(env):
    client, cf, jobs = env
    await send_event(client, cf, "sip.incoming_call")
    await wait_for(lambda: len(jobs.callers) == 1)
    assert await send_event(client, cf, "sip.call_ended", reason="caller_bye") == 204
    await wait_for(lambda: sorted(cf.closed) == ["egress-call-1", "ingest-call-1"])
    await wait_for(lambda: jobs.shutdowns == 1)  # LiveKit ran the job's shutdown
    await asyncio.sleep(0.2)
    assert not any(e[0] == "terminate" for e in cf.log)  # Cloudflare already ended it


async def test_two_calls_at_once(env):
    client, cf, jobs = env
    await send_event(client, cf, "sip.incoming_call", "call-1")
    await send_event(client, cf, "sip.incoming_call", "call-2")
    await wait_for(lambda: len(jobs.callers) == 2)
    numbers = sorted(c["attributes"]["sip.phoneNumber"] for c in jobs.callers.values())
    assert numbers == ["+12363040676", "+15550000002"]
    assert {e[1] for e in cf.log if e[0] == "accept"} == {"call-1", "call-2"}

    # one caller hanging up leaves the other call running
    await send_event(client, cf, "sip.call_ended", "call-1")
    await wait_for(lambda: jobs.shutdowns == 1)
    calls = await (await client.get("/api/phone/tok-123")).json()
    assert list(calls) == ["call-2"]
    await send_event(client, cf, "sip.call_ended", "call-2")
    await wait_for(lambda: jobs.shutdowns == 2)


async def test_failed_accept_rejects_and_frees_the_line(env):
    client, cf, jobs = env
    cf.accept_error = CloudflareError("boom", 500)
    await send_event(client, cf, "sip.incoming_call")
    await wait_for(
        lambda: ("reject", "call-1") in cf.log
    )  # never answered: reject, no ring
    await wait_for(lambda: "ingest-call-1" in cf.closed)
    assert not jobs.callers
    assert await (await client.get("/api/phone/tok-123")).json() == {}


async def test_phone_stats_need_the_token_and_leave_out_what_was_said(env):
    client, cf, jobs = env
    assert (await client.get("/api/phone")).status == 404
    assert (await client.get("/api/phone/wrong")).status == 404
    await send_event(client, cf, "sip.incoming_call")
    await wait_for(lambda: len(jobs.callers) == 1)
    line = client.server.app[cf_server._STATE].phone
    line.calls["call-1"].stats.turns.turns.append(
        {"e2e_latency": 0.5, "text": "secret"}
    )
    calls = await (await client.get("/api/phone/tok-123")).json()
    assert calls["call-1"]["turns"]["turns"] == [{"e2e_latency": 500.0}]
    assert "secret" not in json.dumps(calls)
    await send_event(client, cf, "sip.call_ended")
    await wait_for(lambda: jobs.shutdowns == 1)


async def test_twiml_route(env):
    client, *_ = env
    r = await client.post("/sip/twiml/wrong", data={"To": "+18253603702"})
    assert r.status == 404
    r = await client.post(
        "/sip/twiml/tok-123", data={"To": "+18253603702", "CallSid": "CA1"}
    )
    assert r.status == 200
    body = await r.text()
    assert "<Dial" in body and ";destination=18253603702</Sip>" in body


async def test_browser_calls_still_work_with_phone_on(env):
    client, *_ = env
    r = await client.post("/api/answer", json={"callId": "nope", "sdp": "x"})
    assert r.status == 404


# -- phone-setup -----------------------------------------------------------------------------


class SetupApi:
    def __init__(self, existing: dict | None = None) -> None:
        self.existing = existing
        self.log: list = []

    async def sip_get_config(self, cid):
        if self.existing is None or self.existing["id"] != cid:
            raise CloudflareError("not found", 404)
        return self.existing

    async def sip_create_config(self, name, url, signing):
        self.log.append(("create", name, url, len(signing)))
        return {
            "id": "cfg-new",
            "sipUri": "sips:unew@sip.rtc.live.cloudflare.com",
            "username": "unew",
            "password": PASSWORD,
        }

    async def sip_update_webhook(self, cid, url, signing):
        self.log.append(("webhook", cid, url))

    async def sip_rotate_credentials(self, cid):
        self.log.append(("rotate", cid))
        return {"password": PASSWORD + "2"}


async def test_phone_setup_creates_and_never_prints_secrets(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("CF_APP_ID=a\n# comment\nOPENAI_API_KEY=k\n")
    api, printed = SetupApi(), []
    saved = await phone_setup(
        api, env_path=env_file, public_url=PUBLIC, environ={}, out=printed.append
    )
    assert api.log == [("create", "shipvoice", PUBLIC + WEBHOOK_PATH, 64)]
    text = env_file.read_text()
    assert text.startswith("CF_APP_ID=a\n# comment\nOPENAI_API_KEY=k\n")
    for key in (
        "CF_SIP_CONFIG_ID=cfg-new",
        f"CF_SIP_PASSWORD={PASSWORD}",
        "CF_SIP_USERNAME=unew",
    ):
        assert key in text
    out = "\n".join(printed)
    assert "sips:unew@sip.rtc.live.cloudflare.com" in out
    assert printed[0] == "Cloudflare SIP dial-in: created cfg-new"
    for secret in (
        PASSWORD,
        saved["CF_SIP_SIGNING_SECRET"],
        saved["CF_SIP_TWIML_TOKEN"],
    ):
        assert secret not in out


async def test_phone_setup_reuses_existing(tmp_path):
    env_file = tmp_path / ".env"
    existing = {
        "id": "cfg-1",
        "sipUri": "sips:u1@sip.rtc.live.cloudflare.com",
        "username": "u1",
    }
    environ = {
        "CF_SIP_CONFIG_ID": "cfg-1",
        "CF_SIP_SIGNING_SECRET": SECRET,
        "CF_SIP_PASSWORD": PASSWORD,
        "CF_SIP_TWIML_TOKEN": "t",
    }
    api, printed = SetupApi(existing), []
    saved = await phone_setup(
        api, env_path=env_file, environ=environ, out=printed.append
    )
    assert api.log == []  # nothing to change
    assert set(saved) == {"CF_SIP_CONFIG_ID", "CF_SIP_URI", "CF_SIP_USERNAME"}
    # --rotate gets a new password
    saved = await phone_setup(
        api, env_path=env_file, environ=environ, rotate=True, out=printed.append
    )
    assert api.log == [("rotate", "cfg-1")] and "CF_SIP_PASSWORD" in saved


def test_update_env_file(tmp_path):
    f = tmp_path / ".env"
    update_env_file(f, {"A": "1"})
    assert f.read_text() == "A=1\n" and (f.stat().st_mode & 0o777) == 0o600
    update_env_file(f, {"A": "2", "B": "3"})
    assert f.read_text() == "A=2\nB=3\n"


# -- capacity --------------------------------------------------------------------------------


async def test_a_full_box_turns_phone_calls_away(env):
    from shipvoice.anysfu._core.serve import CAPACITY

    client, cf, jobs = env
    capacity = client.server.app[CAPACITY]
    capacity.max_calls = 0
    assert await send_event(client, cf, "sip.incoming_call") == 204
    await wait_for(
        lambda: ("reject", "call-1") in cf.log
    )  # the provider can try elsewhere
    assert not any(e[0] in ("ingest", "accept") for e in cf.log)
    assert capacity.refused["max_calls"] == 1 and capacity.active == 0
    # Twilio's voice URL answers 503, so Twilio tries the number's fallback URL
    r = await client.post(
        "/sip/twiml/tok-123", data={"To": "+18253603702", "CallSid": "CA1"}
    )
    assert r.status == 503 and r.headers["Retry-After"] == "10"


async def test_a_phone_call_counts_until_it_ends(env):
    from shipvoice.anysfu._core.serve import CAPACITY

    client, cf, jobs = env
    capacity = client.server.app[CAPACITY]
    await send_event(client, cf, "sip.incoming_call")
    await wait_for(lambda: len(jobs.callers) == 1)
    assert capacity.running == 1 and capacity.active == 1
    await send_event(client, cf, "sip.call_ended", reason="caller_bye")
    await wait_for(lambda: capacity.running == 0)
    assert capacity.active == 0 and capacity.started == 1
