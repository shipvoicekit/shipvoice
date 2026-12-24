"""SFU-agnostic audio input and output for a LiveKit Agents ``AgentSession``.

``AgentSession`` reads caller audio from ``session.input.audio`` and writes agent speech to
``session.output.audio``. In a LiveKit room, RoomIO fills those slots. Here these two
classes fill them, and a connector (Cloudflare, WHIP, ...) only moves raw PCM between them
and its SFU:

- ``PcmAudioInput.push_pcm(pcm)``: interleaved s16le PCM from the SFU, any rate/channels.
- ``PcmAudioOutput(send)``: calls ``send(frame)`` with one fixed-size PCM frame at a time,
  paced in real time, a few frames ahead. With ``keepalive`` it sends silence between
  utterances, so SFUs that close idle media sockets (Cloudflare's ingest adapter does)
  stay connected.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import numpy as np
from livekit import rtc
from livekit.agents.voice import io

from .stats import InboundStats, OutboundStats

logger = logging.getLogger("shipvoice.anysfu.audio")

AGENT_INPUT_SAMPLE_RATE = 24000  # what RoomIO feeds AgentSession by default

_SENTINEL = object()


@dataclass(frozen=True)
class PcmFormat:
    """Interleaved signed 16-bit little-endian PCM as the SFU sends or expects it."""

    sample_rate: int = 48000
    channels: int = 2
    frame_ms: int = 20

    @property
    def frame_samples(self) -> int:
        return self.sample_rate * self.frame_ms // 1000

    @property
    def frame_bytes(self) -> int:
        return self.frame_samples * self.channels * 2

    @property
    def frame_seconds(self) -> float:
        return self.frame_ms / 1000

    def duration(self, nbytes: int) -> float:
        return nbytes / (self.channels * 2) / self.sample_rate


def downmix(pcm: bytes, channels: int) -> bytes:
    """Interleaved multi-channel s16le to mono (average)."""
    if channels == 1:
        return pcm
    samples = np.frombuffer(pcm, dtype="<i2")
    samples = samples[: samples.size - samples.size % channels]
    mixed = samples.reshape(-1, channels).astype(np.int32).sum(axis=1) // channels
    return mixed.astype("<i2").tobytes()


def upmix(pcm: bytes, channels: int) -> bytes:
    """Mono s16le to interleaved multi-channel (copies)."""
    if channels == 1:
        return pcm
    return np.repeat(np.frombuffer(pcm, dtype="<i2"), channels).astype("<i2").tobytes()


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


class PcmAudioInput(io.AudioInput):
    """Caller audio: PCM pushed by a connector, downmixed and resampled for the agent."""

    def __init__(
        self,
        fmt: PcmFormat | None = None,
        *,
        stats: InboundStats | None = None,
        label: str = "ShipVoice",
        output_sample_rate: int = AGENT_INPUT_SAMPLE_RATE,
    ) -> None:
        super().__init__(label=label)
        self.fmt = fmt or PcmFormat()
        self.stats = stats or InboundStats()
        self._queue: asyncio.Queue[rtc.AudioFrame | object] = asyncio.Queue()
        self._resampler = (
            rtc.AudioResampler(
                input_rate=self.fmt.sample_rate,
                output_rate=output_sample_rate,
                num_channels=1,
            )
            if self.fmt.sample_rate != output_sample_rate
            else None
        )
        self._attached = True
        self._closed = False
        self._accepting = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._filter: rtc.FrameProcessor[rtc.AudioFrame] | None = None
        self._rate = output_sample_rate
        self._frame_bytes = 0
        self._pending = bytearray()
        self._filter_failed = False

    def use_filter(
        self,
        processor: rtc.FrameProcessor[rtc.AudioFrame],
        *,
        sample_rate: int,
        frame_ms: int,
        room: str,
        caller: str,
    ) -> None:
        """Run the caller's audio through a noise-cancellation frame processor, as
        RoomIO does in a LiveKit room: once per frame of ``frame_ms`` at
        ``sample_rate``, before the session hears it. Call it before ``start``."""
        self._filter = processor
        self._rate = sample_rate
        # A filter that runs its model on its own thread needs
        # its frames at an even pace. So a frame here is a whole number of the
        # SFU's own frames (50 ms becomes 40 ms with 20 ms packets), and the
        # resampler hands back audio with every packet: LiveKit's higher
        # qualities hold it back for up to 108 ms at 8 to 16 kHz.
        packets = max(1, round(frame_ms / self.fmt.frame_ms))
        self._frame_bytes = sample_rate * packets * self.fmt.frame_ms // 1000 * 2
        self._resampler = (
            rtc.AudioResampler(
                input_rate=self.fmt.sample_rate,
                output_rate=sample_rate,
                num_channels=1,
                quality=rtc.AudioResamplerQuality.QUICK,
            )
            if self.fmt.sample_rate != sample_rate
            else None
        )
        processor._on_stream_info_updated(
            room_name=room, participant_identity=caller, publication_sid=f"TR_{room}"
        )

    def start(self) -> None:
        """Accept audio from now on. Earlier audio is dropped, so it can't pile up before the
        session reads it. Call it on the session's event loop: ``push_pcm`` and ``close`` may
        then be called from any thread."""
        self._loop = asyncio.get_running_loop()
        self._accepting = True

    def _put(self, item: rtc.AudioFrame | object) -> None:
        loop = self._loop
        if loop is None or _running_loop() is loop:
            self._queue.put_nowait(item)
        elif not loop.is_closed():
            loop.call_soon_threadsafe(self._queue.put_nowait, item)

    def push_pcm(self, pcm: bytes, seq: int = 0) -> None:
        """One chunk of caller audio. ``seq`` (if the SFU numbers packets) feeds loss stats."""
        if self._closed or not self._attached or not self._accepting or not pcm:
            return
        self.stats.on_packet(seq, self.fmt.duration(len(pcm)))
        mono = downmix(pcm, self.fmt.channels)
        frame = rtc.AudioFrame(
            data=mono,
            sample_rate=self.fmt.sample_rate,
            num_channels=1,
            samples_per_channel=len(mono) // 2,
        )
        frames = self._resampler.push(frame) if self._resampler else [frame]
        for out in frames:
            if self._filter is None:
                self._put(out)
            else:
                self._pending += bytes(out.data)
        while self._filter is not None and len(self._pending) >= self._frame_bytes:
            chunk = bytes(self._pending[: self._frame_bytes])
            del self._pending[: self._frame_bytes]
            self._put(self._filtered(self._frame(chunk)))

    def _frame(self, mono: bytes) -> rtc.AudioFrame:
        return rtc.AudioFrame(
            data=mono,
            sample_rate=self._rate,
            num_channels=1,
            samples_per_channel=len(mono) // 2,
        )

    def _filtered(self, frame: rtc.AudioFrame) -> rtc.AudioFrame:
        proc = self._filter
        if proc is None or not proc.enabled:
            return frame
        try:
            return proc._process(frame)
        except Exception:
            if not self._filter_failed:
                self._filter_failed = True
                logger.warning(
                    "the noise-cancellation filter failed, passing the original audio "
                    "through",
                    exc_info=True,
                )
            return frame

    def _end_filter(self) -> None:
        """The call is over: hand on the last part frame unfiltered, then close the
        filter, as RoomIO closes it when the caller's track ends."""
        proc, self._filter = self._filter, None
        if proc is None:
            return
        if self._pending:
            self._put(self._frame(bytes(self._pending)))
            self._pending.clear()
        with contextlib.suppress(Exception):
            proc._on_stream_info_cleared()
        try:
            proc._close()
        except Exception:
            logger.warning(
                "the noise-cancellation filter failed to close", exc_info=True
            )

    def on_attached(self) -> None:
        self._attached = True
        super().on_attached()

    def on_detached(self) -> None:
        self._attached = False
        super().on_detached()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._end_filter()
            self._put(_SENTINEL)

    async def __anext__(self) -> rtc.AudioFrame:
        item = await self._queue.get()
        if item is _SENTINEL:
            raise StopAsyncIteration
        return item  # type: ignore[return-value]


# trim_lead_silence: below this peak (about -40 dBFS) a frame counts as silence; keep this
# much of it before the first sound, and never drop more than MAX_TRIM_S
SILENCE_PEAK = 328
LEAD_IN_S = 0.03
MAX_TRIM_S = 1.0


class PcmAudioOutput(io.AudioOutput):
    """Agent speech: fixed-size PCM frames handed to ``send``, paced in real time.

    Audio is buffered locally and released one frame at a time, ``lead_frames`` ahead of
    real time. ``clear_buffer`` (barge-in) drops everything not yet sent, so at most
    ``lead_frames`` of stale speech reach the caller.

    If ``send`` raises ``ConnectionError`` the output stops and ``on_disconnected`` runs,
    so the connector can end or reconnect the call.
    """

    def __init__(
        self,
        send: Callable[[bytes], Awaitable[None]],
        fmt: PcmFormat | None = None,
        *,
        stats: OutboundStats | None = None,
        keepalive: bool = True,
        lead_frames: int = 3,
        label: str = "ShipVoice",
        on_disconnected: Callable[[], None] | None = None,
    ) -> None:
        self.fmt = fmt or PcmFormat()
        super().__init__(
            label=label,
            next_in_chain=None,
            sample_rate=self.fmt.sample_rate,  # AgentSession resamples TTS audio to this
            capabilities=io.AudioOutputCapabilities(pause=True),
        )
        self._send = send
        self.stats = stats or OutboundStats()
        self.keepalive = keepalive
        self.lead_frames = lead_frames
        self._on_disconnected = on_disconnected
        self._silence = b"\x00" * self.fmt.frame_bytes
        self._buf = bytearray()  # wire PCM not yet sent
        self._buf_event = asyncio.Event()
        self._paused = asyncio.Event()
        self._paused.set()  # set means "playing"

        self._pushed_duration = 0.0  # this segment's audio handed to us
        self._sent_duration = 0.0  # this segment's audio sent
        self._flush_task: asyncio.Task[None] | None = None
        self._interrupted = asyncio.Event()
        self._drained = asyncio.Event()
        self._pacer_task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.disconnected = False
        # trim_lead_silence: leading silence of the first reply, held back, not sent
        self._trimming = False
        self._held = bytearray()
        self._held_s = 0.0
        self._trimmed_s = 0.0
        self.trimmed_s = 0.0  # how much leading silence was dropped, for logs

    def start(self) -> None:
        """Start sending. Call it on the session's event loop."""
        if self._pacer_task is None:
            self._loop = asyncio.get_running_loop()
            self._pacer_task = asyncio.create_task(self._pace())

    async def aclose(self) -> None:
        tasks = [t for t in (self._pacer_task, self._flush_task) if t and not t.done()]
        if not tasks:
            return
        loop = self._loop
        if loop is not None and _running_loop() is not loop:
            if not loop.is_closed():
                with contextlib.suppress(RuntimeError):
                    await asyncio.wrap_future(
                        asyncio.run_coroutine_threadsafe(self.aclose(), loop)
                    )
            return
        for task in (self._pacer_task, self._flush_task):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    def trim_lead_silence(self) -> None:
        """Drop the silence a text-to-speech voice starts its first reply with, keeping
        ``LEAD_IN_S`` of it so the first sound isn't clipped. Only the first reply, and
        only before its first sound: nothing inside speech or in later replies is touched.
        For a phone call the customer just answered, where that silence is dead air."""
        self._trimming = True

    def _trim(self, frame: rtc.AudioFrame) -> rtc.AudioFrame | None:
        """While trimming: hold a quiet frame back (None), or end trimming at the first
        sound and return it with the held lead-in in front."""
        samples = np.frombuffer(bytes(frame.data), dtype=np.int16)
        if samples.size and int(np.abs(samples.astype(np.int32)).max()) < SILENCE_PEAK:
            if self._trimmed_s + frame.duration <= MAX_TRIM_S:
                self._held += bytes(frame.data)
                self._held_s += frame.duration
                keep = int(LEAD_IN_S * frame.sample_rate) * frame.num_channels * 2
                if len(self._held) > keep:
                    drop = len(self._held) - keep
                    drop -= drop % (2 * frame.num_channels)
                    del self._held[:drop]
                    self._trimmed_s += drop / (
                        2 * frame.num_channels * frame.sample_rate
                    )
                return None
        return self._release_held(frame)

    def _release_held(
        self, frame: rtc.AudioFrame | None = None
    ) -> rtc.AudioFrame | None:
        """Stop trimming; the held lead-in, followed by ``frame``, as one frame."""
        self._trimming = False
        self.trimmed_s = self._trimmed_s
        if self._trimmed_s:
            logger.info("trimmed %.0f ms of leading silence", self._trimmed_s * 1000)
        held, self._held = bytes(self._held), bytearray()
        if frame is None and not held:
            return None
        if frame is None:
            rate, ch = self.fmt.sample_rate, 1
        else:
            rate, ch = frame.sample_rate, frame.num_channels
        data = held + (bytes(frame.data) if frame is not None else b"")
        return rtc.AudioFrame(
            data=data,
            sample_rate=rate,
            num_channels=ch,
            samples_per_channel=len(data) // (2 * ch),
        )

    # -- AudioOutput -------------------------------------------------------------------

    async def capture_frame(self, frame: rtc.AudioFrame) -> None:
        await super().capture_frame(frame)
        if self._trimming:
            kept = self._trim(frame)
            if kept is None:
                return
            frame = kept

        if self._flush_task and not self._flush_task.done():
            logger.error("capture_frame called while a flush is in progress")
            await self._flush_task

        self._push(frame)

    def _push(self, frame: rtc.AudioFrame) -> None:
        if not self._pushed_duration:
            self._sent_duration = 0.0
            self._drained.clear()
            self._interrupted.clear()
            self.on_playback_started(created_at=time.time())

        self._pushed_duration += frame.duration
        data = bytes(frame.data)
        if frame.num_channels == 1:
            data = upmix(data, self.fmt.channels)
        elif frame.num_channels != self.fmt.channels:
            data = upmix(downmix(data, frame.num_channels), self.fmt.channels)
        self._buf += data
        self._buf_event.set()

    def flush(self) -> None:
        if self._trimming:
            # a first reply that was all silence: send what was held, so it still ends
            held = self._release_held()
            if held is not None:
                self._push(held)
        super().flush()
        if not self._pushed_duration:
            return
        if self._flush_task and not self._flush_task.done():
            logger.error("flush called while a previous flush is in progress")
            self._flush_task.cancel()
        self._flush_task = asyncio.create_task(self._wait_for_playout())

    def clear_buffer(self) -> None:
        self._buf.clear()
        self._held.clear()
        if self._pushed_duration:
            if not self._interrupted.is_set():
                self.stats.interruptions += 1
            self._interrupted.set()

    def pause(self) -> None:
        super().pause()
        self._paused.clear()

    def resume(self) -> None:
        super().resume()
        self._paused.set()

    # -- internals ---------------------------------------------------------------------

    async def _wait_for_playout(self) -> None:
        done = asyncio.create_task(self._drained.wait())
        interrupted = asyncio.create_task(self._interrupted.wait())
        try:
            await asyncio.wait([done, interrupted], return_when=asyncio.FIRST_COMPLETED)
            # clear_buffer empties the buffer too, so "drained" can fire with it; it loses
            was_interrupted = self._interrupted.is_set()
        finally:
            done.cancel()
            interrupted.cancel()

        if was_interrupted:
            position = min(self._sent_duration, self._pushed_duration)
        else:
            # the last frames were sent lead_frames ahead; let them play out
            await asyncio.sleep(self.lead_frames * self.fmt.frame_seconds)
            position = self._pushed_duration

        self.on_playback_finished(
            playback_position=position, interrupted=was_interrupted
        )
        self._pushed_duration = 0.0
        self._interrupted.clear()

    def _speech_ready(self) -> bool:
        return bool(self._buf) and self._paused.is_set()

    async def _pace(self) -> None:
        frame_s = self.fmt.frame_seconds
        lead_s = self.lead_frames * frame_s
        next_at = time.monotonic()
        idle = True  # last frame sent was silence (or nothing)
        while True:
            if not self._speech_ready():
                if (
                    self._pushed_duration
                    and not self._buf
                    and not self._interrupted.is_set()
                    and self._flush_task
                    and not self._flush_task.done()
                ):
                    self._drained.set()
                if not self.keepalive:
                    self._buf_event.clear()
                    await self._buf_event.wait()
                    await self._paused.wait()
                    next_at = time.monotonic() - lead_s  # fresh lead after silence
                    idle = False
                    continue
                chunk = self._silence
                idle = True
            else:
                if idle:
                    # speech after silence: send the lead right away
                    next_at = min(next_at, time.monotonic() - lead_s)
                    idle = False
                chunk = bytes(self._buf[: self.fmt.frame_bytes])
                del self._buf[: self.fmt.frame_bytes]
                if len(chunk) < self.fmt.frame_bytes:
                    chunk += self._silence[len(chunk) :]
                self._sent_duration += frame_s

            # late only when it ate the whole lead (the SFU would run dry)
            lateness = time.monotonic() - (next_at + lead_s)
            sent_at = time.monotonic()
            try:
                await self._send(chunk)
            except ConnectionError:
                logger.warning("SFU audio socket gone; stopping agent audio")
                self._buf.clear()
                self.disconnected = True
                if self._pushed_duration:
                    self._interrupted.set()
                if self._on_disconnected:
                    self._on_disconnected()
                return
            if chunk is not self._silence:
                self.stats.on_frame(lateness, time.monotonic() - sent_at)

            next_at += frame_s
            delay = next_at - time.monotonic()
            if delay > 0:
                # wake early if speech arrives while we are idling on silence
                if idle:
                    self._buf_event.clear()
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(self._buf_event.wait(), delay)
                else:
                    await asyncio.sleep(delay)
            elif delay < -0.5:
                next_at = time.monotonic()  # fell far behind (event loop stall); resync
