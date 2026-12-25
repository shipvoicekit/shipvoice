"""A RealtimeKit meeting as LiveKit calls.

``Meeting`` is the agent's seat: one engine, in one meeting, for as long as it runs.
``MeetingTransport`` is one call in it, from the first person arriving to the last one
leaving. The agent hears everyone mixed into one voice, and the transport keeps their names.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from shipvoice.anysfu._core.audio import PcmAudioInput, PcmAudioOutput, PcmFormat
from shipvoice.anysfu._core.stats import CallStats
from shipvoice.anysfu._core.text import CallText

from .engine import Engine
from .mixer import Mixer

logger = logging.getLogger("shipvoice.anysfu.realtimekit")

HEAR_FORMAT = PcmFormat(sample_rate=48000, channels=1, frame_ms=10)
SPEAK_FORMAT = PcmFormat(sample_rate=48000, channels=1, frame_ms=20)
LEAD_FRAMES = 3  # agent audio queued in the engine: 60 ms

# someone who reconnects comes back as a new participant: the call waits for them this long
EMPTY_S = 10.0
# a muted microphone sends nothing, not silence, and the agent only knows a sentence is
# over when it hears silence
SILENCE_AFTER_MUTE = b"\x00" * (HEAR_FORMAT.frame_bytes * 100)


@dataclass(frozen=True)
class Person:
    id: str
    name: str


class MeetingAudioOutput(PcmAudioOutput):
    """Agent speech that an interruption also clears from the engine's own queue."""

    def __init__(
        self,
        send: Any,
        *,
        clear: Callable[[], None],
        queued_s: Callable[[], float],
        **kwargs: Any,
    ) -> None:
        super().__init__(send, SPEAK_FORMAT, **kwargs)
        self._clear_engine = clear
        self._queued_s = queued_s

    def clear_buffer(self) -> None:
        if self._pushed_duration and not self._interrupted.is_set():
            # what the engine still held was never heard
            self._sent_duration = max(0.0, self._sent_duration - self._queued_s())
        super().clear_buffer()
        self._clear_engine()


class MeetingTransport:
    """One call in the meeting. ``people`` are those in it now, by participant id."""

    def __init__(self, meeting: Meeting) -> None:
        self._meeting = meeting
        self.stats = CallStats()
        self.closed = asyncio.Event()
        self.text = CallText()
        self.audio_input = PcmAudioInput(
            HEAR_FORMAT, stats=self.stats.inbound, label="RealtimeKit"
        )
        self.audio_output = MeetingAudioOutput(
            meeting.speak,
            clear=meeting.clear,
            queued_s=meeting.queued_s,
            stats=self.stats.outbound,
            keepalive=False,  # the engine plays silence by itself
            lead_frames=LEAD_FRAMES,
            label="RealtimeKit",
            on_disconnected=lambda: meeting.call_soon(self.closed.set),
        )

    @property
    def people(self) -> dict[str, Person]:
        return dict(self._meeting.people)

    def send_chat(self, text: str) -> None:
        """Write in the meeting's chat."""
        self._meeting.call_soon(self._meeting.send_chat, text)

    async def aclose(self) -> None:
        self.closed.set()
        self._meeting.end_call(self)
        self.text.close()
        self.audio_input.close()
        await self.audio_output.aclose()


class Meeting:
    """The agent's seat in one meeting. Create it on the loop that runs the engine."""

    def __init__(self, engine_command: list[str], *, empty_s: float = EMPTY_S) -> None:
        self._loop = asyncio.get_running_loop()
        self._engine = Engine(
            engine_command, on_event=self._event, on_audio=self._audio
        )
        self._empty_s = empty_s
        self._mixer = Mixer(self._heard)
        self._call: MeetingTransport | None = None
        self._empty: asyncio.TimerHandle | None = None
        self._sent = 0  # samples of agent audio
        self._played = 0
        self._token = ""
        self.people: dict[str, Person] = {}
        self.joined = asyncio.Event()
        self.occupied = asyncio.Event()  # someone besides the agent is there
        self.left = asyncio.Event()  # for good
        self.reason = ""  # why it left: "ended", "kicked", "failed", ...
        self.error = ""

    async def join(self, token: str) -> None:
        """Start the engine and have it join. ``joined`` and ``left`` say how that went."""
        self._token = token
        await self._engine.start()

    def start_call(self) -> MeetingTransport:
        self._call = MeetingTransport(self)
        if not self.people:
            self._count()
        return self._call

    def end_call(self, call: MeetingTransport) -> None:
        if self._call is call:
            self._call = None

    async def aclose(self) -> None:
        if self._empty is not None:
            self._empty.cancel()
        await self._engine.aclose()

    # -- the agent's side; it may run on another loop (a job thread) -------------------------

    def call_soon(self, fn: Callable[..., None], *args: Any) -> None:
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(fn, *args)

    async def speak(self, pcm: bytes) -> None:
        if asyncio.get_running_loop() is not self._loop:
            await asyncio.wrap_future(
                asyncio.run_coroutine_threadsafe(self.speak(pcm), self._loop)
            )
            return
        if self.left.is_set():
            raise ConnectionError("no longer in the meeting")
        self._sent += len(pcm) // 2
        await self._engine.speak(pcm)

    def queued_s(self) -> float:
        return max(0, self._sent - self._played) / SPEAK_FORMAT.sample_rate

    def clear(self) -> None:
        self.call_soon(self._send, {"type": "clear"})

    def send_chat(self, text: str) -> None:
        self._send({"type": "chat", "text": text})

    def _send(self, command: dict[str, Any]) -> None:
        try:
            self._engine.send(command)
        except ConnectionError:
            logger.debug("not sent, the engine is gone: %s", command["type"])

    # -- the engine's side -------------------------------------------------------------------

    def _audio(self, person: str, pcm: bytes) -> None:
        if person in self.people:
            self._mixer.push(person, pcm)

    def _heard(self, pcm: bytes) -> None:
        if self._call is not None:
            self._call.audio_input.push_pcm(pcm)

    def _quiet(self, person: str) -> None:
        if self._mixer.remove(person):
            self._heard(SILENCE_AFTER_MUTE)

    def _count(self) -> None:
        """Someone came or went: an empty meeting ends the call after a while."""
        if self._empty is not None:
            self._empty.cancel()
            self._empty = None
        if self.people:
            self.occupied.set()
            return
        self.occupied.clear()
        if self._call is not None:
            call = self._call
            logger.info("everyone left")
            self._empty = self._loop.call_later(self._empty_s, call.closed.set)

    def _event(self, event: dict[str, Any]) -> None:
        kind = event["type"]
        if kind == "played":
            self._played = event["samples"]
        elif kind == "ready":
            self._send({"type": "join", "token": self._token})
        elif kind == "waiting":
            logger.info("in the waiting room, until a host lets the agent in")
        elif kind == "joined":
            logger.info("in the meeting as %s", event["name"] or event["id"])
            self.joined.set()
        elif kind == "disconnected":
            logger.warning("lost the connection to the meeting; reconnecting")
        elif kind == "person_joined":
            person = Person(event["id"], event["name"])
            self.people[person.id] = person
            logger.info("%s joined", person.name or person.id)
            self._count()
        elif kind == "person_left":
            gone = self.people.pop(event["id"], None)
            if gone is not None:
                logger.info("%s left", gone.name or gone.id)
                self._quiet(gone.id)
                self._count()
        elif kind == "silenced":
            if event["on"]:
                logger.warning("a host muted the agent: nobody hears it now")
            else:
                logger.info("the agent can be heard again")
        elif kind == "muted":
            self._quiet(event["id"])
        elif kind == "chat":
            if self._call is not None:
                self._call.text.receive_chat(event["text"])
        elif kind == "error":
            self.error = event["message"]
        elif kind == "log":
            logger.warning("%s", event["message"])
        elif kind == "left":
            self.reason = event["reason"]
            self.people.clear()
            self.occupied.clear()
            self.left.set()
            if self._call is not None:
                self._call.closed.set()
