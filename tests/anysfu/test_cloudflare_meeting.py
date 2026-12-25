"""Meeting mode with a fake engine process and LiveKit's own AgentServer: people come and
go, the agent hears and speaks, and every way a meeting ends."""

import asyncio
import json
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from livekit.agents import Agent, AgentServer, AgentSession, JobContext

from shipvoice.anysfu.transports import cloudflare
from shipvoice.anysfu.transports.cloudflare.realtimekit import (
    Meeting,
    RealtimeKitAPI,
    RealtimeKitError,
    engine,
    serve_meeting,
)
from shipvoice.anysfu.transports.cloudflare.realtimekit import (
    server as meeting_server,
)
from shipvoice.anysfu.transports.cloudflare.realtimekit.meeting import HEAR_FORMAT
from shipvoice.anysfu.transports.cloudflare.realtimekit.mixer import Mixer

FAKE = str(Path(__file__).parent / "fake_rtk_engine.py")


async def until(check, timeout=5.0):
    async with asyncio.timeout(timeout):
        while not check():
            await asyncio.sleep(0.01)


def pcm(value: int, samples: int = 480) -> bytes:
    return np.full(samples, value, dtype="<i2").tobytes()


# -- mixing people ---------------------------------------------------------------------------


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def mixer():
    out: list[int] = []
    clock = Clock()
    m = Mixer(lambda piece: out.append(int(np.frombuffer(piece, "<i2")[0])), clock)
    return m, out, clock


def test_one_person_passes_straight_through(mixer):
    m, out, _ = mixer
    m.push("john", pcm(5))
    assert out == [5]


def test_two_people_are_added_up(mixer):
    m, out, _ = mixer
    m.push("john", pcm(1))  # alone so far
    for _ in range(3):
        m.push("kai", pcm(20))
        m.push("john", pcm(3))
    assert out == [1, 23, 23, 23]


def test_loud_people_clip_instead_of_wrapping(mixer):
    m, out, _ = mixer
    m.push("john", pcm(0))
    m.push("kai", pcm(30000))
    m.push("john", pcm(30000))
    assert out[-1] == 32767


def test_a_late_person_holds_the_others_up_once(mixer):
    m, out, clock = mixer
    m.push("john", pcm(1))
    m.push("kai", pcm(1))
    out.clear()
    for _ in range(12):  # kai's audio stops without a mute
        clock.now += 0.01
        m.push("john", pcm(3))
    assert len(out) == 12
    m.push("kai", pcm(20))
    m.push("john", pcm(3))
    assert out[-1] == 23


def test_a_muted_person_is_not_waited_for(mixer):
    m, out, _ = mixer
    m.push("john", pcm(1))
    m.push("kai", pcm(1))
    out.clear()
    m.push("john", pcm(3))
    m.push("john", pcm(3))
    assert m.remove("kai") is False
    assert out == [4, 3]
    assert m.remove("john") is True


# -- the agent in a meeting ------------------------------------------------------------------


class Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.started: list[tuple[str, str]] = []  # participant identity, name
        self.sessions: list[AgentSession] = []
        self.loops: list[asyncio.AbstractEventLoop] = []
        self.ctxs: list[JobContext] = []
        self.finished = 0
        self.chats: list[str] = []


class Running:
    """``serve_meeting`` as a task, with a fake engine to drive."""

    def __init__(self, *people: str, token: str = "good", empty_s: float = 0.2) -> None:
        self.jobs = Jobs()
        self.stop = asyncio.Event()
        self.meeting = Meeting([sys.executable, FAKE, *people], empty_s=empty_s)
        self.task = asyncio.create_task(
            serve_meeting(
                self._server(),
                self.meeting,
                token,
                meeting_id="0123456789",
                stop=self.stop,
            )
        )

    def _server(self) -> AgentServer:
        server, jobs = AgentServer(), self.jobs

        @server.rtc_session()
        async def entrypoint(ctx: JobContext):
            async def on_shutdown(reason: str) -> None:
                with jobs.lock:
                    jobs.finished += 1

            ctx.add_shutdown_callback(on_shutdown)
            session = AgentSession()
            await session.start(agent=Agent(instructions="test"), room=ctx.room)
            await ctx.connect()
            person = await ctx.wait_for_participant()
            with jobs.lock:
                jobs.sessions.append(session)
                jobs.loops.append(asyncio.get_running_loop())
                jobs.ctxs.append(ctx)
                jobs.started.append((person.identity, person.name))

        return server

    def tell(self, text: str) -> None:
        self.meeting.send_chat(text)

    async def ended(self) -> None:
        await asyncio.wait_for(self.task, 20)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.stop.set()
        await self.ended()


async def test_the_agent_starts_when_someone_is_there():
    async with Running() as run:
        await run.meeting.joined.wait()
        await asyncio.sleep(0.1)
        assert run.jobs.started == []
        run.tell("arrive John Doe")
        await until(lambda: run.jobs.started)
        assert run.jobs.started == [("p-0", "John Doe")]


async def test_one_job_for_everyone_who_is_there():
    async with Running("John Doe", "Kai") as run:
        await until(lambda: run.jobs.started)
        await asyncio.sleep(0.2)
        assert run.jobs.started == [("p-0", "John Doe")]
        call = run.meeting._call
        assert [p.name for p in call.people.values()] == ["John Doe", "Kai"]


async def test_the_next_people_get_a_new_job():
    async with Running("John Doe") as run:
        await until(lambda: run.jobs.started)
        run.tell("depart")
        await until(lambda: run.jobs.finished == 1)
        run.tell("arrive Kai")
        await until(lambda: len(run.jobs.started) == 2)
        assert run.jobs.started[1] == ("p-0", "Kai")
        assert not run.meeting.left.is_set()


async def test_a_short_drop_does_not_end_the_call():
    async with Running("John Doe", empty_s=1.0) as run:
        await until(lambda: run.jobs.started)
        run.tell("depart")
        await until(lambda: not run.meeting.people)
        run.tell("arrive John Doe")
        await asyncio.sleep(1.3)
        assert run.jobs.finished == 0 and len(run.jobs.started) == 1


async def test_the_agent_hears_and_speaks():
    async with Running("John Doe") as run:
        await until(lambda: run.jobs.started)
        call = run.meeting._call
        heard = []
        push = call.audio_input.push_pcm
        call.audio_input.push_pcm = lambda b, seq=0: (heard.append(b), push(b))[1]

        await run.meeting.speak(pcm(1000, 960))  # the fake engine sends it back
        await until(lambda: len(heard) == 2)
        assert b"".join(heard) == pcm(1000, 960)

        await run.meeting.speak(pcm(1000, 960))
        await until(lambda: run.meeting._played == 960)
        assert run.meeting.queued_s() == pytest.approx(0.02)


async def test_a_mute_ends_the_sentence_with_silence():
    async with Running("John Doe") as run:
        await until(lambda: run.jobs.started)
        call = run.meeting._call
        heard = []
        call.audio_input.push_pcm = lambda b, seq=0: heard.append(b)
        await run.meeting.speak(pcm(1000, 960))
        run.tell("mute")
        await until(lambda: len(heard) == 3)
        assert not any(heard[-1])
        assert HEAR_FORMAT.duration(len(heard[-1])) == 1.0


async def test_an_interruption_clears_the_engine_too():
    async with Running("John Doe") as run:
        await until(lambda: run.jobs.started)
        call, loop = run.meeting._call, run.jobs.loops[0]
        sent = []
        real = run.meeting._engine.send
        run.meeting._engine.send = lambda c: (sent.append(c), real(c))[1]
        out = call.audio_output
        run.meeting._sent, run.meeting._played = 48000, 48000 - 2400  # 50 ms not heard
        out._pushed_duration, out._sent_duration = 5.0, 1.0
        loop.call_soon_threadsafe(out.clear_buffer)
        await until(lambda: sent)
        assert sent == [{"type": "clear"}]
        assert out._sent_duration == pytest.approx(0.95)
        out._pushed_duration = 0.0


async def test_chat_reaches_the_call():
    async with Running("John Doe") as run:
        await until(lambda: run.jobs.started)
        got = []
        run.meeting._call.text.receive_chat = got.append
        run.tell("say hello George")
        await until(lambda: got)
        assert got == ["hello George"]


@pytest.mark.parametrize(("how", "reason"), [("end", "ended"), ("crash", "failed")])
async def test_the_call_ends_with_the_meeting(how, reason):
    run = Running("John Doe")
    await until(lambda: run.jobs.started)
    run.tell(how)
    await run.ended()
    assert run.meeting.reason == reason
    assert run.jobs.finished == 1


async def test_a_stuck_engine_ends_the_call(monkeypatch):
    monkeypatch.setattr(engine, "STUCK_S", 1)
    monkeypatch.setattr(engine, "EXIT_TIMEOUT_S", 0.2)
    run = Running("John Doe")
    await until(lambda: run.jobs.started)
    run.tell("hang")
    await run.ended()
    assert run.meeting.reason == "failed"
    assert run.meeting.error == "nothing from the meeting engine for 1 seconds"
    assert run.jobs.finished == 1
    assert run.meeting._engine._process.returncode is not None


async def test_the_agent_leaves_when_it_ends_the_call_itself():
    run = Running("John Doe")
    await until(lambda: run.jobs.started)
    run.jobs.loops[0].call_soon_threadsafe(run.jobs.ctxs[0].shutdown, "done")
    await run.ended()
    assert run.meeting.reason == "left"


async def test_stopping_leaves_the_meeting():
    run = Running("John Doe")
    await until(lambda: run.jobs.started)
    run.stop.set()
    await run.ended()
    assert run.meeting.reason == "left"
    assert run.jobs.finished == 1


async def test_a_refused_token_ends_it_with_the_reason():
    run = Running(token="bad")
    await run.ended()
    assert (run.meeting.reason, run.meeting.error) == ("failed", "Invalid auth token")
    assert run.jobs.started == []


# -- what the engines need -------------------------------------------------------------------


@pytest.fixture
def parts(tmp_path, monkeypatch):
    monkeypatch.setenv("RTK_PARTS_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["agent.py"])

    def install(**versions):
        for name, version in {**engine.npm_versions(), **versions}.items():
            folder = tmp_path / "node_modules" / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "package.json").write_text(json.dumps({"version": version}))

    return install


def test_the_npm_versions_are_exact():
    for version in engine.npm_versions().values():
        assert version.replace(".", "").isdigit()


def test_a_missing_or_old_install_names_the_setup_command(parts, monkeypatch):
    monkeypatch.setattr(engine, "find_node", lambda: "/bin/node")
    monkeypatch.setattr(engine, "find_chrome", lambda: "/bin/chrome")
    hint = "Run: python agent.py meeting-setup"
    with pytest.raises(SystemExit, match=hint):
        engine.engine_command("chrome")
    parts(**{"@cloudflare/realtimekit": "1.0.0"})
    with pytest.raises(SystemExit, match=hint):
        engine.engine_command("chrome")
    parts()
    assert engine.engine_command("chrome")[-1] == "/bin/chrome"
    assert engine.engine_command("node")[1].endswith("node.mjs")


def test_missing_programs_are_named(parts, monkeypatch):
    parts()
    monkeypatch.setattr(engine, "find_node", lambda: "/bin/node")
    monkeypatch.setattr(engine, "find_chrome", lambda: None)
    with pytest.raises(SystemExit, match="Google Chrome or Chromium"):
        engine.engine_command("chrome")
    engine.engine_command("node")  # needs no browser
    monkeypatch.setattr(engine, "find_node", lambda: None)
    with pytest.raises(SystemExit, match=r"Node\.js 20 or newer"):
        engine.engine_command("node")


# -- RealtimeKit's REST API ------------------------------------------------------------------


@pytest.fixture
async def rtk():
    seen = []

    async def participants(request: web.Request):
        seen.append(
            (
                request.method,
                request.path,
                request.headers["Authorization"],
                await request.json() if request.can_read_body else None,
            )
        )
        if request.headers["Authorization"] == "Bearer bad":
            return web.json_response({"success": False}, status=403)
        if "nope" in request.path:
            return web.json_response(
                {"success": False, "errors": [{"message": "No such meeting"}]},
                status=404,
            )
        return web.json_response({"success": True, "data": {"id": "a", "token": "t"}})

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", participants)
    server = TestServer(app)
    await server.start_server()
    yield str(server.make_url("")).rstrip("/"), seen
    await server.close()


async def test_adding_and_removing_the_agent(rtk):
    url, seen = rtk
    async with RealtimeKitAPI("acct", "key", "app", base_url=url) as api:
        added = await api.add_participant("m1", name="George", preset="host")
        assert added == ("a", "t")
        await api.remove_participant("m1", "a")
    base = "/accounts/acct/realtime/kit/app/meetings/m1/participants"
    body = {
        "name": "George",
        "preset_name": "host",
        "custom_participant_id": "shipvoice-agent",
    }
    assert seen == [
        ("POST", base, "Bearer key", body),
        ("DELETE", f"{base}/a", "Bearer key", None),
    ]


async def test_api_errors_say_what_to_fix(rtk):
    url, _ = rtk
    async with RealtimeKitAPI("acct", "bad", "app", base_url=url) as api:
        with pytest.raises(RealtimeKitError, match="Realtime Admin"):
            await api.add_participant("m1", name="George", preset="host")
    async with RealtimeKitAPI("acct", "key", "app", base_url=url) as api:
        with pytest.raises(RealtimeKitError, match="404: No such meeting"):
            await api.add_participant("nope", name="George", preset="host")


# -- run_app ---------------------------------------------------------------------------------


@pytest.fixture
def app(monkeypatch):
    """run_app with everything but the network and the engine's own work."""
    calls = []

    class API:
        def __init__(self, *keys):
            calls.append(keys)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def add_participant(self, meeting_id, *, name, preset):
            calls.append((meeting_id, name, preset))
            return "a", tokens[0]

        async def remove_participant(self, meeting_id, participant):
            calls.append(("removed", meeting_id, participant))

    tokens = ["good"]
    monkeypatch.setattr(meeting_server, "RealtimeKitAPI", API)
    monkeypatch.setattr(
        meeting_server,
        "engine_command",
        lambda name: [sys.executable, FAKE, "John Doe"],
    )
    monkeypatch.setattr(sys, "argv", ["agent.py"])
    for name in ("CF_ACCOUNT_ID", "CF_API_TOKEN", "RTK_APP_ID"):
        monkeypatch.setenv(name, name.lower())
    for name in ("RTK_MEETING_ID", "RTK_PRESET", "RTK_AGENT_NAME", "HEALTH_PORT"):
        monkeypatch.delenv(name, raising=False)
    server = AgentServer()

    @server.rtc_session()
    async def entrypoint(ctx: JobContext):
        session = AgentSession()
        await session.start(agent=Agent(instructions="test"), room=ctx.room)
        await ctx.connect()
        ctx.shutdown("done")

    return server, calls, tokens


def test_run_app_joins_talks_and_leaves_nothing_behind(app, monkeypatch):
    server, calls, _ = app
    monkeypatch.setenv("RTK_AGENT_NAME", "from the environment")
    cloudflare.run_app(server, mode="meeting", meeting_id="m1", agent_name="George")
    assert calls == [
        ("cf_account_id", "cf_api_token", "rtk_app_id"),
        ("m1", "George", "group_call_participant"),
        ("removed", "m1", "a"),
    ]


def test_run_app_fails_when_it_cannot_join(app):
    server, calls, tokens = app
    tokens[0] = "bad"
    with pytest.raises(SystemExit) as e:
        cloudflare.run_app(server, mode="meeting", meeting_id="m1")
    assert str(e.value) == "out of the meeting: Invalid auth token"
    assert calls[-1] == ("removed", "m1", "a")
