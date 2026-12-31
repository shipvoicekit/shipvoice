"""Video in, captions out and chat in on the Cloudflare transport, with LiveKit's own
AgentServer and an entrypoint that passes ``room_options`` as it would in a LiveKit room."""

import asyncio
import io
import threading

import aiohttp
import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer
from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext
from livekit.agents.voice.events import UserInputTranscribedEvent
from livekit.agents.voice.room_io import RoomOptions, TextInputOptions

from shipvoice.anysfu._core import JpegVideoInput, latest_frame
from shipvoice.anysfu.transports import cloudflare
from shipvoice.anysfu.transports.cloudflare import packet
from tests.anysfu.test_cloudflare_server import (
    PUBLIC,
    FakeSFU,
    on_job_loop,
    start_call,
    tone,
    wait_for,
)

# Pillow comes with the cloudflare extra; the Daily job runs these tests without it.
Image = pytest.importorskip("PIL.Image")


class MediaSFU(FakeSFU):
    """The fake SFU, also taking a video publication and dialing its JPEG adapter."""

    def __init__(self) -> None:
        super().__init__()
        self.video: dict[str, aiohttp.ClientWebSocketResponse] = {}
        self.published: list[list[dict]] = []

    async def publish_tracks(self, session_id, offer_sdp, tracks):
        self.published.append(tracks)
        return {"type": "answer", "sdp": "v=0 answer"}

    async def adapter_egress(self, session_id, track_name, endpoint, *, codec="pcm"):
        if codec == "pcm":
            return await super().adapter_egress(session_id, track_name, endpoint)
        assert (session_id, track_name, codec) == ("browser-session", "video", "jpeg")
        url, call_id = self._dial(endpoint)
        self.video[call_id] = await self.http.ws_connect(url)
        return f"video-{call_id}"


class Seen:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.sessions: dict[str, tuple[AgentSession, asyncio.AbstractEventLoop]] = {}
        self.chats: list[str] = []


def make_server(seen: Seen, options: RoomOptions) -> AgentServer:
    server = AgentServer()

    async def on_text(session: AgentSession, ev) -> None:
        with seen.lock:
            seen.chats.append(ev.text)

    if options.text_input is not False:
        options.text_input = TextInputOptions(text_input_cb=on_text)

    @server.rtc_session()
    async def entrypoint(ctx: JobContext):
        session = AgentSession()
        await session.start(
            agent=Agent(instructions="test"), room=ctx.room, room_options=options
        )
        await ctx.connect()
        with seen.lock:
            seen.sessions[ctx.job.room.name] = (session, asyncio.get_running_loop())

    return server


async def make_env(options: RoomOptions):
    seen = Seen()
    sfu = MediaSFU()
    app = cloudflare.create_app(make_server(seen, options), public_url=PUBLIC, sfu=sfu)
    client = TestClient(TestServer(app))
    await client.start_server()
    sfu.base = str(client.make_url("")).rstrip("/").replace("http://", "ws://")
    return client, sfu, seen


@pytest.fixture
async def env():
    client, sfu, seen = await make_env(RoomOptions(video_input=True))
    yield client, sfu, seen
    await client.close()
    await sfu.http.close()


def jpeg(width: int, height: int, color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="JPEG")
    return buf.getvalue()


async def share_video(client, call_id: str) -> None:
    r = await client.post(
        "/api/video", json={"callId": call_id, "sdp": "v=0 offer", "mid": "1"}
    )
    assert r.status == 200, await r.text()
    assert (await r.json())["answer"]["type"] == "answer"


async def send_frame(sfu: MediaSFU, call_id: str, data: bytes) -> None:
    await wait_for(
        lambda: call_id in sfu.video
    )  # the adapter is made after /api/video replies
    await sfu.video[call_id].send_bytes(
        packet.encode(packet.Packet(payload=data, timestamp=9000))
    )


async def test_video_reaches_the_session(env):
    client, sfu, seen = env
    call_id = await start_call(client)
    await wait_for(lambda: call_id in seen.sessions)
    await share_video(client, call_id)
    assert sfu.published[-1] == [
        {"location": "local", "mid": "1", "trackName": "video"}
    ]
    await wait_for(lambda: list(sfu.video) == [call_id])
    await share_video(
        client, call_id
    )  # sharing again (camera <-> screen) adds no adapter
    await asyncio.sleep(0.05)
    assert list(sfu.video) == [call_id]

    async def first_frame(session: AgentSession):
        assert isinstance(session.input.video, JpegVideoInput)
        frame = await asyncio.wait_for(session.input.video.__anext__(), 5)
        return frame.width, frame.height, frame.type

    reader = on_job_loop(seen, call_id, first_frame)
    await asyncio.sleep(0.05)
    await send_frame(sfu, call_id, jpeg(64, 48))
    assert await reader == (64, 48, rtc.VideoBufferType.RGBA)

    # the newest frame wins, also for agents that read it themselves
    await send_frame(sfu, call_id, jpeg(32, 24))

    async def newest(session):
        frame = latest_frame(session)
        return frame and (frame.width, frame.height)

    for _ in range(100):
        if await on_job_loop(seen, call_id, newest) == (32, 24):
            break
        await asyncio.sleep(0.02)
    assert await on_job_loop(seen, call_id, newest) == (32, 24)

    await send_frame(sfu, call_id, b"not a jpeg")  # dropped, the call goes on
    await client.post("/api/hangup", json={"callId": call_id})
    await wait_for(lambda: f"video-{call_id}" in sfu.closed)


async def test_video_is_off_unless_room_options_turn_it_on():
    client, sfu, seen = await make_env(RoomOptions())
    try:
        call_id = await start_call(client)
        await wait_for(lambda: call_id in seen.sessions)
        await share_video(client, call_id)
        await send_frame(sfu, call_id, jpeg(16, 16))

        async def check(session):
            frame = latest_frame(session)
            return session.input.video, frame and frame.width

        for _ in range(100):
            if (await on_job_loop(seen, call_id, check))[1] == 16:
                break
            await asyncio.sleep(0.02)
        # as in a LiveKit room: no video input, but latest_frame() still sees the camera
        assert await on_job_loop(seen, call_id, check) == (None, 16)
        await client.post("/api/hangup", json={"callId": call_id})
    finally:
        await client.close()
        await sfu.http.close()


async def read_events(ws, until, timeout=8.0) -> list[dict]:
    events: list[dict] = []

    async def read():
        async for msg in ws:
            events.append(msg.json())
            if until(events):
                return

    await asyncio.wait_for(read(), timeout)
    return events


async def test_captions_state_and_chat(env):
    client, sfu, seen = env
    call_id = await start_call(client)
    await wait_for(lambda: call_id in seen.sessions)
    ws = await client.ws_connect(f"/api/events?callId={call_id}")

    # the user's words, as STT reports them
    async def user_speaks(session: AgentSession):
        for text, final in (("what is", False), ("what is on my screen", True)):
            session.emit(
                "user_input_transcribed",
                UserInputTranscribedEvent(transcript=text, is_final=final),
            )

    await on_job_loop(seen, call_id, user_speaks)
    events = await read_events(ws, lambda ev: any(e.get("final") for e in ev))
    user = [e for e in events if e["type"] == "transcription"]
    assert [(e["role"], e["text"], e["final"]) for e in user] == [
        ("user", "what is", False),
        ("user", "what is on my screen", True),
    ]
    assert len({e["id"] for e in user}) == 1  # one segment

    # the agent's words, timed to its speech, and its state
    async def agent_says(session: AgentSession):
        async def speech():
            yield rtc.AudioFrame(
                data=tone(0.6, 1),
                sample_rate=48000,
                num_channels=1,
                samples_per_channel=28800,
            )

        handle = session.say("a red square", audio=speech(), add_to_chat_ctx=False)
        await asyncio.wait_for(handle.wait_for_playout(), 5)

    speaking = asyncio.ensure_future(on_job_loop(seen, call_id, agent_says))
    events = await read_events(
        ws, lambda ev: any(e.get("role") == "agent" and e.get("final") for e in ev)
    )
    await speaking
    agent = [e for e in events if e.get("role") == "agent"]
    assert agent[-1]["text"].strip() == "a red square" and agent[-1]["final"]
    assert {"type": "state", "state": "speaking"} in events

    # chat goes to room_options.text_input's callback, and is echoed to the page
    await ws.send_json({"type": "chat", "text": "  hello agent  "})
    events = await read_events(ws, lambda ev: any(e["type"] == "chat" for e in ev))
    assert {"type": "chat", "role": "user", "text": "hello agent"} in events
    await wait_for(lambda: seen.chats == ["hello agent"])

    await client.post("/api/hangup", json={"callId": call_id})
    msg = await asyncio.wait_for(
        ws.receive(), 5
    )  # the server closes the page's channel
    while msg.type == aiohttp.WSMsgType.TEXT:
        msg = await asyncio.wait_for(ws.receive(), 5)
    assert msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)


async def test_events_need_a_live_call(env):
    client, *_ = env
    r = await client.get("/api/events?callId=nope")
    assert r.status == 404
    r = await client.post("/api/video", json={"callId": "nope", "sdp": "x", "mid": "1"})
    assert r.status == 404


async def test_no_captions_when_text_output_is_off():
    client, sfu, seen = await make_env(RoomOptions(text_output=False, text_input=False))
    try:
        call_id = await start_call(client)
        await wait_for(lambda: call_id in seen.sessions)
        ws = await client.ws_connect(f"/api/events?callId={call_id}")

        async def user_speaks(session: AgentSession):
            session.emit(
                "user_input_transcribed",
                UserInputTranscribedEvent(transcript="hi", is_final=True),
            )
            return session.output.transcription

        assert await on_job_loop(seen, call_id, user_speaks) is None
        await ws.send_json({"type": "chat", "text": "ignored"})
        with pytest.raises(asyncio.TimeoutError):
            await read_events(
                ws, lambda ev: any(e["type"] != "state" for e in ev), timeout=0.5
            )
        await client.post("/api/hangup", json={"callId": call_id})
    finally:
        await client.close()
        await sfu.http.close()


def test_decode_jpeg_gives_rgba():
    from shipvoice.anysfu._core.video import decode_jpeg

    frame = decode_jpeg(jpeg(8, 4, (0, 0, 255)))
    pixels = np.frombuffer(frame.data, dtype=np.uint8).reshape(4, 8, 4)
    assert (frame.width, frame.height) == (8, 4)
    assert pixels[..., 2].mean() > 200 and pixels[..., 3].min() == 255


def test_frames_too_large_or_not_jpeg_are_dropped_before_decoding():
    from shipvoice.anysfu._core.video import decode_jpeg

    with pytest.raises(ValueError, match="size limit"):
        decode_jpeg(jpeg(4000, 3000))
    png = io.BytesIO()
    Image.new("RGB", (8, 4)).save(png, format="PNG")
    with pytest.raises(OSError):  # Pillow cannot identify it as a JPEG
        decode_jpeg(png.getvalue())
    video = JpegVideoInput()
    video.push_jpeg(jpeg(4000, 3000))
    assert video.latest is None and video.frames == 0
    video.push_jpeg(jpeg(1920, 1080))
    assert video.frames == 1


async def test_video_adapter_waits_for_the_first_frames(monkeypatch):
    """A just-published track has no frames yet: Cloudflare says so, and we try again."""
    from shipvoice.anysfu.transports.cloudflare import transport as cf_transport
    from shipvoice.anysfu.transports.cloudflare.api import CloudflareError

    monkeypatch.setattr(cf_transport, "VIDEO_RETRY_S", 0)

    class SlowSFU:
        def __init__(self, empty: int, error: str = "empty_track_error") -> None:
            self.calls, self.empty, self.error = 0, empty, error

        async def adapter_egress(
            self, session_id, track_name, endpoint, *, codec="pcm"
        ):
            self.calls += 1
            if self.calls <= self.empty:
                raise CloudflareError(f"503: {{'errorCode': '{self.error}'}}", 503)
            return "video-adapter"

    sfu = SlowSFU(empty=3)
    adapters = cf_transport.CloudflareAdapters(sfu, "https://example.test")
    t = cf_transport.CloudflareTransport(sfu)
    await adapters.connect_video(t, "browser-session", "video")
    assert (sfu.calls, t.adapters[-1], t.video_track) == (
        4,
        "video-adapter",
        "browser-session/video",
    )

    # any other error is not retried, and a later share may try again
    sfu = SlowSFU(empty=1, error="internal_error")
    adapters = cf_transport.CloudflareAdapters(sfu, "https://example.test")
    t = cf_transport.CloudflareTransport(sfu)
    with pytest.raises(CloudflareError):
        await adapters.connect_video(t, "browser-session", "video")
    assert (sfu.calls, t.video_track) == (1, None)


def test_with_latest_frame_sends_one_picture_per_reply():
    from livekit.agents import llm

    from shipvoice.anysfu._core import with_latest_frame
    from shipvoice.anysfu._core.video import EARLIER_FRAME, decode_jpeg

    frame = decode_jpeg(jpeg(1280, 720))
    ctx = llm.ChatContext()
    ctx.add_message(
        role="user", content=["first", llm.ImageContent(image=frame)]
    )  # old code
    ctx.add_message(role="assistant", content="a reply")
    ctx.add_message(role="user", content="what is this?")

    sent = with_latest_frame(ctx, frame, max_size=512, detail="low")
    images = [
        (i, c)
        for i, m in enumerate(sent.items)
        for c in m.content
        if isinstance(c, llm.ImageContent)
    ]
    assert len(images) == 1 and images[0][0] == 2  # only on the newest user message
    image = images[0][1]
    assert (image.inference_width, image.inference_height, image.inference_detail) == (
        512,
        512,
        "low",
    )
    assert sent.items[0].content == ["first", EARLIER_FRAME]
    # the session's own history is untouched
    assert ctx.items[2].content == ["what is this?"]
    assert isinstance(ctx.items[0].content[1], llm.ImageContent)

    # no frame: nothing added; small frames are not scaled up
    assert with_latest_frame(ctx, None).items[2].content == ["what is this?"]
    small = with_latest_frame(ctx, decode_jpeg(jpeg(320, 240)), max_size=512)
    assert small.items[2].content[1].inference_width is None
