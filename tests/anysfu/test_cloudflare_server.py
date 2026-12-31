"""The Cloudflare transport end to end with LiveKit's own AgentServer: the browser API, a fake
SFU that dials the adapter sockets like Cloudflare, and an unchanged entrypoint that calls
session.start(agent=..., room=ctx.room) in a LiveKit job thread."""

import asyncio
import threading

import aiohttp
import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer
from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, JobProcess

from shipvoice.anysfu.transports import cloudflare
from shipvoice.anysfu.transports.cloudflare import WIRE_FORMAT, packet

PUBLIC = "https://public.example"


class FakeSFU:
    """Stands in for Cloudflare: dials each call's adapter endpoints back, like the SFU."""

    def __init__(self) -> None:
        self.http = aiohttp.ClientSession()
        self.base = ""
        self.ingest: dict[
            str, aiohttp.ClientWebSocketResponse
        ] = {}  # call id -> socket
        self.egress: dict[str, aiohttp.ClientWebSocketResponse] = {}
        self.closed: list[str] = []
        self.renegotiated = 0

    def _dial(self, endpoint: str) -> tuple[str, str]:
        url = endpoint.replace(PUBLIC.replace("https", "wss"), self.base)
        call_id = endpoint.split("/cf-adapter/")[1].split("/")[0]
        return url, call_id

    async def new_session(self) -> str:
        return "browser-session"

    async def publish_tracks(self, session_id, offer_sdp, tracks):
        assert tracks == [{"location": "local", "mid": "0", "trackName": "mic"}]
        return {"type": "answer", "sdp": "v=0 answer"}

    async def pull_tracks(self, session_id, tracks):
        assert tracks[0]["sessionId"] == "agent-session"
        return {"sessionDescription": {"type": "offer", "sdp": "v=0 offer"}}

    async def renegotiate(self, session_id, answer_sdp):
        self.renegotiated += 1

    async def adapter_ingest(self, track_name, endpoint):
        url, call_id = self._dial(endpoint)
        self.ingest[call_id] = await self.http.ws_connect(url)
        return f"ingest-{call_id}", "agent-session"

    async def adapter_egress(self, session_id, track_name, endpoint):
        assert (session_id, track_name) == ("browser-session", "mic")
        url, call_id = self._dial(endpoint)
        self.egress[call_id] = await self.http.ws_connect(url)
        return f"egress-{call_id}"

    async def close_adapters(self, ids):
        self.closed += ids
        for adapter_id in ids:
            kind, call_id = adapter_id.split("-", 1)
            ws = (self.ingest if kind == "ingest" else self.egress).get(call_id)
            if ws is not None:
                await ws.close()


def tone(seconds: float, channels: int) -> bytes:
    n = int(seconds * 48000)
    mono = (np.sin(np.arange(n) * 2 * np.pi * 300 / 48000) * 8000).astype("<i2")
    return (np.repeat(mono, channels) if channels == 2 else mono).tobytes()


class Jobs:
    """What the entrypoint saw, filled in from LiveKit's job threads."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.sessions: dict[str, tuple[AgentSession, asyncio.AbstractEventLoop]] = {}
        self.threads: set[str] = set()
        self.shutdowns = 0
        self.setups = 0

    def count(self, what: str) -> int:
        with self.lock:
            return getattr(self, what) if what != "sessions" else len(self.sessions)


@pytest.fixture
async def env():
    jobs = Jobs()
    server = AgentServer()

    def prewarm(proc: JobProcess) -> None:
        with jobs.lock:
            jobs.setups += 1
        proc.userdata["ready"] = True

    server.setup_fnc = prewarm

    @server.rtc_session()
    async def entrypoint(ctx: JobContext):
        assert ctx.proc.userdata["ready"]

        async def on_shutdown(reason: str) -> None:
            with jobs.lock:
                jobs.shutdowns += 1

        ctx.add_shutdown_callback(on_shutdown)
        # no STT/LLM/TTS: speech comes from session.say(audio=...), so no API keys
        session = AgentSession()
        await session.start(agent=Agent(instructions="test"), room=ctx.room)
        await ctx.connect()
        with jobs.lock:
            jobs.sessions[ctx.job.room.name] = (session, asyncio.get_running_loop())
            jobs.threads.add(
                threading.current_thread().name + str(threading.get_ident())
            )

    sfus: list[FakeSFU] = []
    sfu = FakeSFU()
    sfus.append(sfu)
    client = TestClient(
        TestServer(cloudflare.create_app(server, public_url=PUBLIC, sfu=sfu))
    )
    await client.start_server()
    sfu.base = str(client.make_url("")).rstrip("/").replace("http://", "ws://")
    yield client, sfu, jobs
    await client.close()
    await sfu.http.close()


async def start_call(client) -> str:
    r = await client.post("/api/publish", json={"sdp": "v=0 offer", "mid": "0"})
    assert r.status == 200
    session_id = (await r.json())["sessionId"]
    r = await client.post("/api/call", json={"sessionId": session_id})
    assert r.status == 200, await r.text()
    body = await r.json()
    assert body["offer"]["type"] == "offer"
    assert "?t=" not in str(body)  # adapter tokens stay server-side
    r = await client.post(
        "/api/answer", json={"callId": body["callId"], "sdp": "v=0 answer"}
    )
    assert r.status == 200
    return body["callId"]


async def wait_for(cond, timeout=10.0):
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met")


def on_job_loop(jobs: Jobs, call_id: str, coro_fn):
    """Run ``coro_fn(session)`` on the call's job loop (LiveKit runs each job in a thread)."""
    session, loop = jobs.sessions[call_id]
    return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro_fn(session), loop))


async def say_tone(session: AgentSession) -> None:
    async def speech():
        yield rtc.AudioFrame(
            data=tone(0.6, 1),
            sample_rate=48000,
            num_channels=1,
            samples_per_channel=28800,
        )

    handle = session.say("hello", audio=speech(), add_to_chat_ctx=False)
    await asyncio.wait_for(handle.wait_for_playout(), 5)


async def talk(sfu: FakeSFU, call_id: str, seconds: float) -> None:
    pcm = tone(seconds, channels=2)
    fb = WIRE_FORMAT.frame_bytes
    for i in range(0, len(pcm), fb):
        await sfu.egress[call_id].send_bytes(
            packet.encode(
                packet.Packet(payload=pcm[i : i + fb], sequence_number=i // fb + 1)
            )
        )


def read_speech(sfu: FakeSFU, call_id: str) -> tuple[list[bytes], asyncio.Task[None]]:
    received: list[bytes] = []

    async def read():
        async for msg in sfu.ingest[call_id]:
            received.append(packet.decode(msg.data).payload)

    return received, asyncio.create_task(read())


async def stats(client, call_id: str) -> dict:
    r = await client.get(f"/api/stats?callId={call_id}")
    assert r.status == 200
    return await r.json()


async def test_page_is_served(env):
    client, *_ = env
    r = await client.get("/")
    assert r.status == 200 and "Start call" in await r.text()


async def test_full_call(env):
    client, sfu, jobs = env
    call_id = await start_call(client)
    assert sfu.renegotiated == 1
    await wait_for(lambda: call_id in jobs.sessions)
    # setup_fnc ran before the job; LiveKit may already be warming the next process, so
    # under load the count can be 2 by now
    assert jobs.setups in (1, 2)

    # caller audio reaches the session's input
    await talk(sfu, call_id, 0.4)
    for _ in range(100):
        if (await stats(client, call_id))["inbound"]["packets"] == 20:
            break
        await asyncio.sleep(0.02)
    assert (await stats(client, call_id))["inbound"]["packets"] == 20

    # session speech leaves through the ingest socket, paced in real time
    received, reader = read_speech(sfu, call_id)
    await on_job_loop(jobs, call_id, say_tone)
    await asyncio.sleep(0.1)
    assert 28 <= len([p for p in received if any(p)]) <= 32
    assert (await stats(client, call_id))["outbound"]["frames"] >= 28

    r = await client.post("/api/hangup", json={"callId": call_id})
    assert r.status == 200
    await wait_for(
        lambda: jobs.count("shutdowns") == 1
    )  # LiveKit ran the job's shutdown
    await wait_for(
        lambda: sorted(sfu.closed) == [f"egress-{call_id}", f"ingest-{call_id}"]
    )
    reader.cancel()
    for _ in range(100):
        if (await client.get(f"/api/stats?callId={call_id}")).status == 404:
            break
        await asyncio.sleep(0.02)
    assert (await client.get(f"/api/stats?callId={call_id}")).status == 404


async def test_two_calls_at_once(env):
    client, sfu, jobs = env
    a, b = await asyncio.gather(start_call(client), start_call(client))
    assert a != b
    await wait_for(lambda: a in jobs.sessions and b in jobs.sessions)
    assert len(jobs.threads) == 2  # one LiveKit job thread per call

    # each caller reaches only their own agent
    await asyncio.gather(talk(sfu, a, 0.2), talk(sfu, b, 0.4))
    for _ in range(100):
        sa, sb = await stats(client, a), await stats(client, b)
        if (sa["inbound"]["packets"], sb["inbound"]["packets"]) == (10, 20):
            break
        await asyncio.sleep(0.02)
    assert (sa["inbound"]["packets"], sb["inbound"]["packets"]) == (10, 20)

    # both agents speak at the same time, each on its own track
    (ra, ta), (rb, tb) = read_speech(sfu, a), read_speech(sfu, b)
    await asyncio.gather(on_job_loop(jobs, a, say_tone), on_job_loop(jobs, b, say_tone))
    await asyncio.sleep(0.1)
    for received in (ra, rb):
        assert 28 <= len([p for p in received if any(p)]) <= 32

    # hanging up one leaves the other running
    await client.post("/api/hangup", json={"callId": a})
    await wait_for(lambda: jobs.count("shutdowns") == 1)
    assert (await client.get(f"/api/stats?callId={b}")).status == 200
    await client.post("/api/hangup", json={"callId": b})
    await wait_for(lambda: jobs.count("shutdowns") == 2)
    ta.cancel()
    tb.cancel()


async def test_sfu_dropping_agent_audio_ends_call(env):
    client, sfu, jobs = env
    call_id = await start_call(client)
    await wait_for(lambda: call_id in jobs.sessions)
    await sfu.ingest[call_id].close()
    await wait_for(lambda: jobs.count("shutdowns") == 1)
    await wait_for(lambda: f"egress-{call_id}" in sfu.closed)


async def test_unknown_call_is_rejected(env):
    client, *_ = env
    r = await client.post("/api/answer", json={"callId": "nope", "sdp": "x"})
    assert r.status == 404
    r = await client.get("/cf-adapter/nope/in?t=x")
    assert r.status == 403


# -- capacity --------------------------------------------------------------------------------


async def test_a_full_box_refuses_new_browser_calls_and_counts_live_ones(env):
    from shipvoice.anysfu._core.serve import CAPACITY

    client, sfu, jobs = env
    capacity = client.server.app[CAPACITY]
    capacity.max_calls = 1
    assert (await client.get("/readyz")).status == 200
    call_id = await start_call(client)
    await wait_for(lambda: call_id in jobs.sessions)
    assert capacity.running == 1 and capacity.active == 1
    assert (await client.get("/readyz")).status == 503

    # a full box opens no new Cloudflare session either
    r = await client.post("/api/publish", json={"sdp": "v=0 offer", "mid": "0"})
    assert r.status == 503 and r.headers["Retry-After"] == "10"
    assert (await r.json())["error"] == "not taking calls: max_calls"
    r = await client.post("/api/call", json={"sessionId": "s-other"})
    assert r.status == 503
    assert (await r.json())["error"] == "not taking calls: max_calls"

    await client.post("/api/hangup", json={"callId": call_id})
    await wait_for(lambda: capacity.running == 0)
    assert capacity.active == 0 and (await client.get("/readyz")).status == 200


async def test_a_call_hung_up_before_it_starts_frees_its_place(env):
    from shipvoice.anysfu._core.serve import CAPACITY

    client, *_ = env
    capacity = client.server.app[CAPACITY]
    r = await client.post("/api/publish", json={"sdp": "v=0 offer", "mid": "0"})
    session_id = (await r.json())["sessionId"]
    r = await client.post("/api/call", json={"sessionId": session_id})
    call_id = (await r.json())["callId"]
    assert capacity.active == 1 and capacity.running == 0
    await client.post("/api/hangup", json={"callId": call_id})
    assert capacity.active == 0


async def test_a_draining_box_refuses_new_calls(env):
    from shipvoice.anysfu._core.serve import CAPACITY

    client, *_ = env
    await client.server.app[CAPACITY].drain()
    r = await client.post("/api/publish", json={"sdp": "v=0 offer", "mid": "0"})
    assert r.status == 503 and (await r.json())["error"] == "not taking calls: draining"
    r = await client.post("/api/call", json={"sessionId": "s-other"})
    assert r.status == 503 and (await r.json())["error"] == "not taking calls: draining"
    assert (await client.get("/healthz")).status == 200


async def _held_call(client: TestClient) -> tuple[str, str]:
    r = await client.post("/api/publish", json={"sdp": "v=0 offer", "mid": "0"})
    session_id = (await r.json())["sessionId"]
    r = await client.post("/api/call", json={"sessionId": session_id})
    return session_id, (await r.json())["callId"]


async def test_a_call_whose_place_lapsed_is_not_started(env, monkeypatch):
    from shipvoice.anysfu._core.serve import CAPACITY

    client, _sfu, jobs = env
    capacity = client.server.app[CAPACITY]
    _, call_id = await _held_call(client)
    (held,) = capacity._reservations
    monkeypatch.setattr(held, "expires", 0.0)
    r = await client.post("/api/answer", json={"callId": call_id, "sdp": "v=0"})
    assert r.status == 503 and (await r.json())["error"] == "not taking calls: expired"
    assert call_id not in jobs.sessions and capacity.running == 0
    # the call is gone, not waiting to be answered later
    r = await client.post("/api/answer", json={"callId": call_id, "sdp": "v=0"})
    assert r.status == 404


async def test_a_call_held_before_a_drain_is_not_started_after_it(env):
    from shipvoice.anysfu._core.serve import CAPACITY

    client, _sfu, jobs = env
    capacity = client.server.app[CAPACITY]
    _, call_id = await _held_call(client)
    await capacity.drain()
    r = await client.post("/api/answer", json={"callId": call_id, "sdp": "v=0"})
    assert r.status == 503 and (await r.json())["error"] == "not taking calls: draining"
    assert call_id not in jobs.sessions and capacity.running == 0


async def test_a_call_never_answered_is_closed_when_its_place_lapses(env, monkeypatch):
    from shipvoice.anysfu.transports.cloudflare import server as cf_server

    monkeypatch.setattr(cf_server, "RESERVE_TTL_S", 0.05)
    client, *_ = env
    st = client.server.app[cf_server._STATE]
    _, call_id = await _held_call(client)
    _, t = st.calls[call_id]
    await wait_for(lambda: call_id not in st.calls)
    assert call_id not in st.held and t.closed.is_set()
