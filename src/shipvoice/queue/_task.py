"""QueueTask: hold this caller until a seat is free."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from collections.abc import Generator

from livekit import rtc
from livekit.agents import (
    AgentTask,
    BackgroundAudioPlayer,
    get_job_context,
)
from livekit.agents.llm import ToolError
from livekit.agents.utils.aio import cancel_and_wait
from livekit.agents.voice import SpeechHandle

from ._queue import Line, Outcome, Queue
from ._store import POLL_S, Place

log = logging.getLogger("shipvoice.queue")


class QueueTask(AgentTask[bool]):
    """Await it in an agent's ``on_enter``. True: the caller has a seat, start talking.

    False: they don't, and ``outcome`` says why. "hung_up" needs nothing from you.
    After "full" or "timed_out" the caller is still there, so say something:

        wait = QueueTask(queue)
        if await wait:
            await self.session.generate_reply(instructions="Greet the caller.")
        elif wait.outcome != "hung_up":
            await self.session.say("All our lines are busy. Please call back later.")

    While it waits, ``session.current_agent`` is this task. A handler for
    ``user_state_changed`` should check that first: a held caller is quiet, and
    LiveKit calls that "away".
    """

    def __init__(self, queue: Queue) -> None:
        # No llm, stt or turn detector: a held caller makes no model requests.
        super().__init__(
            instructions="The caller is on hold for the next free seat.",
            llm=None,
            stt=None,
            turn_handling={"turn_detection": "manual"},
        )
        self.outcome: Outcome = "hung_up"
        self._queue = queue
        self._waiting: asyncio.Task[None] | None = None
        self._player: BackgroundAudioPlayer | None = None
        self._heard: tuple[bool, bool] | None = None  # what to turn back on
        self._speech: SpeechHandle | None = None
        self._said, self._said_at = 0, -math.inf

    def __await__(self) -> Generator[None, None, bool]:
        try:
            return (yield from super().__await__())
        except ToolError:
            # LiveKit's answer when the session closes under a task: the caller is gone.
            return False

    async def on_enter(self) -> None:
        self._waiting = asyncio.create_task(self._run())

    async def on_exit(self) -> None:
        if self._waiting:
            await cancel_and_wait(self._waiting)

    async def _run(self) -> None:
        line: Line | None = None
        result: bool | Exception = False
        try:
            ctx = get_job_context()
            if ctx.is_fake_job():
                log.info("queue: 'console' has no line, so this call has a seat")
                self.outcome = "seated"
            else:
                with contextlib.suppress(RuntimeError):  # the room closed first
                    caller = await ctx.wait_for_participant()
                    line = self._queue._line(ctx, self.session, caller)
                if line:
                    self.outcome = await self._hold(line, ctx.room)
            result = self.outcome == "seated"
        except Exception as error:
            result = error
        finally:
            await self._stop_hold()
            if line and (self.done() or result is not True):
                line.release("hung_up" if self.outcome == "seated" else self.outcome)
        if not self.done():
            self.complete(result)

    async def _hold(self, line: Line, room: rtc.Room) -> Outcome:
        if line.seated:
            return "seated"
        started, told = time.monotonic(), False
        while True:
            place = await line.step()
            waited = time.monotonic() - started
            if line.over.is_set():
                return "hung_up"
            if place and place.state == "seated":
                line.sit(waited)
                return "seated"
            if place and place.state == "replaced":
                return "replaced"
            if place and not told:
                if _over(place.position, self._queue.max_waiting):
                    return "full"
                line.tell("call.waiting", position=place.position)
                told = True
            if _over(waited, self._queue.max_wait):
                return "timed_out"
            await self._start_hold(room)
            self._announce(place)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(line.over.wait(), POLL_S)

    async def _start_hold(self, room: rtc.Room) -> None:
        if self._heard is not None:
            return
        heard = self.session.input
        self._heard = (
            heard.audio is not None and heard.audio_enabled,
            heard.video is not None and heard.video_enabled,
        )
        if self._heard[0]:
            heard.set_audio_enabled(False)
        if self._heard[1]:
            heard.set_video_enabled(False)
        if self._queue.hold_audio is None:
            return
        player = BackgroundAudioPlayer()
        try:
            await player.start(room=room)
            self._player = player
            player.play(self._queue.hold_audio, loop=True)
        except Exception:
            # Silence is worse than music and better than losing the caller.
            log.exception("queue: the hold music did not start")

    async def _stop_hold(self) -> None:
        """Before the wait ends, so the next agent is heard and hears."""
        if self._speech and not self._speech.done():
            self._speech.interrupt(force=True)
        if self._player:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._player.aclose(), 2)
            self._player = None
        if self._heard is not None:
            audio, video = self._heard
            if audio:
                self.session.input.set_audio_enabled(True)
            if video:
                self.session.input.set_video_enabled(True)
            self._heard = None

    def _announce(self, place: Place | None) -> None:
        """Start the sentence and go on: a free seat must not wait for its end."""
        queue = self._queue
        if place is None or queue.announce is None or place.position == self._said:
            return
        if time.monotonic() - self._said_at < queue.announce_every:
            return
        if self._speech and not self._speech.done():
            return
        first = self._said_at == -math.inf
        self._said, self._said_at = place.position, time.monotonic()
        if self.session.tts is None:
            if first:
                log.warning("queue: the session has no tts, so the place is not said")
            return
        try:
            self._speech = self.session.say(
                queue.announce(place.position),
                allow_interruptions=False,
                add_to_chat_ctx=False,
            )
        except Exception:
            log.exception("queue: could not say the place in line")


def _over(value: float, limit: float | None) -> bool:
    return limit is not None and value > limit
