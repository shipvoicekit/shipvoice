"""Daily transport, through daily-python's ``CallClient``.

The bot is one participant in a Daily room. daily-python is a full WebRTC client in this
process, so unlike Cloudflare there is nothing to host and no public URL:

- caller audio: ``set_audio_renderer`` on the person's microphone, resampled by Daily to
  16 kHz mono and delivered every 20 ms on a Daily thread, into ``PcmAudioInput``
- agent audio: ``PcmAudioOutput`` frames into a ``CustomAudioSource`` on a custom track that
  the bot uses as its microphone, so every Daily client plays it like any other mic

Daily calls back on its own threads. Callbacks only push PCM (``PcmAudioInput`` hands it to
the job's loop) or forward events to the bot's loop.

daily-python is an optional dependency: ``pip install "shipvoice[daily]"``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from shipvoice.anysfu._core.audio import PcmAudioInput, PcmAudioOutput, PcmFormat
from shipvoice.anysfu._core.stats import CallStats

logger = logging.getLogger("shipvoice.anysfu.daily")

CALLER_FORMAT = PcmFormat(
    sample_rate=16000, channels=1, frame_ms=20
)  # what we ask Daily for
AGENT_FORMAT = PcmFormat(
    sample_rate=24000, channels=1, frame_ms=20
)  # the bot's microphone

# the bot only receives what it subscribes to: microphones, never video
AUDIO_ONLY_PROFILE = {
    "base": {
        "camera": "unsubscribed",
        "microphone": "subscribed",
        "screenVideo": "unsubscribed",
        "screenAudio": "unsubscribed",
    }
}

try:
    import daily as _sdk
except ImportError:  # optional extra
    _sdk = None


def sdk() -> Any:
    """The daily-python module, or a clear error if the extra isn't installed."""
    if _sdk is None:
        raise ImportError(
            "the Daily transport needs daily-python: pip install 'shipvoice[daily]'"
        )
    return _sdk


class DailyTransport:
    """One person in the room: their microphone in, the bot's microphone out."""

    def __init__(self, participant_id: str, mic: Any) -> None:
        self.participant_id = participant_id
        self.stats = CallStats()
        self.closed = asyncio.Event()
        self._mic = mic
        self._loop = asyncio.get_running_loop()
        self.audio_input = PcmAudioInput(
            CALLER_FORMAT, stats=self.stats.inbound, label="Daily"
        )
        # Daily's source sends silence by itself when idle, so no keepalive frames
        self.audio_output = PcmAudioOutput(
            self._send,
            AGENT_FORMAT,
            stats=self.stats.outbound,
            keepalive=False,
            label="Daily",
        )

    async def _send(self, pcm: bytes) -> None:
        # non-blocking (completion given); the pacer keeps only a few frames ahead
        self._mic.write_frames(pcm, completion=_ignore)

    def on_audio(self, _participant_id: str, audio: Any, _source: str) -> None:
        """Daily thread: 20 ms of the person's microphone."""
        self.audio_input.push_pcm(audio.audio_frames)

    def end(self) -> None:
        """Any thread: the person left, or the bot is leaving."""
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self.closed.set)

    async def aclose(self) -> None:
        self.closed.set()
        self.audio_input.close()
        await self.audio_output.aclose()


def _ignore(*_: Any) -> None:
    pass


def _event_handler(bot: DailyBot) -> Any:
    """An ``EventHandler`` that forwards the events the bot uses to its event loop."""

    class Events(sdk().EventHandler):
        def on_participant_joined(self, participant: dict) -> None:
            bot._post(bot._on_joined, participant)

        def on_participant_left(self, participant: dict, reason: str) -> None:
            bot._post(bot._on_left, participant, reason)

        def on_call_state_updated(self, state: str) -> None:
            logger.info("daily call state: %s", state)
            bot._post(bot._on_state, state)

        def on_error(self, message: str) -> None:
            logger.error("daily error: %s", message)

        # phone calls (SIP dial-in): see ``phone``
        def on_dialin_ready(self, sip_endpoint: Any) -> None:
            bot._post(bot._on_dialin, "ready", sip_endpoint)

        def on_dialin_connected(self, data: Any) -> None:
            bot._post(bot._on_dialin, "connected", data)

        def on_dialin_stopped(self, data: Any) -> None:
            bot._post(bot._on_dialin, "stopped", data)

        def on_dialin_error(self, data: Any) -> None:
            bot._post(bot._on_dialin, "error", data)

        def on_dialin_warning(self, data: Any) -> None:
            bot._post(bot._on_dialin, "warning", data)

        def on_dtmf_event(self, data: Any) -> None:
            bot._post(bot._on_dtmf, data)

    return Events()


class DailyBot:
    """The agent's seat in one Daily room. ``on_caller`` runs for each person who joins.

    The bot has one microphone, so it talks to one person at a time: someone who joins while
    a call is live is logged and left alone.
    """

    def __init__(
        self,
        room_url: str,
        token: str,
        on_caller: Callable[[str, dict, DailyTransport], None],
        *,
        name: str = "agent",
    ) -> None:
        daily = sdk()
        self.room_url = room_url
        self._token = token
        self._name = name
        self._on_caller = on_caller
        self._loop = asyncio.get_running_loop()
        self._events = _event_handler(self)
        self.client: Any = daily.CallClient(event_handler=self._events)
        self.mic: Any = daily.CustomAudioSource(
            AGENT_FORMAT.sample_rate, AGENT_FORMAT.channels
        )
        self._mic_track: Any = daily.CustomAudioTrack(self.mic)
        self.transports: dict[str, DailyTransport] = {}
        # set when Daily removes the bot without being asked: the room expired or ejected it
        self.gone = asyncio.Event()
        self._leaving = False
        self._released = False
        # phone calls: set when the room's SIP dial-in endpoint can take a call
        self.dialin_ready = asyncio.Event()
        # called with each keypad digit ("0"-"9", "*", "#", "A"-"D") a phone caller presses
        self.on_dtmf: Callable[[str], None] | None = None

    def _post(self, fn: Callable[..., Any], *args: Any) -> None:
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(fn, *args)

    async def _call(
        self, start: Callable[[Callable[..., None]], None], timeout: float
    ) -> Any:
        """Run a daily-python call that reports through a completion callback."""
        fut: asyncio.Future[Any] = self._loop.create_future()

        def done(*args: Any) -> None:
            def settle() -> None:
                if not fut.done():
                    fut.set_result(args)

            self._post(settle)

        start(done)
        return await asyncio.wait_for(fut, timeout)

    async def join(self) -> None:
        self.client.set_user_name(self._name)
        self.client.update_subscription_profiles(AUDIO_ONLY_PROFILE)
        data, error = await self._call(
            lambda done: self.client.join(
                self.room_url,
                meeting_token=self._token,
                client_settings={
                    "inputs": {
                        "camera": False,
                        "microphone": {
                            "isEnabled": True,
                            "settings": {"customTrack": {"id": self._mic_track.id}},
                        },
                    },
                    "publishing": {"camera": False, "microphone": True},
                },
                completion=done,
            ),
            30,
        )
        if error:
            raise RuntimeError(f"could not join the Daily room: {error}")
        for pid, p in self.client.participants().items():  # people already there
            if pid != "local":
                self._on_joined(p)

    async def leave(self) -> None:
        """Leave (unless Daily already removed the bot), wait for it, then free the client.

        Call it before ``Daily.deinit()``: the native client must be gone by then.
        """
        self._leaving = True
        for t in list(self.transports.values()):
            t.end()
        self.transports.clear()
        if self._released:
            return
        if not self.gone.is_set():
            try:
                await self._call(lambda done: self.client.leave(completion=done), 10)
            except TimeoutError:
                logger.warning("leaving the Daily room timed out")
        self.client.release()
        self._released = True

    # -- events, on the bot's loop -----------------------------------------------------

    def _on_state(self, state: str) -> None:
        if state == "left" and not self._leaving and not self.gone.is_set():
            logger.warning("Daily removed the bot (the room expired or it was ejected)")
            for t in list(self.transports.values()):
                t.end()
            self.gone.set()

    def _on_dialin(self, kind: str, data: Any) -> None:
        if kind in ("error", "warning"):
            logger.warning("dial-in %s: %s", kind, data)
        else:
            logger.info("dial-in %s", kind)
        if kind == "ready":
            self.dialin_ready.set()

    def _on_dtmf(self, data: Any) -> None:
        tone = str((data or {}).get("tone", "")) if isinstance(data, dict) else ""
        if tone and self.on_dtmf is not None:
            self.on_dtmf(tone)

    def _on_joined(self, p: dict) -> None:
        pid = p.get("id")
        info = p.get("info", {})
        if not pid or info.get("isLocal") or pid in self.transports or self._leaving:
            return
        if self.transports:
            logger.warning(
                "%s joined during a call; the agent talks to one person at a time", pid
            )
            return
        t = DailyTransport(pid, self.mic)
        self.transports[pid] = t
        self.client.set_audio_renderer(
            pid,
            t.on_audio,
            audio_source="microphone",
            sample_rate=CALLER_FORMAT.sample_rate,
            callback_interval_ms=CALLER_FORMAT.frame_ms,
        )
        logger.info("%s joined (%s)", pid, info.get("userName", ""))
        self._on_caller(pid, p, t)

    def _on_left(self, p: dict, reason: str) -> None:
        t = self.transports.pop(p.get("id", ""), None)
        if t is not None:
            logger.info("%s left (%s)", t.participant_id, reason)
            t.end()
