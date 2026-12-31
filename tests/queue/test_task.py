"""QueueTask in a real AgentSession, over a room that is not there, asking a real store."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any

import pytest
from livekit import rtc
from livekit.agents import Agent, AgentSession

from shipvoice.queue import Call, QueueTask, Rules, _task
from shipvoice.queue._store import SQLiteStore
from shipvoice.queue.testing import opens_soon


class Room(rtc.EventEmitter):
    name = "room-a"

    def __init__(self, caller: Any) -> None:
        super().__init__()
        self.remote_participants = {caller.identity: caller}

    def hang_up(self, identity: str = "sip_1") -> None:
        gone = self.remote_participants.pop(identity)
        self.emit("participant_disconnected", gone)

    def press(self, digit: str) -> None:
        caller = self.remote_participants["sip_1"]
        self.emit(
            "sip_dtmf_received",
            SimpleNamespace(digit=digit, code=1, participant=caller),
        )


class Job:
    """The part of a JobContext the queue uses."""

    def __init__(self, metadata: str = "") -> None:
        self.caller = SimpleNamespace(
            identity="sip_1",
            name="John Doe",
            attributes={"sip.phoneNumber": "+14165550134"},
        )
        self.job = SimpleNamespace(id="job-1", metadata=metadata)
        self.room = Room(self.caller)
        self.on_shutdown: list[Any] = []
        self.deleted = False

    def is_fake_job(self) -> bool:
        return False

    async def wait_for_participant(self) -> Any:
        return self.caller

    def add_shutdown_callback(self, callback: Any) -> None:
        self.on_shutdown.append(callback)

    async def delete_room(self) -> None:
        self.deleted = True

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


class StoreAPI:
    """The four calls QueueTask makes, answered by a store in this process."""

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store
        self.gone: list[str] = []
        self.keyed: list[bool] = []

    async def join(self, queue: str, token: str, **c: Any) -> dict[str, Any]:
        call = Call(c["call_id"], c["room"], c["identity"], c["name"], c["number"])
        return (await self.store.join(call, token, callback_id=c["callback_id"])).json()

    async def beat(
        self, queue: str, call_id: str, token: str, keyed: bool = False
    ) -> dict[str, Any]:
        self.keyed.append(keyed)
        return (await self.store.beat(call_id, token, keyed=keyed)).json()

    async def callback(
        self,
        queue: str,
        call_id: str,
        token: str,
        accepted: bool,
        number: str | None = None,
    ) -> dict[str, Any]:
        if not accepted:
            await self.store.decline(call_id, token)
            return {"booked": False}
        made = await self.store.book_callback(call_id, token, number)
        return {
            "booked": made.callback_id is not None,
            "callback_id": made.callback_id,
            "reason": made.reason,
        }

    async def left(self, queue: str, call_id: str, token: str, reason: str) -> None:
        self.gone.append(call_id)
        await self.store.leave(call_id, token, reason)


class FrontDesk(Agent):
    def __init__(self, api: StoreAPI) -> None:
        super().__init__(instructions="Greet callers.")
        self.api = api
        self.wait: QueueTask | None = None
        self.answer: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.music_at_answer = -1

    async def on_enter(self) -> None:
        self.wait = QueueTask("front-desk", api=self.api, press_wait=1)  # type: ignore[arg-type]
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
    monkeypatch.setattr(_task, "BEAT_S", 0.02)
    return made


async def backend(tmp_path, **rules: Any) -> StoreAPI:
    rules.setdefault("seats", 1)
    store = SQLiteStore("front-desk", Rules(**rules), tmp_path / "q.db")
    await store.open()
    return StoreAPI(store)


async def fill(api: StoreAPI) -> None:
    """Somebody else has the only seat."""
    assert (await api.store.join(Call("other"), "token-other")).action == "seat"


async def until(check: Any) -> None:
    ends = time.monotonic() + 5
    while not (found := check()) or (asyncio.iscoroutine(found) and not await found):
        assert time.monotonic() < ends, "it never happened"
        await asyncio.sleep(0.01)


async def states(api: StoreAPI) -> dict[str, str]:
    return {e.call.id: e.state for e in await api.store.entries()}


async def test_a_free_seat_is_taken_at_once_and_kept(job, tmp_path):
    api = await backend(tmp_path)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        assert await asyncio.wait_for(agent.answer, 5) is True
        assert agent.wait and agent.wait.outcome == "seated"
        assert Player.playing == 0
        await asyncio.sleep(0.1)  # beats keep it
        assert await states(api) == {"job-1": "seated"}
    await job.shut_down()
    assert await states(api) == {}
    assert api.gone == ["job-1"]


async def test_a_caller_holds_until_the_seat_is_free(job, tmp_path):
    api = await backend(tmp_path)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await until(lambda: Player.playing == 1)
        assert not agent.answer.done()
        assert isinstance(session.current_agent, QueueTask)
        await api.store.leave("other", "token-other")
        assert await asyncio.wait_for(agent.answer, 5) is True
        # The music is off before the agent greets.
        assert agent.music_at_answer == 0
        assert session.current_agent is agent
    await job.shut_down()


async def test_hanging_up_on_hold_is_false_and_frees_the_place(job, tmp_path):
    api = await backend(tmp_path)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await until(lambda: Player.playing == 1)
        job.room.hang_up()
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "hung_up"
    await job.shut_down()
    assert await states(api) == {"other": "seated"}
    assert api.gone == ["job-1"]


async def test_a_session_that_closes_on_hold_does_not_raise(job, tmp_path):
    api = await backend(tmp_path)
    await fill(api)
    session = AgentSession()
    await session.start(agent := FrontDesk(api))
    await until(lambda: Player.playing == 1)
    await asyncio.wait_for(session.aclose(), 5)
    assert await asyncio.wait_for(agent.answer, 5) is False
    await job.shut_down()
    assert Player.playing == 0
    assert await states(api) == {"other": "seated"}


async def test_hanging_up_mid_call_frees_the_seat_before_the_job_ends(job, tmp_path):
    api = await backend(tmp_path)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        assert await asyncio.wait_for(agent.answer, 5) is True
        job.room.hang_up()

        async def free() -> bool:
            return await states(api) == {}

        await until(free)
        await asyncio.sleep(0.1)  # and no beat puts it back
        assert await states(api) == {}
    await job.shut_down()
    assert api.gone == ["job-1"]


async def test_pressing_1_books_the_callback_and_ends_the_call(job, tmp_path):
    api = await backend(tmp_path, offer_callback_after=0)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.1)
        job.room.press("1")
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "callback"
    await job.shut_down()
    assert job.deleted
    (booked,) = await api.store.callbacks()
    assert booked.call.number == "+14165550134" and booked.state == "pending"
    # One "left", after the goodbye: it is what lets the callback ring.
    assert api.gone == ["job-1"]


async def test_not_pressing_keeps_the_caller_waiting(job, tmp_path):
    api = await backend(tmp_path, offer_callback_after=0)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await asyncio.sleep(1.3)  # press_wait is one second
        assert not agent.answer.done()
        assert await states(api) == {"other": "seated", "job-1": "waiting"}
        await api.store.leave("other", "token-other")
        assert await asyncio.wait_for(agent.answer, 5) is True
    await job.shut_down()


async def test_a_full_line_is_false_with_the_caller_still_there(job, tmp_path):
    api = await backend(tmp_path, max_waiting=0)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "full"
        assert not job.deleted
    await job.shut_down()
    assert api.gone == []


async def test_the_callback_the_backend_rang_gets_its_seat(monkeypatch, tmp_path):
    api = await backend(tmp_path, offer_callback_after=0)
    await fill(api)
    await api.store.join(Call("b", number="+14165550134"), "token-b1")
    booked = (await api.store.book_callback("b", "token-b1")).callback_id
    await api.store.leave("b", "token-b1")  # off the line: it may ring
    await api.store.leave("other", "token-other")
    (picked,) = await api.store.sweep()
    made = Job(metadata=json.dumps({"shipvoice_queue_callback": booked}))
    Player.playing = 0
    monkeypatch.setattr(_task, "get_job_context", lambda: made)
    monkeypatch.setattr(_task, "BackgroundAudioPlayer", Player)
    monkeypatch.setattr(_task, "BEAT_S", 0.02)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        assert await asyncio.wait_for(agent.answer, 5) is True
        assert Player.playing == 0
    await made.shut_down()
    assert picked.id == booked


async def test_console_has_no_line_so_it_has_a_seat(job, tmp_path, monkeypatch):
    monkeypatch.setattr(job, "is_fake_job", lambda: True)
    api = await backend(tmp_path, seats=0)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        assert await asyncio.wait_for(agent.answer, 5) is True
    assert await states(api) == {}


async def press_keys(job: Job, keys: str, gap: float = 0.05) -> None:
    for key in keys:
        job.room.press(key)
        await asyncio.sleep(gap)


async def test_pressing_2_rings_a_number_the_caller_keys_in(job, tmp_path):
    api = await backend(tmp_path, offer_callback_after=0)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.1)
        await press_keys(job, "12")  # yes, then: another number
        await press_keys(job, "6475550199#")
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "callback"
    await job.shut_down()
    (booked,) = await api.store.callbacks()
    assert booked.call.number == "+16475550199"


async def test_a_blocked_number_is_asked_for_again(job, tmp_path):
    api = await backend(tmp_path, offer_callback_after=0, blocked_numbers=("+1900*",))
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.1)
        await press_keys(job, "12")
        await press_keys(job, "9005550100#")
        await asyncio.sleep(0.2)
        await press_keys(job, "4165550177#")
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "callback"
    await job.shut_down()
    (booked,) = await api.store.callbacks()
    assert booked.call.number == "+14165550177"


async def test_a_caller_id_that_cannot_be_rung_goes_straight_to_keying(job, tmp_path):
    job.caller.attributes = {"sip.phoneNumber": "anonymous"}
    api = await backend(tmp_path, offer_callback_after=0)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.1)
        await press_keys(job, "1")
        await press_keys(job, "4165550188#")
        assert await asyncio.wait_for(agent.answer, 5) is False
    await job.shut_down()
    (booked,) = await api.store.callbacks()
    assert booked.call.number == "+14165550188"


async def test_closed_a_caller_books_a_callback_for_opening(job, tmp_path):
    api = await backend(tmp_path, hours=opens_soon(), offer_callback_after=0)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await asyncio.sleep(0.2)
        await press_keys(job, "11")  # yes, and yes to the caller ID
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "callback"
    await job.shut_down()
    (booked,) = await api.store.callbacks()
    assert booked.state == "pending"
    assert await api.store.sweep() == []  # not while it is closed


async def test_closed_and_no_key_is_false_with_the_caller_still_there(job, tmp_path):
    api = await backend(tmp_path, hours=opens_soon(), offer_callback_after=0)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "closed"
        assert not job.deleted
    await job.shut_down()
    assert await api.store.callbacks() == []


async def test_the_1_books_the_caller_id_before_the_number_is_read_back(job, tmp_path):
    api = await backend(tmp_path, offer_callback_after=0)
    await fill(api)
    async with AgentSession() as session:
        await session.start(FrontDesk(api))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.1)
        await press_keys(job, "1")
        # Booked already, while "press 1 if that is right" still plays: hanging up keeps it.
        await until(api.store.callbacks)
        assert any(api.keyed)  # the key went to the backend on the next beat
    await job.shut_down()
    (booked,) = await api.store.callbacks()
    assert booked.call.number == "+14165550134"


class LostReply(StoreAPI):
    """Books the callback, then the reply never arrives."""

    async def callback(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        await super().callback(*args, **kwargs)
        raise TimeoutError


async def test_a_lost_booking_reply_still_ends_with_goodbye(job, tmp_path):
    store = SQLiteStore(
        "front-desk", Rules(seats=1, offer_callback_after=0), tmp_path / "q.db"
    )
    await store.open()
    api = LostReply(store)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.1)
        await press_keys(job, "1")
        assert await asyncio.wait_for(agent.answer, 5) is False
        assert agent.wait and agent.wait.outcome == "callback"
    assert job.deleted  # said goodbye and hung up, no silence
    await job.shut_down()
    assert len(await store.callbacks()) == 1


async def test_after_the_goodbye_the_agent_lets_the_callback_ring(job, tmp_path):
    api = await backend(tmp_path, offer_callback_after=0)
    await fill(api)
    async with AgentSession() as session:
        await session.start(agent := FrontDesk(api))
        await until(lambda: Player.playing == 1)
        await asyncio.sleep(0.1)
        await press_keys(job, "11")
        assert await asyncio.wait_for(agent.answer, 5) is False
        await until(lambda: api.gone == ["job-1"])  # said so right after the goodbye
    await api.store.leave("other", "token-other")
    (picked,) = await api.store.sweep()  # rings now, not a lease later
    assert picked.call.number == "+14165550134"
    await job.shut_down()
