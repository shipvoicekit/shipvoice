"""Phone calls on the WebRTC path (CF_TRANSPORT=webrtc), against a fake Cloudflare that is
an aiortc peer and plays the SIP API: the SIP caller's track arrives as G.711 (PCMA), the
agent's own peer publishes its voice, and the caller is a SIP participant in the job."""

import asyncio
import fractions
import json
import threading
import time

import numpy as np
import pytest

aiortc = pytest.importorskip("aiortc")
av = pytest.importorskip("av")

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from livekit import rtc  # noqa: E402
from livekit.agents import Agent, AgentServer, AgentSession, JobContext  # noqa: E402

from shipvoice.anysfu.transports import cloudflare  # noqa: E402
from shipvoice.anysfu.transports.cloudflare.phone import (  # noqa: E402
    WEBHOOK_PATH,
    PhoneConfig,
    sign,
)
from shipvoice.anysfu.transports.cloudflare.transport import WIRE_FORMAT  # noqa: E402
from shipvoice.anysfu.transports.cloudflare.webrtc import (  # noqa: E402
    WireResampler,
    _codecs,
)

SECRET = "ab" * 32
APP, CONFIG = "app-1", "cfg-1"
CONFIG_OBJ = PhoneConfig(config_id=CONFIG, signing_secret=SECRET, twiml_token="tok-1")


class PhoneTone(aiortc.MediaStreamTrack):
    """The phone caller: a 440 Hz tone, 20 ms a frame, at 8 kHz mono like a phone line."""

    kind = "audio"

    def __init__(self) -> None:
        super().__init__()
        self.pts = 0

    async def recv(self):
        await asyncio.sleep(0.02)
        n = 160
        t = (np.arange(n) + self.pts) / 8000
        frame = av.AudioFrame(format="s16", layout="mono", samples=n)
        frame.planes[0].update(
            (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16).tobytes()
        )
        frame.sample_rate = 8000
        frame.pts = self.pts
        frame.time_base = fractions.Fraction(1, 8000)
        self.pts += n
        return frame


def only(mime: str) -> list:
    caps = aiortc.RTCRtpSender.getCapabilities("audio").codecs
    return [c for c in caps if c.mimeType == mime]


class FakeCloudflare:
    """One aiortc peer per agent session, and the SIP API. The SIP caller's track is offered
    as PCMA only, the way a G.711 phone leg could reach a WebRTC peer."""

    def __init__(self, codec: str = "audio/PCMA") -> None:
        self.codec = codec
        self.log: list[tuple] = []
        self.pcs: dict[str, aiortc.RTCPeerConnection] = {}
        self.heard: dict[str, list[float]] = {}
        self.accepted: set[str] = set()
        self.status: dict[str, str] = {}
        self.rejected: dict[str, int] = {}
        self.callers = {"call-1": "sip:+15550000001@pstn.twilio.com"}

    async def new_session(self) -> str:
        sid = f"agent-session-{len(self.pcs) + 1}"
        pc = self.pcs[sid] = aiortc.RTCPeerConnection()
        self.heard[sid] = []

        @pc.on("track")
        def _on_track(track):
            asyncio.ensure_future(self._listen(sid, track))

        return sid

    async def _listen(self, sid, track):
        while True:
            try:
                frame = await track.recv()
            except Exception:
                return
            self.heard[sid].append(float(np.abs(frame.to_ndarray()).max()))

    async def publish_tracks(self, session_id, offer_sdp, tracks):
        self.log.append(("publish", session_id, tracks[0]["trackName"]))
        pc = self.pcs[session_id]
        await pc.setRemoteDescription(aiortc.RTCSessionDescription(offer_sdp, "offer"))
        await pc.setLocalDescription(await pc.createAnswer())
        return {"type": "answer", "sdp": pc.localDescription.sdp}

    async def pull_tracks(self, session_id, tracks):
        self.log.append(
            ("pull", session_id, tracks[0]["sessionId"], tracks[0]["trackName"])
        )
        pc = self.pcs[session_id]
        tx = pc.addTransceiver(PhoneTone(), direction="sendonly")
        tx.setCodecPreferences(only(self.codec))
        await pc.setLocalDescription(await pc.createOffer())
        return {
            "requiresImmediateRenegotiation": True,
            "sessionDescription": {"type": "offer", "sdp": pc.localDescription.sdp},
        }

    async def renegotiate(self, session_id, answer_sdp):
        self.log.append(("renegotiate", session_id))
        await self.pcs[session_id].setRemoteDescription(
            aiortc.RTCSessionDescription(answer_sdp, "answer")
        )

    async def sip_get_config(self, config_id):
        return {"id": config_id, "webhook": {"url": "https://old.example/sip/webhook"}}

    async def sip_update_webhook(self, config_id, url, signing_secret):
        self.log.append(("update_webhook", url))

    async def sip_call(self, call_id):
        return {
            "callId": call_id,
            "status": self.status.get(
                call_id,
                "SIP_CALL_STATUS_CONNECTED"
                if call_id in self.accepted
                else "SIP_CALL_STATUS_PENDING",
            ),
            "sipFrom": self.callers.get(call_id, ""),
            "callsIngress": {
                "sessionId": f"caller-session-{call_id}",
                "trackName": "caller",
            },
        }

    async def sip_accept(self, call_id, mix):
        self.log.append(("accept", call_id, mix))
        self.accepted.add(call_id)
        return {"status": "SIP_CALL_STATUS_ACCEPTED"}

    async def sip_reject(self, call_id, status_code=480, reason=""):
        self.log.append(("reject", call_id))
        self.rejected[call_id] = status_code

    async def sip_terminate(self, call_id, reason="agent_hangup"):
        self.log.append(("terminate", call_id, reason))

    async def close_adapters(self, ids):  # the WebSocket path's; never called here
        self.log.append(("close_adapters", ids))

    async def aclose(self):
        for pc in self.pcs.values():
            await pc.close()


class Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.ctx: dict = {}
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
        session = AgentSession()
        await session.start(agent=Agent(instructions="test"), room=ctx.room)
        await ctx.connect()
        p = await ctx.wait_for_participant(
            kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP
        )
        with jobs.lock:
            jobs.callers[ctx.job.room.name] = {
                "identity": p.identity,
                "attrs": dict(p.attributes),
            }
            jobs.ctx[ctx.job.room.name] = (asyncio.get_running_loop(), ctx)

    cf = FakeCloudflare()
    app = cloudflare.create_app(
        server,
        app_id=APP,
        public_url="https://public.example",
        sfu=cf,
        phone=CONFIG_OBJ,
        playground=False,
        transport="webrtc",
    )
    client = TestClient(TestServer(app))
    await client.start_server()
    yield client, cf, jobs
    await client.close()
    await cf.aclose()


async def send_event(client, kind: str, call_id: str = "call-1") -> int:
    event = {
        "id": f"{kind}:{call_id}",
        "type": kind,
        "appId": APP,
        "sipConfigId": CONFIG,
        "callId": call_id,
    }
    body = json.dumps(event).encode()
    ts = int(time.time())
    headers = {
        "Webhook-Id": event["id"],
        "Webhook-Timestamp": str(ts),
        "Webhook-Signature": sign(event["id"], ts, body, SECRET),
    }
    r = await client.post(WEBHOOK_PATH, data=body, headers=headers)
    return r.status


async def wait_for(cond, timeout=15.0):
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met")


# -- the resampler ---------------------------------------------------------------------------


def _frame(rate: int, layout: str, samples: int, value: int = 1000):
    ch = 2 if layout == "stereo" else 1
    f = av.AudioFrame(format="s16", layout=layout, samples=samples)
    f.planes[0].update(np.full(samples * ch, value, dtype=np.int16).tobytes())
    f.sample_rate = rate
    f.pts = 0
    f.time_base = fractions.Fraction(1, rate)
    return f


def test_wire_resampler_passes_opus_frames_through():
    r = WireResampler()
    out = r(_frame(48000, "stereo", 960))
    assert len(out) == 1 and len(out[0]) == WIRE_FORMAT.frame_bytes


def test_wire_resampler_turns_8k_mono_into_wire_frames():
    r = WireResampler()
    out = []
    for _ in range(50):  # one second of 20 ms G.711 frames
        out += r(_frame(8000, "mono", 160, 4000))
    assert all(len(f) == WIRE_FORMAT.frame_bytes for f in out)
    assert 45 <= len(out) <= 50  # the resampler keeps a few ms back
    pcm = np.frombuffer(b"".join(out[5:]), dtype=np.int16).reshape(-1, 2)
    assert np.all(pcm[:, 0] == pcm[:, 1]) and abs(int(pcm[:, 0].mean()) - 4000) < 100


def test_codecs_from_sdp():
    sdp = "v=0\r\nm=audio 9 UDP 111\r\na=rtpmap:111 opus/48000/2\r\n" + (
        "m=audio 9 UDP 8 0\r\na=rtpmap:8 PCMA/8000\r\na=rtpmap:0 PCMU/8000\r\n"
    )
    assert _codecs(sdp) == "PCMA/8000 PCMU/8000"


# -- a call ----------------------------------------------------------------------------------


async def test_webrtc_phone_call(env):
    client, cf, jobs = env
    assert ("update_webhook", "https://public.example" + WEBHOOK_PATH) in cf.log
    assert await send_event(client, "sip.incoming_call") == 204
    await wait_for(lambda: len(jobs.callers) == 1)

    # publish the agent's track first, answer with it mixed in, then pull the caller
    steps = [e[0] for e in cf.log if e[0] in ("publish", "accept", "pull")]
    assert steps == ["publish", "accept", "pull"]
    publish = next(e for e in cf.log if e[0] == "publish")
    accept = next(e for e in cf.log if e[0] == "accept")
    pull = next(e for e in cf.log if e[0] == "pull")
    assert accept[2] == [{"sessionId": publish[1], "trackName": publish[2]}]
    assert pull[2:] == ("caller-session-call-1", "caller")
    assert not any(e[0] == "close_adapters" for e in cf.log)

    room, caller = next(iter(jobs.callers.items()))
    assert caller["identity"] == "sip_+15550000001"
    assert caller["attrs"]["sip.phoneNumber"] == "+15550000001"

    # the PCMA caller reaches the agent, decoded and resampled
    for _ in range(300):
        calls = await (await client.get("/api/phone/tok-1")).json()
        if calls.get("call-1", {}).get("inbound", {}).get("packets", 0) >= 20:
            break
        await asyncio.sleep(0.05)
    assert calls["call-1"]["inbound"]["packets"] >= 20
    assert calls["call-1"]["law"] == "8000 Hz mono s16"
    assert set(calls["call-1"]["setup_ms"]) == {
        "ingest",
        "accept",
        "connected",
        "egress",
    }

    # the agent ends the call: the SIP leg is terminated and the job shuts down
    loop, ctx = jobs.ctx[room]
    loop.call_soon_threadsafe(ctx.shutdown, "agent done")
    await wait_for(lambda: ("terminate", "call-1", "agent_hangup") in cf.log)
    await wait_for(lambda: jobs.shutdowns == 1)


async def test_webrtc_phone_caller_hangs_up(env):
    client, cf, jobs = env
    await send_event(client, "sip.incoming_call")
    await wait_for(lambda: len(jobs.callers) == 1)
    assert await send_event(client, "sip.call_ended") == 204
    await wait_for(lambda: jobs.shutdowns == 1)
    assert not any(e[0] == "terminate" for e in cf.log)  # the caller already left


async def test_webrtc_phone_full_box_turns_the_call_away(env):
    from shipvoice.anysfu._core.serve import CAPACITY

    client, cf, jobs = env
    client.server.app[CAPACITY].max_calls = 0
    assert await send_event(client, "sip.incoming_call") == 204
    await wait_for(lambda: ("reject", "call-1") in cf.log)
    assert not any(e[0] in ("publish", "accept") for e in cf.log)
