"""End to end without Cloudflare: a fake SFU dials the adapter WebSockets like the real one,
with a real AgentSession (no STT/LLM/TTS, so no API keys)."""

import asyncio

import aiohttp
import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from livekit import rtc
from livekit.agents import Agent, AgentSession

from shipvoice.anysfu._core import run_agent
from shipvoice.anysfu.transports.cloudflare import (
    WIRE_FORMAT,
    CloudflareAdapters,
    packet,
)


class FakeSFU:
    def __init__(self, base: str) -> None:
        self.base = base
        self.http = aiohttp.ClientSession()
        self.ingest_ws: aiohttp.ClientWebSocketResponse | None = None
        self.egress_ws: aiohttp.ClientWebSocketResponse | None = None
        self.endpoints: dict[str, str] = {}
        self.closed: list[str] = []

    def _local(self, endpoint: str) -> str:
        return endpoint.replace("wss://public.example", self.base)

    async def adapter_ingest(self, track_name, endpoint):
        self.endpoints["out"] = endpoint
        self.ingest_ws = await self.http.ws_connect(self._local(endpoint))
        return "ingest-adapter", "agent-session"

    async def adapter_egress(self, session_id, track_name, endpoint):
        assert (session_id, track_name) == ("caller-session", "mic")
        self.endpoints["in"] = endpoint
        self.egress_ws = await self.http.ws_connect(self._local(endpoint))
        return "egress-adapter"

    async def close_adapters(self, ids):
        self.closed += ids
        for ws in (self.ingest_ws, self.egress_ws):
            if ws is not None:
                await ws.close()


@pytest.fixture
async def env():
    app = web.Application()
    server = TestServer(app)
    adapters = CloudflareAdapters(None, "https://public.example")  # type: ignore[arg-type]
    adapters.add_routes(app)
    await server.start_server()
    sfu = FakeSFU(str(server.make_url("")).rstrip("/").replace("http://", "ws://"))
    adapters.sfu = sfu  # type: ignore[assignment]
    yield adapters, sfu
    await adapters.close_all()
    await sfu.http.close()
    await server.close()


def tone(seconds: float, channels: int) -> bytes:
    n = int(seconds * 48000)
    mono = (np.sin(np.arange(n) * 2 * np.pi * 300 / 48000) * 8000).astype("<i2")
    return (np.repeat(mono, channels) if channels == 2 else mono).tobytes()


async def test_full_call(env, monkeypatch):
    adapters, sfu = env
    t = await adapters.connect("caller-session", "mic")
    assert t.agent_track == {
        "location": "remote",
        "sessionId": "agent-session",
        "trackName": f"agent-{t.id}",
    }
    assert sfu.endpoints["in"].endswith(f"/cf-adapter/{t.id}/in?t={t.token}")

    consumed: list[rtc.AudioFrame] = []
    original = type(t.audio_input).__anext__

    async def spy(self):
        frame = await original(self)
        consumed.append(frame)
        return frame

    monkeypatch.setattr(type(t.audio_input), "__anext__", spy)

    session = AgentSession()
    runner = asyncio.create_task(run_agent(session, Agent(instructions="test"), t))
    for _ in range(100):
        if session._started:
            break
        await asyncio.sleep(0.02)

    # caller audio: 20 ms stereo PCM packets
    pcm = tone(0.4, channels=2)
    fb = WIRE_FORMAT.frame_bytes
    for i in range(0, len(pcm), fb):
        await sfu.egress_ws.send_bytes(
            packet.encode(
                packet.Packet(payload=pcm[i : i + fb], sequence_number=i // fb + 1)
            )
        )
    for _ in range(50):
        if sum(f.duration for f in consumed) > 0.3:
            break
        await asyncio.sleep(0.02)
    assert sum(f.duration for f in consumed) > 0.3
    assert {f.sample_rate for f in consumed} == {24000}
    assert t.stats.inbound.packets == 20 and t.stats.inbound.seq_gaps == 0

    # agent speech through session.output.audio, plus keepalive silence around it
    async def speech():
        yield rtc.AudioFrame(
            data=tone(0.6, channels=1),
            sample_rate=48000,
            num_channels=1,
            samples_per_channel=int(0.6 * 48000),
        )

    received: list[bytes] = []

    async def read_ingest():
        async for msg in sfu.ingest_ws:
            p = packet.decode(msg.data)
            assert len(p.payload) == fb
            received.append(p.payload)

    reader = asyncio.create_task(read_ingest())
    handle = session.say("hello", audio=speech(), add_to_chat_ctx=False)
    await asyncio.wait_for(handle.wait_for_playout(), 5)
    await asyncio.sleep(0.1)
    speech_frames = [p for p in received if any(p)]
    assert 28 <= len(speech_frames) <= 32, len(speech_frames)  # 0.6 s in 20 ms frames
    assert len(received) > len(speech_frames)  # keepalive silence too
    assert 28 <= t.stats.outbound.frames <= 32, t.stats.outbound.frames

    await t.aclose()
    await asyncio.wait_for(runner, 5)
    reader.cancel()
    assert sorted(sfu.closed) == ["egress-adapter", "ingest-adapter"]
    assert t.id not in adapters.transports


async def test_ingest_drop_ends_the_call(env):
    adapters, sfu = env
    t = await adapters.connect("caller-session", "mic")
    session = AgentSession()
    runner = asyncio.create_task(run_agent(session, Agent(instructions="test"), t))
    await asyncio.sleep(0.3)
    await sfu.ingest_ws.close()  # Cloudflare dropping the agent's audio socket
    await asyncio.wait_for(runner, 5)
    assert t.closed.is_set()
    assert sorted(sfu.closed) == ["egress-adapter", "ingest-adapter"]


async def test_adapter_socket_rejects_bad_token(env):
    adapters, sfu = env
    t = await adapters.connect("caller-session", "mic")
    url = sfu._local(sfu.endpoints["in"]).split("?")[0] + "?t=wrong"
    with pytest.raises(aiohttp.WSServerHandshakeError) as e:
        await sfu.http.ws_connect(url)
    assert e.value.status == 403
    await t.aclose()
