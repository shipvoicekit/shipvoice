"""QueueTask in a real AgentSession, over a room that is not there."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any

import pytest
from livekit import rtc
from livekit.agents import Agent, AgentSession
from livekit.agents.voice import io

from shipvoice.queue import Queue, QueueTask, _queue, _task
from shipvoice.queue._store import Call, SQLiteStore


class Room(rtc.EventEmitter):
    name = "room-a"

    def __init__(self, caller: Any) -> None:
        super().__init__()
        self.remote_participants = {caller.identity: caller}

    def hang_up(self, identity: str = "sip_1") -> None:
        gone = self.remote_participants.pop(identity)
        self.emit("participant_disconnected", gone)


class Job:
    """The part of a JobContext the queue uses."""

    def __init__(self) -> None:
        self.caller = SimpleNamespace(
            identity="sip_1",
            name="John Doe",
            attributes={"sip.phoneNumber": "+14165550134"},
        )
        self.job = SimpleNamespace(id="job-1")
        self.room = Room(self.caller)
        self.on_shutdown: list[Any] = []

    def is_fake_job(self) -> bool:
        return False

    async def wait_for_participant(self) -> Any:
        return self.caller

    def add_shutdown_callback(self, callback: Any) -> None:
        self.on_shutdown.append(callback)

    async def shut_down(self) -> None:
        for callback in self.on_shutdown:
            await callback()


class Player:
    playing = 0

    async def start(self, *, room: Any) -> None:
        pass

    def play(self, audio: Any, *, loop: bool) -> None:
        Player.playing += 1

    async def aclose(self) -> None:
        Player.playing -= 1


class FrontDesk(Agent):
    def __init__(self, queue: Queue) -> None:
        super().__init__(instructions="Greet callers.")
        self.queue = queue
        self.wait: QueueTask | None = None
        self.answer: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.music_at_answer = -1

    async def on_enter(self) -> None:
        self.wait = QueueTask(self.queue)
        try:
            got = await self.wait
        except BaseException as error:
            self.answer.set_exception(error)
            raise
        self.music_at_answer = Player.playing
        self.answer.set_result(got)


@pytest.fixture
def job(monkeypatch) -> Job:
    made = Job()
    Player.playing = 0
    monkeypatch.setattr(_task, "get_job_context", lambda: made)
    monkeypatch.setattr(_task, "BackgroundAudioPlayer", Player)
    monkeypatch.setattr(_task, "POLL_S", 0.02)
    monkeypatch.setattr(_queue, "RENEW_S", 0.02)
    return made


@pytest.fixture
def told(monkeypatch) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        _queue.Webhooks, "emit", lambda self, event, **f: events.append((event, f))
    )
    return events


@pytest.fixture
def queue(tmp_path) -> Queue:
    return Queue("front-desk", seats=1, url=f"sqlite:///{tmp_path / 'q.db'}")


async def fill(queue: Queue) -> SQLiteStore:
    """Somebody else has the only seat."""
    store = SQLiteStore(queue.name, 1, _path(queue))
    await store.step(Call("other"), "t", join=True)
    return store


def _path(queue: Queue) -> Any:
    from pathlib import Path

    assert queue.url
    return Path(queue.url.removeprefix("sqlite:///"))


async def until(check: Any) -> None:
    ends = time.monotonic() + 5
    while not (found := check()) or (asyncio.iscoroutine(found) and not await found):
        assert time.monotonic() < ends, "it never happened"
        await asyncio.sleep(0.01)


async def states(queue: Queue) -> dict[str, str]:
    store = SQLiteStore(queue.name, 1, _path(queue))
    return {e.call.id: e.state for e in await store.entries()}


async def test_a_free_seat_is_taken_at_once_and_kept(job, queue, told):
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        assert await asyncio.wait_for(agent.answer, 5) is True
        assert agent.wait and agent.wait.outcome == "seated"
        assert Player.playing == 0
        assert await states(queue) == {"job-1": "seated"}
    await job.shut_down()
    assert await states(queue) == {}
    assert [event for event, _ in told] == ["call.seated", "call.left"]
    assert told[0][1]["caller"] == {
        "identity": "sip_1",
        "name": "John Doe",
        "number": "+14165550134",
    }
    assert told[1][1]["reason"] == "finished"


async def test_a_caller_holds_until_the_seat_is_free(job, queue, told):
    other = await fill(queue)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        await until(lambda: Player.playing == 1)
        assert not agent.answer.done()
        assert isinstance(session.current_agent, QueueTask)
        await other.leave("other", "t")
        assert await asyncio.wait_for(agent.answer, 5) is True
        # The music is off before the agent greets.
        assert agent.music_at_answer == 0
        assert session.current_agent is agent
    await job.shut_down()
    assert [event for event, _ in told] == ["call.waiting", "call.seated", "call.left"]
    assert told[0][1]["position"] == 1


async def test_hanging_up_on_hold_is_false_and_frees_the_place(job, queue, told):
    await fill(queue)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        await until(lambda: Player.playing == 1)
        job.room.hang_up()
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "hung_up"
    await job.shut_down()
    assert await states(queue) == {"other": "seated"}
    assert told[-1][0] == "call.left" and told[-1][1]["reason"] == "hung_up"


async def test_a_session_that_closes_on_hold_does_not_raise(job, queue):
    await fill(queue)
    session = AgentSession()
    await session.start(agent := FrontDesk(queue))
    await until(lambda: Player.playing == 1)
    await asyncio.wait_for(session.aclose(), 5)
    assert await asyncio.wait_for(agent.answer, 5) is False
    await job.shut_down()
    assert Player.playing == 0
    assert await states(queue) == {"other": "seated"}


async def test_hanging_up_mid_call_frees_the_seat_before_the_job_ends(job, queue):
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        assert await asyncio.wait_for(agent.answer, 5) is True
        job.room.hang_up()

        async def free() -> bool:
            return await states(queue) == {}

        await until(free)
        await asyncio.sleep(0.1)  # and no renewal puts it back
        assert await states(queue) == {}
    await job.shut_down()


async def test_someone_else_leaving_the_room_changes_nothing(job, queue):
    job.room.remote_participants["kai"] = SimpleNamespace(identity="kai")
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        assert await asyncio.wait_for(agent.answer, 5) is True
        job.room.hang_up("kai")
        await asyncio.sleep(0.05)
        assert await states(queue) == {"job-1": "seated"}
    await job.shut_down()


async def test_a_full_line_and_a_long_wait_end_the_hold(job, queue, told):
    await fill(queue)
    queue.max_waiting = 0
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "full"
        queue.max_waiting, queue.max_wait = 5, 0.1
        session.update_agent(second := FrontDesk(queue))
        assert await asyncio.wait_for(second.answer, 5) is False
        assert second.wait and second.wait.outcome == "timed_out"
        assert Player.playing == 0
    await job.shut_down()
    assert [event for event, _ in told] == ["queue.full", "call.waiting", "call.left"]
    assert told[-1][1]["reason"] == "timed_out"


async def test_a_second_agent_in_the_call_finds_the_seat_it_has(job, queue):
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        assert await asyncio.wait_for(agent.answer, 5) is True
        session.update_agent(second := FrontDesk(queue))
        assert await asyncio.wait_for(second.answer, 5) is True
        assert await states(queue) == {"job-1": "seated"}
    await job.shut_down()


async def test_a_store_that_fails_ends_no_call_and_lets_nobody_in(
    job, queue, monkeypatch
):
    down = True
    real = SQLiteStore.step

    async def step(self: Any, *args: Any, **kwargs: Any) -> Any:
        if down:
            raise ConnectionError("redis://:secret@host")
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(SQLiteStore, "step", step)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.1)
        assert not agent.answer.done()
        down = False
        assert await asyncio.wait_for(agent.answer, 5) is True
        # Down for longer than the lease while they talk: the seat comes back.
        down = True
        await SQLiteStore(queue.name, 1, _path(queue)).leave("job-1", _token(job))
        await asyncio.sleep(0.1)
        down = False

        async def back() -> bool:
            return await states(queue) == {"job-1": "seated"}

        await until(back)
        assert agent.answer.result() is True
    await job.shut_down()


def _token(job: Job) -> str:
    return job.on_shutdown[0].__self__._token


async def test_a_store_of_your_own_holds_the_line_and_each_call_closes_its_own(
    job, tmp_path
):
    opened: list[tuple[str, int]] = []
    closed: list[object] = []

    class Mine(SQLiteStore):
        def __init__(self, name: str, seats: int) -> None:
            opened.append((name, seats))
            super().__init__(name, seats, tmp_path / "mine.db")

        async def aclose(self) -> None:
            closed.append(self)

    queue = Queue("front-desk", seats=1, store=Mine)
    assert opened == []
    other = Mine("front-desk", 1)
    await other.step(Call("other"), "t", join=True)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        await until(lambda: Player.playing == 1)
        await other.leave("other", "t")
        assert await asyncio.wait_for(agent.answer, 5) is True
        assert closed == []
    await job.shut_down()
    assert opened == [("front-desk", 1)] * 2
    assert len(closed) == 1 and closed != [other]
    assert await other.entries() == []


def test_a_url_and_a_store_together_are_refused():
    with pytest.raises(ValueError, match="not both"):
        Queue("q", seats=1, url="sqlite:///q.db", store=lambda name, seats: None)


async def test_a_broken_sentence_keeps_the_caller_and_the_microphone_comes_back(
    job, queue
):
    other = await fill(queue)

    def broken(position: int) -> str:
        raise ZeroDivisionError

    queue.announce = broken
    heard: list[str] = []

    class Microphone(io.AudioInput):
        def __init__(self) -> None:
            super().__init__(label="test")

        async def __anext__(self) -> rtc.AudioFrame:
            await asyncio.Event().wait()
            raise StopAsyncIteration

        def on_attached(self) -> None:
            heard.append("on")

        def on_detached(self) -> None:
            heard.append("off")

    async with AgentSession(tts=_tts()) as session:
        session.input.audio = Microphone()
        await session.start(agent := FrontDesk(queue))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.05)
        assert heard == ["on", "off"]
        await other.leave("other", "t")
        assert await asyncio.wait_for(agent.answer, 5) is True
        assert heard == ["on", "off", "on"]
    await job.shut_down()


async def test_a_wrong_address_is_raised_not_waited_out(job, queue):
    queue.url = "http://example.com"
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        with pytest.raises(ValueError, match="redis://"):
            await asyncio.wait_for(agent.answer, 5)
        assert Player.playing == 0


def _tts() -> Any:
    from livekit.agents import tts

    class Voice(tts.TTS):
        def __init__(self) -> None:
            super().__init__(
                capabilities=tts.TTSCapabilities(streaming=False),
                sample_rate=24000,
                num_channels=1,
            )

        def synthesize(self, text: str, **_: Any) -> Any:
            raise AssertionError("not reached")

    return Voice()


async def test_the_place_is_said_when_it_changes_and_not_too_often(
    job, queue, monkeypatch
):
    said: list[str] = []
    other = await fill(queue)
    await other.step(Call("ahead"), "t", join=True)
    queue.announce_every = 0.1

    def say(self: Any, text: str, **options: Any) -> Any:
        said.append(text)
        return SimpleNamespace(done=lambda: True)

    monkeypatch.setattr(AgentSession, "say", say)
    async with AgentSession(tts=_tts()) as session:
        await session.start(agent := FrontDesk(queue))
        await until(lambda: said)
        await asyncio.sleep(0.25)
        assert said == ["You are number 2 in line."]
        await other.leave("ahead", "t")
        await until(lambda: len(said) == 2)
        assert said[1] == "You are number 1 in line."
        await other.leave("other", "t")
        assert await asyncio.wait_for(agent.answer, 5) is True
    await job.shut_down()


async def test_a_console_run_has_a_seat(job, queue, monkeypatch):
    monkeypatch.setattr(Job, "is_fake_job", lambda self: True)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(queue))
        assert await asyncio.wait_for(agent.answer, 5) is True
