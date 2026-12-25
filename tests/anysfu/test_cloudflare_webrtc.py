"""The experimental WebRTC transport, against a stand-in SFU that is itself an aiortc peer."""

import asyncio
import fractions

import numpy as np
import pytest

aiortc = pytest.importorskip("aiortc")
av = pytest.importorskip("av")

from aiohttp import WSMsgType  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from livekit import rtc  # noqa: E402
from livekit.agents import AgentServer, JobContext  # noqa: E402

from shipvoice.anysfu.transports.cloudflare import server, webrtc  # noqa: E402
from shipvoice.anysfu.transports.cloudflare.api import CloudflareError  # noqa: E402

RATE = 48000


class Tone(aiortc.MediaStreamTrack):
    """The caller's microphone: a 440 Hz tone, 20 ms a frame."""

    kind = "audio"

    def __init__(self) -> None:
        super().__init__()
        self.pts = 0

    async def recv(self):
        await asyncio.sleep(0.02)
        n = 960
        t = (np.arange(n) + self.pts) / RATE
        mono = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
        frame = av.AudioFrame(format="s16", layout="stereo", samples=n)
        frame.planes[0].update(np.repeat(mono, 2).tobytes())
        frame.sample_rate = RATE
        frame.pts = self.pts
        frame.time_base = fractions.Fraction(1, RATE)
        self.pts += n
        return frame


class PeerSFU:
    """Answers like Cloudflare: our offer to publish, its own offer to pull."""

    def __init__(self, fail_pull: bool = False) -> None:
        self.pc = aiortc.RTCPeerConnection()
        self.calls: list[str] = []
        self.heard: list[float] = []
        self.fail_pull = fail_pull

        @self.pc.on("track")
        def _on_track(track):
            asyncio.ensure_future(self._listen(track))

    async def _listen(self, track):
        while True:
            try:
                frame = await track.recv()
            except Exception:
                return
            self.heard.append(float(np.abs(frame.to_ndarray()).max()))

    async def new_session(self) -> str:
        self.calls.append("sessions/new")
        return "agent-session"

    async def publish_tracks(self, session_id, offer_sdp, tracks):
        self.calls.append(f"publish {tracks[0]['trackName']}")
        await self.pc.setRemoteDescription(
            aiortc.RTCSessionDescription(offer_sdp, "offer")
        )
        await self.pc.setLocalDescription(await self.pc.createAnswer())
        return {"type": "answer", "sdp": self.pc.localDescription.sdp}

    async def pull_tracks(self, session_id, tracks):
        self.calls.append(f"pull {tracks[0]['sessionId']}/{tracks[0]['trackName']}")
        if self.fail_pull:
            raise CloudflareError("tracks failed: not found")
        self.pc.addTransceiver(
            Tone(), direction="sendonly"
        )  # a new m-line, as Cloudflare does
        await self.pc.setLocalDescription(await self.pc.createOffer())
        return {
            "requiresImmediateRenegotiation": True,
            "sessionDescription": {
                "type": "offer",
                "sdp": self.pc.localDescription.sdp,
            },
        }

    async def renegotiate(self, session_id, answer_sdp):
        self.calls.append("renegotiate")
        await self.pc.setRemoteDescription(
            aiortc.RTCSessionDescription(answer_sdp, "answer")
        )


async def test_call_both_ways():
    sfu = PeerSFU()
    connector = webrtc.CloudflareWebRTC(sfu)
    t = await connector.connect("browser-session", "mic")
    assert sfu.calls == [
        "sessions/new",
        f"publish agent-{t.id}",
        "pull browser-session/mic",
        "renegotiate",
    ]
    assert t.agent_track == {
        "location": "remote",
        "sessionId": "agent-session",
        "trackName": f"agent-{t.id}",
    }
    t.audio_input.start()
    t.audio_output.start()

    # the caller's tone reaches the agent, resampled for the session
    frame = await asyncio.wait_for(t.audio_input.__anext__(), 10)
    assert isinstance(frame, rtc.AudioFrame)
    loud = 0
    for _ in range(100):
        frame = await asyncio.wait_for(t.audio_input.__anext__(), 5)
        if np.abs(np.frombuffer(frame.data, dtype=np.int16)).max() > 2000:
            loud += 1
            if loud >= 5:
                break
    assert loud >= 5

    # the agent's speech reaches the SFU
    n = 4800
    tone = (np.sin(2 * np.pi * 300 * np.arange(n) / 24000) * 8000).astype(np.int16)
    for _ in range(20):
        await t.audio_output.capture_frame(
            rtc.AudioFrame(
                tone.tobytes(), sample_rate=24000, num_channels=1, samples_per_channel=n
            )
        )
    t.audio_output.flush()
    for _ in range(200):
        if sum(h > 2000 for h in sfu.heard) >= 10:
            break
        await asyncio.sleep(0.05)
    assert sum(h > 2000 for h in sfu.heard) >= 10

    await connector.close_all()
    assert t.closed.is_set()
    await sfu.pc.close()


async def test_failed_pull_closes_the_peer():
    sfu = PeerSFU(fail_pull=True)
    connector = webrtc.CloudflareWebRTC(sfu)
    with pytest.raises(CloudflareError):
        await connector.connect("browser-session", "mic")
    assert connector.transports == {}
    await sfu.pc.close()


async def test_caller_gone_ends_the_call(monkeypatch):
    monkeypatch.setattr(webrtc, "CALLER_GONE_S", 0.5)
    sfu = PeerSFU()
    connector = webrtc.CloudflareWebRTC(sfu)
    t = await connector.connect("browser-session", "mic")
    t.audio_input.start()
    await asyncio.wait_for(t.audio_input.__anext__(), 10)
    for sender in sfu.pc.getSenders():
        if sender.track is not None:
            await sender.stop()  # the caller goes quiet without hanging up
    await asyncio.wait_for(t.closed.wait(), 5)
    await connector.close_all()
    await sfu.pc.close()


async def test_the_page_gets_captions_and_a_clear_no_for_video():
    sfu = PeerSFU()
    agents = AgentServer()

    @agents.rtc_session(agent_name="test")
    async def entry(ctx: JobContext) -> None: ...

    app = server.create_app(
        agents, sfu=sfu, public_url="https://x.example", transport="webrtc"
    )
    async with TestClient(TestServer(app)) as client:
        t = webrtc.WebRTCTransport(sfu)
        app[server._STATE].calls["c1"] = ("browser-session", t)
        ws = await client.ws_connect("/api/events?callId=c1")
        while not t.text._subscribers:
            await asyncio.sleep(0.01)
        t.text.emit({"type": "state", "state": "speaking"})
        assert await ws.receive_json(timeout=5) == {
            "type": "state",
            "state": "speaking",
        }
        r = await client.post(
            "/api/video", json={"callId": "c1", "sdp": "x", "mid": "1"}
        )
        assert r.status == 501
        assert "CF_TRANSPORT=ws" in (await r.json())["error"]

        await t.aclose()
        assert (await ws.receive(timeout=5)).type == WSMsgType.CLOSE
    await sfu.pc.close()
