"""The Daily transport against a fake daily-python SDK and LiveKit's own AgentServer.

The fake CallClient answers every call and sends every event from another thread, as
daily-python does. No network and no daily-python install needed.
"""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext

import shipvoice.anysfu.transports.daily.server as daily_server
import shipvoice.anysfu.transports.daily.transport as tr
from shipvoice.anysfu.transports import daily
from shipvoice.anysfu.transports.daily import AGENT_FORMAT, CALLER_FORMAT, Room

ROOM = "https://example.daily.co/room1"


class FakeSDK:
    """Stands in for the ``daily`` module and records what happens, in order."""

    def __init__(self) -> None:
        self.log: list[str] = []
        self.clients: list[FakeClient] = []
        self.initialised = False
        self.remove_bot_after_join = False
        sdk = self

        class EventHandler:
            pass

        class CustomAudioSource:
            def __init__(self, rate: int, channels: int) -> None:
                self.rate, self.channels, self.written = rate, channels, []

            def write_frames(self, pcm: bytes, completion=None) -> int:
                self.written.append(pcm)
                if completion:
                    completion(len(pcm) // 2)
                return len(pcm) // 2

        class CustomAudioTrack:
            def __init__(self, source) -> None:
                self.source, self.id = source, "mic-track"

        class Daily:
            @staticmethod
            def init() -> None:
                sdk.initialised = True
                sdk.log.append("init")

            @staticmethod
            def deinit() -> None:
                alive = [c for c in sdk.clients if not c.released]
                sdk.log.append(f"deinit(alive={len(alive)})")
                sdk.initialised = False

        self.EventHandler = EventHandler
        self.CustomAudioSource = CustomAudioSource
        self.CustomAudioTrack = CustomAudioTrack
        self.Daily = Daily
        self.CallClient = lambda event_handler: FakeClient(self, event_handler)


class FakeClient:
    def __init__(self, sdk: FakeSDK, events) -> None:
        assert sdk.initialised, "CallClient created before Daily.init()"
        self.sdk, self.events = sdk, events
        self.renderers: dict[str, tuple] = {}
        self.join_settings: dict = {}
        self.profiles: dict = {}
        self.released = False
        sdk.clients.append(self)

    def later(self, fn, *args) -> None:
        threading.Thread(target=fn, args=args).start()

    def set_user_name(self, name: str) -> None:
        self.name = name

    def update_subscription_profiles(self, profiles: dict) -> None:
        self.profiles = profiles

    def join(
        self, url, meeting_token=None, client_settings=None, completion=None
    ) -> None:
        self.sdk.log.append("join")
        self.token, self.join_settings = meeting_token, client_settings or {}
        self.later(completion, {"meetingSession": {"id": "s1"}}, None)
        self.later(self.events.on_call_state_updated, "joined")
        if self.sdk.remove_bot_after_join:
            self.remove_bot()

    def remove_bot(self) -> None:
        """What Daily does when the room expires: the bot is out without asking."""
        self.later(self.events.on_call_state_updated, "left")

    def participants(self) -> dict:
        return {"local": {"id": "bot", "info": {"isLocal": True}}}

    def set_audio_renderer(
        self, pid, cb, audio_source, sample_rate, callback_interval_ms
    ):
        self.renderers[pid] = (cb, audio_source, sample_rate, callback_interval_ms)

    def leave(self, completion=None) -> None:
        self.sdk.log.append("leave")
        self.later(self.events.on_call_state_updated, "left")
        self.later(completion, None)

    def release(self) -> None:
        assert self.sdk.initialised, "release() after Daily.deinit()"
        self.sdk.log.append("release")
        self.released = True

    # what a person in the room does
    def person_joins(self, pid: str, name: str = "Ada") -> None:
        self.later(
            self.events.on_participant_joined, {"id": pid, "info": {"userName": name}}
        )

    def person_leaves(self, pid: str) -> None:
        self.later(self.events.on_participant_left, {"id": pid, "info": {}}, "leftCall")

    def person_speaks(self, pid: str, seconds: float) -> None:
        cb = self.renderers[pid][0]
        n = CALLER_FORMAT.frame_samples
        tone = (
            (np.sin(np.arange(n) * 2 * np.pi * 300 / 16000) * 8000)
            .astype("<i2")
            .tobytes()
        )

        def speak() -> None:
            for _ in range(int(seconds / 0.02)):
                cb(pid, SimpleNamespace(audio_frames=tone), "microphone")

        self.later(speak)


class FakeREST:
    def __init__(self) -> None:
        self.created: list[str] = []
        self.deleted: list[str] = []
        self.tokens: list[tuple[str, bool]] = []

    async def create_room(self, *, ttl_s: int = 0, max_participants: int = 4) -> Room:
        self.created.append("room1")
        return Room(name="room1", url=ROOM)

    async def meeting_token(
        self, room: str, *, user_name: str, owner: bool = False, **_
    ) -> str:
        self.tokens.append((user_name, owner))
        return f"tok-{user_name}"

    async def delete_room(self, room: str) -> None:
        self.deleted.append(room)

    async def aclose(self) -> None:
        pass


@pytest.fixture
def fake_sdk(monkeypatch):
    sdk = FakeSDK()
    monkeypatch.setattr(tr, "_sdk", sdk)
    return sdk


class Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.sessions: dict[str, tuple[AgentSession, asyncio.AbstractEventLoop]] = {}
        self.callers: dict[str, str] = {}
        self.shutdowns = 0


def agent_server(jobs: Jobs) -> AgentServer:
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
        caller = next(iter(ctx.room.remote_participants.values()))
        with jobs.lock:
            jobs.sessions[ctx.job.room.name] = (session, asyncio.get_running_loop())
            jobs.callers[ctx.job.room.name] = caller.identity

    return server


async def wait_for(cond, timeout: float = 10.0) -> None:
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met")


async def start_room(fake_sdk: FakeSDK, rest: FakeREST, jobs: Jobs, **kw):
    fake_sdk.Daily.init()  # run_app does this before serve_room
    stop = asyncio.Event()
    task = asyncio.create_task(
        daily.serve_room(agent_server(jobs), rest, stop=stop, **kw)
    )
    await wait_for(lambda: fake_sdk.clients and "join" in fake_sdk.log)
    return fake_sdk.clients[0], stop, task


async def say_tone(session: AgentSession) -> None:
    n = 14400  # 0.6 s at 24 kHz
    data = (
        (np.sin(np.arange(n) * 2 * np.pi * 300 / 24000) * 8000).astype("<i2").tobytes()
    )

    async def speech():
        yield rtc.AudioFrame(
            data=data, sample_rate=24000, num_channels=1, samples_per_channel=n
        )

    handle = session.say("hello", audio=speech(), add_to_chat_ctx=False)
    await asyncio.wait_for(handle.wait_for_playout(), 5)


# -- tests -------------------------------------------------------------------------------


def test_missing_daily_python_says_how_to_install(monkeypatch):
    monkeypatch.setattr(tr, "_sdk", None)
    with pytest.raises(ImportError, match=r"shipvoice\[daily\]"):
        tr.sdk()


async def test_bot_joins_audio_only(fake_sdk):
    fake_sdk.Daily.init()
    bot = tr.DailyBot(ROOM, "tok", lambda *_: None)
    await bot.join()
    s = bot.client.join_settings
    assert s["inputs"]["camera"] is False
    assert s["inputs"]["microphone"]["settings"]["customTrack"]["id"] == "mic-track"
    assert s["publishing"] == {"camera": False, "microphone": True}
    assert bot.client.profiles["base"]["camera"] == "unsubscribed"
    assert bot.client.profiles["base"]["microphone"] == "subscribed"
    await bot.leave()


async def test_one_job_per_person_with_audio_both_ways(fake_sdk):
    rest, jobs = FakeREST(), Jobs()
    client, stop, task = await start_room(fake_sdk, rest, jobs)
    assert rest.tokens == [("agent", True), ("guest", False)]
    assert client.token == "tok-agent"

    client.person_joins("p1-aaaaaaaa", "Ada")
    await wait_for(lambda: "daily-p1-aaaaa" in jobs.sessions)
    name = "daily-p1-aaaaa"
    assert jobs.callers[name] == "Ada"
    cb, source, rate, interval = client.renderers["p1-aaaaaaaa"]
    assert (source, rate, interval) == ("microphone", 16000, 20)
    transport = cb.__self__  # the renderer is the person's DailyTransport.on_audio

    # the person's microphone reaches the agent, from Daily's thread
    client.person_speaks("p1-aaaaaaaa", 0.4)
    await wait_for(lambda: transport.stats.inbound.packets == 20)

    # the agent's speech goes out through the bot's microphone, paced in real time
    session, loop = jobs.sessions[name]
    await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(say_tone(session), loop))
    written = [f for f in transport._mic.written if any(f)]
    assert 28 <= len(written) <= 32
    assert all(len(f) == AGENT_FORMAT.frame_bytes for f in written)

    # a second person while the call is live is left alone
    client.person_joins("p2-bbbbbbbb", "Bob")
    await asyncio.sleep(0.2)
    assert "p2-bbbbbbbb" not in client.renderers

    # leaving ends the job the way LiveKit ends one
    client.person_leaves("p1-aaaaaaaa")
    await wait_for(lambda: jobs.shutdowns == 1)

    # the next person gets their own job
    client.person_joins("p3-cccccccc", "Cy")
    await wait_for(lambda: "daily-p3-ccccc" in jobs.sessions)

    stop.set()
    await asyncio.wait_for(task, 20)
    await wait_for(lambda: jobs.shutdowns == 2)
    assert fake_sdk.log[-2:] == ["leave", "release"]
    assert rest.deleted == ["room1"]


async def test_bot_removed_by_daily_ends_calls_and_returns(fake_sdk):
    rest, jobs = FakeREST(), Jobs()
    client, _stop, task = await start_room(fake_sdk, rest, jobs)
    client.person_joins("p1-aaaaaaaa")
    await wait_for(lambda: jobs.sessions)

    client.remove_bot()  # the room expired
    await asyncio.wait_for(task, 20)  # returns without anyone setting stop
    await wait_for(lambda: jobs.shutdowns == 1)
    assert "leave" not in fake_sdk.log  # we are already out; nothing to leave
    assert fake_sdk.log[-1] == "release"
    assert rest.deleted == ["room1"]


async def test_a_room_we_did_not_create_is_kept(fake_sdk):
    rest, jobs = FakeREST(), Jobs()
    _client, stop, task = await start_room(fake_sdk, rest, jobs, room_url=ROOM + "/")
    stop.set()
    await asyncio.wait_for(task, 20)
    assert rest.created == [] and rest.deleted == []


@pytest.mark.parametrize("removed", [True, False])
def test_run_app_cleans_up_in_order(fake_sdk, monkeypatch, removed):
    """Daily.init first; leave (unless removed) and release; Daily.deinit last, no client alive."""
    rest = FakeREST()
    monkeypatch.setattr(daily_server, "DailyREST", lambda key: rest)
    monkeypatch.setattr("sys.argv", ["agent.py"])
    if removed:
        fake_sdk.remove_bot_after_join = True
    else:
        # Ctrl-C: interrupt once the bot is in
        def interrupt() -> None:
            import os
            import signal
            import time

            for _ in range(500):
                if "join" in fake_sdk.log:
                    break
                time.sleep(0.01)
            time.sleep(0.3)
            os.kill(os.getpid(), signal.SIGINT)

        threading.Thread(target=interrupt, daemon=True).start()

    daily.run_app(agent_server(Jobs()), api_key="key")

    expected = ["init", "join", "release", "deinit(alive=0)"]
    if not removed:
        expected.insert(2, "leave")
    assert fake_sdk.log == expected
    assert rest.deleted == ["room1"]


async def test_a_full_or_draining_box_starts_no_job_and_serves_health(
    fake_sdk, unused_tcp_port
):
    import aiohttp

    from shipvoice.anysfu._core.capacity import Capacity

    rest, jobs = FakeREST(), Jobs()
    server = agent_server(jobs)
    capacity = Capacity(server, max_calls=1)
    fake_sdk.Daily.init()
    stop = asyncio.Event()
    task = asyncio.create_task(
        daily.serve_room(
            server, rest, stop=stop, capacity=capacity, health_port=unused_tcp_port
        )
    )
    await wait_for(lambda: fake_sdk.clients and "join" in fake_sdk.log)
    client = fake_sdk.clients[0]
    client.person_joins("p1-aaaaaaaa", "Ada")
    await wait_for(lambda: capacity.running == 1)
    async with aiohttp.ClientSession() as http:
        base = f"http://127.0.0.1:{unused_tcp_port}"
        assert (await http.get(f"{base}/healthz")).status == 200
        assert (await http.get(f"{base}/readyz")).status == 503  # one call is the cap

        client.person_leaves("p1-aaaaaaaa")
        await wait_for(lambda: capacity.running == 0)
        drained = asyncio.create_task(capacity.drain())
        await asyncio.wait_for(drained, 1)
        client.person_joins("p3-cccccccc", "Cy")
        await asyncio.sleep(0.3)
        assert "daily-p3-ccccc" not in jobs.sessions  # draining: no new job
        assert capacity.refused["draining"] == 1
        assert (await http.get(f"{base}/readyz")).status == 503
    stop.set()
    await asyncio.wait_for(task, 20)
