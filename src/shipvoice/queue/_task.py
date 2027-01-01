"""QueueTask: hold this caller while your backend says to, then hand them to the AI."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
from collections.abc import Generator
from typing import Any

from livekit import rtc
from livekit.agents import (
    AgentTask,
    AudioConfig,
    BackgroundAudioPlayer,
    BuiltinAudioClip,
    JobContext,
    get_job_context,
)
from livekit.agents.llm import ToolError
from livekit.agents.utils.aio import cancel_and_wait
from livekit.agents.voice import SpeechHandle

from ._client import QueueAPI, shared_api
from ._dialer import METADATA_KEY
from ._hours import e164
from ._queue import Outcome
from ._store import BEAT_S

HOLD_MUSIC = AudioConfig(BuiltinAudioClip.HOLD_MUSIC, volume=0.8)
_ENDS: dict[str, Outcome] = {
    "full": "full",
    "timed_out": "timed_out",
    "replaced": "replaced",
}
GOODBYE = "Thanks. We will call you back soon, and you keep your place. Goodbye."
CONFIRM = (
    "We will call you back at the number ending in {last}. Press 1 if that is right,"
    " or press 2 to enter another number."
)
ENTER = "Please enter the number to call, with the area code, then press the pound key."
BAD_NUMBER = "Sorry, we can't call that number."
KEY_GAP = 6.0  # seconds between keys before a keyed-in number counts as done

log = logging.getLogger("shipvoice.queue")


class QueueTask(AgentTask[bool]):
    """Await it in an agent's ``on_enter``. True: the caller has a seat, start talking.

        if await QueueTask("front-desk"):
            await self.session.generate_reply(instructions="Greet the caller.")

    The backend decides; this only holds the caller and says what it is told. It asks
    the queue's router at SHIPVOICE_QUEUE_API, with SHIPVOICE_QUEUE_TOKEN, every two
    seconds for the whole call: that keeps the seat while the AI talks too, and a call
    whose process dies loses it ten seconds later.

    False: no seat, and ``outcome`` says why. "hung_up" needs nothing from you, and
    after "callback" the task has said goodbye and ended the call. After "closed" the
    caller heard that the queue is closed (and was offered a callback for opening) and
    is still on the line: end the call, or let the AI help. After "full" or
    "timed_out" the caller is still there, so say something. A held caller uses no
    speech to text and no LLM: the callback offer is "press 1", heard as a keypad tone.
    The caller then confirms the number it rings, or keys in another one;
    ``country_code`` is added to a number keyed in without one.

    While it waits, ``session.current_agent`` is this task. A handler for
    ``user_state_changed`` should check that first: a held caller is quiet, and
    LiveKit calls that "away".
    """

    def __init__(
        self,
        queue: str,
        *,
        api: QueueAPI | None = None,
        hold_audio: AudioConfig | str | None = HOLD_MUSIC,
        press_wait: float = 10.0,
        goodbye: str = GOODBYE,
        country_code: str = "1",
    ) -> None:
        # No llm, stt or turn detector: a held caller makes no model requests.
        super().__init__(
            instructions="The caller is on hold for the next free seat.",
            llm=None,
            stt=None,
            turn_handling={"turn_detection": "manual"},
        )
        self.outcome: Outcome = "hung_up"
        self._line_held: _Line | None = None
        self.queue = queue
        self._api = api
        self._hold_audio = hold_audio
        self._press_wait = press_wait
        self._goodbye = goodbye
        self._country_code = country_code
        self._waiting: asyncio.Task[None] | None = None
        self._player: BackgroundAudioPlayer | None = None
        self._heard: tuple[bool, bool] | None = None  # what to turn back on
        self._speech: SpeechHandle | None = None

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
        result: bool | Exception = False
        try:
            ctx = get_job_context()
            if ctx.is_fake_job():
                log.info("queue: 'console' has no line, so this call has a seat")
                self.outcome = "seated"
            else:
                caller = None
                with contextlib.suppress(RuntimeError):  # the room closed first
                    caller = await ctx.wait_for_participant()
                if caller is not None:
                    line = _line(
                        self.queue, self._api or shared_api(), ctx, self.session, caller
                    )
                    self._line_held = line
                    self.outcome = await self._hold(line, ctx)
            result = self.outcome == "seated"
        except Exception as error:
            result = error
        finally:
            await self._stop_hold()
        if self.outcome == "callback":
            with contextlib.suppress(Exception):
                await get_job_context().delete_room()  # hangs up the phone too
            if self._line_held is not None:
                # Off the line now: the callback may ring. Without this word, it rings
                # once the lease runs out, a few seconds later.
                await self._line_held.hung_up()
        if not self.done():
            self.complete(result)

    async def _hold(self, line: _Line, ctx: JobContext) -> Outcome:
        answer = await line.start()
        while answer is not None and not line.over.is_set():
            action = answer.get("action")
            if action == "seat":
                return "seated"
            if action == "end":
                line.stop()
                reason = answer.get("reason", "")
                if reason == "callback":  # booked, though the reply to the 1 was lost
                    await self._stop_hold()
                    await self._said(self._say(self._goodbye))
                    return "callback"
                if reason == "closed":
                    await self._stop_hold()
                    await self._said(self._say(answer.get("text", "")))
                    return "closed"
                return _ENDS.get(reason, "hung_up")
            await self._start_hold(ctx.room)
            if action == "say":
                self._say(answer.get("text", ""))
            elif action == "offer_callback" and await self._offer(
                line, ctx.room, answer.get("text", "")
            ):
                line.stop()
                await self._said(self._say(self._goodbye))
                return "callback"
            answer = await line.next()
        return "hung_up"

    async def _offer(self, line: _Line, room: rtc.Room, text: str) -> bool:
        """Say the offer and listen for 1, then settle the number. True: booked.

        The 1 books the caller ID at once, so a caller who hangs up while the agent
        reads the number back still gets the call. Pressing 2 then changes it.
        """
        keys = _Keys(room, str(line.call["identity"]), line.pressed)
        try:
            await self._said(self._say(text))
            if await keys.next(self._press_wait) != "1":
                await self._book(line, False)
                return False
            caller_id = str(line.call["number"] or "")
            booked = False
            if e164(caller_id, self._country_code) is not None:
                reply = await self._book(line, True)
                booked = bool(reply.get("booked"))
                if booked:
                    last = " ".join(caller_id[-3:])
                    await self._said(self._say(CONFIRM.format(last=last)))
                    if await keys.next(self._press_wait) != "2":
                        return True  # 1, or no key: their own number
                elif reply.get("reason") not in ("invalid", "blocked"):
                    return False  # the call moved on; the next beat says how
            keyed = await self._keyed(keys)
            for again in range(3):
                if again:
                    await self._said(self._say(BAD_NUMBER))
                    keyed = await self._keyed(keys)
                if keyed is None:  # nothing keyed: they gave up
                    break
                number = e164(keyed, self._country_code)
                if number is None:
                    continue
                reply = await self._book(line, True, number)
                if reply.get("booked"):
                    return True
                if reply.get("reason") not in ("invalid", "blocked"):
                    return booked
            if booked:
                return True  # the caller ID stays booked
            await self._book(line, False)
            return False
        finally:
            keys.close()

    async def _keyed(self, keys: _Keys) -> str | None:
        """The digits keyed in, up to the pound key or a pause. None for none."""
        await self._said(self._say(ENTER))
        digits = ""
        while len(digits) < 16:
            key = await keys.next(KEY_GAP if digits else self._press_wait * 2)
            if key in ("#", None):
                break
            if key.isdigit():
                digits += key
        return digits or None

    async def _book(
        self, line: _Line, yes: bool, number: str | None = None
    ) -> dict[str, Any]:
        try:
            return await line.api.callback(line.queue, line.id, line.token, yes, number)
        except Exception as error:
            log.warning("queue: the callback was not booked (%s)", type(error).__name__)
            return {"booked": False, "reason": "error"}

    def _say(self, text: str) -> SpeechHandle | None:
        """Start the sentence and go on: a free seat must not wait for its end."""
        if self._speech and not self._speech.done():
            return None
        if self.session.tts is None:
            log.info("queue: no tts in this session, so this is not said: %r", text)
            return None
        try:
            self._speech = self.session.say(
                text, allow_interruptions=False, add_to_chat_ctx=False
            )
        except Exception:
            log.exception("queue: could not say %r", text)
            return None
        return self._speech

    @staticmethod
    async def _said(speech: SpeechHandle | None) -> None:
        if speech is not None:
            with contextlib.suppress(Exception):
                await speech.wait_for_playout()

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
        if self._hold_audio is None:
            return
        player = BackgroundAudioPlayer()
        try:
            await player.start(room=room)
            self._player = player
            player.play(self._hold_audio, loop=True)
        except Exception:
            # Silence is worse than music and better than losing the caller.
            log.exception("queue: the hold music did not start")

    async def _stop_hold(self) -> None:
        """Before the wait ends, so the next agent is heard and hears."""
        if self._speech and not self._speech.done() and self.outcome != "callback":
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


class _Keys:
    """The caller's keypad, one key at a time. ``pressed`` hears of each key."""

    def __init__(
        self, room: rtc.Room, identity: str, pressed: Any = lambda: None
    ) -> None:
        self._room, self._identity, self._pressed_hook = room, identity, pressed
        self._pressed: asyncio.Queue[str] = asyncio.Queue()
        room.on("sip_dtmf_received", self._on_digit)

    def _on_digit(self, event: rtc.SipDTMF) -> None:
        if event.participant is None or event.participant.identity == self._identity:
            self._pressed.put_nowait(event.digit)
            self._pressed_hook()

    async def next(self, wait: float) -> str | None:
        try:
            return await asyncio.wait_for(self._pressed.get(), wait)
        except TimeoutError:
            return None

    def close(self) -> None:
        self._room.off("sip_dtmf_received", self._on_digit)


_lines: dict[str, _Line] = {}


def _line(
    queue: str,
    api: QueueAPI,
    ctx: JobContext,
    session: Any,
    caller: rtc.RemoteParticipant,
) -> _Line:
    """This call's place. A second ``QueueTask`` in the call finds the first one's."""
    found = _lines.get(ctx.job.id)
    if found is None:
        found = _lines[ctx.job.id] = _Line(queue, api, ctx, session, caller)
    return found


class _Line:
    """One call in the queue: one beat loop for all of it, and one "left" at its end."""

    def __init__(
        self,
        queue: str,
        api: QueueAPI,
        ctx: JobContext,
        session: Any,
        caller: rtc.RemoteParticipant,
    ) -> None:
        self.queue, self.api, self.id = queue, api, ctx.job.id
        self.token = secrets.token_hex(12)
        self.call = {
            "call_id": ctx.job.id,
            "room": ctx.room.name,
            "identity": caller.identity,
            "name": caller.name,
            "number": caller.attributes.get("sip.phoneNumber", ""),
            "callback_id": _callback_id(ctx),
        }
        self.over = asyncio.Event()
        self.keyed = False  # a key since the last beat
        self._answers: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._beating: asyncio.Task[None] | None = None
        self._first: dict[str, Any] | None = None
        self._stopped = False
        self._leaving: asyncio.Task[None] | None = None
        self._room = ctx.room
        self._room.on("participant_disconnected", self._on_left)
        session.on("close", self._on_close)
        ctx.add_shutdown_callback(self._on_shutdown)

    async def start(self) -> dict[str, Any] | None:
        """Join, trying again while the backend can't be reached. None when the call ends first."""
        if self._first is not None:  # a second QueueTask in the same call
            return await self.next()
        while not self.over.is_set():
            try:
                self._first = await self.api.join(self.queue, self.token, **self.call)
                break
            except Exception as error:
                log.warning(
                    "queue: the queue did not answer (%s), trying again",
                    type(error).__name__,
                )
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.over.wait(), BEAT_S)
        if self._first is not None:
            self._beating = asyncio.create_task(self._beat())
        return self._first

    async def next(self) -> dict[str, Any] | None:
        """The next answer, or None once the call is over. Answers that piled up while
        a sentence played: a seat, an end or an offer wins, else the latest."""
        getting = asyncio.ensure_future(self._answers.get())
        ending = asyncio.ensure_future(self.over.wait())
        await asyncio.wait({getting, ending}, return_when=asyncio.FIRST_COMPLETED)
        ending.cancel()
        if not getting.done():
            getting.cancel()
            return None
        answer = getting.result()
        while not self._answers.empty() and answer is not None:
            later = self._answers.get_nowait()
            if answer.get("action") not in ("seat", "end", "offer_callback"):
                answer = later
        return answer

    async def _beat(self) -> None:
        while not self.over.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.over.wait(), BEAT_S)
                return
            try:
                keyed, self.keyed = self.keyed, False
                answer = await self.api.beat(self.queue, self.id, self.token, keyed)
            except Exception as error:  # a missed beat is fine: the lease is five long
                log.warning("queue: a beat was missed (%s)", type(error).__name__)
                continue
            self._answers.put_nowait(answer)
            if answer.get("action") == "end":
                return

    def pressed(self) -> None:
        self.keyed = True

    def stop(self) -> None:
        """No more beats: the backend already moved this call on (a callback, an end)."""
        self._stopped = True
        if self._beating:
            self._beating.cancel()

    def release(self) -> None:
        if self.over.is_set():
            return
        self.over.set()
        _lines.pop(self.id, None)
        self._room.off("participant_disconnected", self._on_left)
        if self._beating:
            self._beating.cancel()
        if self._first is not None and not self._stopped:
            self._leaving = asyncio.create_task(self._left())

    async def hung_up(self) -> None:
        """Say the call ended, even after stop(): a booked callback waits for this."""
        await self._left()

    async def _left(self) -> None:
        try:
            await self.api.left(self.queue, self.id, self.token, "hung_up")
        except Exception as error:
            # The lease, or LiveKit's room_finished, frees it a few seconds from now.
            log.warning(
                "queue: could not say the call ended (%s)", type(error).__name__
            )

    def _on_left(self, participant: rtc.RemoteParticipant) -> None:
        if participant.identity == self.call["identity"]:
            self.release()

    def _on_close(self, *_: object) -> None:
        self.release()

    async def _on_shutdown(self, *_: object) -> None:
        self.release()
        if self._leaving:
            await self._leaving


def _callback_id(ctx: JobContext) -> int | None:
    """Set by the queue's dialer when this job is a callback it rang."""
    try:
        found = json.loads(ctx.job.metadata or "{}").get(METADATA_KEY)
    except (AttributeError, TypeError, ValueError):
        return None
    return int(found) if isinstance(found, int) else None
