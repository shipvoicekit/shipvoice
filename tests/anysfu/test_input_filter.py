"""A noise-cancellation frame processor on Any SFU calls, as RoomIO runs one in a
LiveKit room: the caller's audio reaches it once, in frames of the session's
size and rate, before the session hears it."""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
from livekit import rtc
from livekit.agents import room_io

from shipvoice.anysfu._core import runner
from shipvoice.anysfu._core.audio import PcmAudioInput, PcmFormat

FMT = PcmFormat()  # 48 kHz stereo, 20 ms, as Cloudflare sends it


class Recorder(rtc.FrameProcessor[rtc.AudioFrame]):
    """Keeps every frame it is given, and hands back its samples halved."""

    def __init__(self, fail: bool = False) -> None:
        self.frames: list[rtc.AudioFrame] = []
        self.info: list[dict[str, str]] = []
        self.cleared = self.closed = 0
        self.fail = fail
        self._enabled = True

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value

    def _on_stream_info_updated(self, **info: str) -> None:
        self.info.append(info)

    def _on_stream_info_cleared(self) -> None:
        self.cleared += 1

    def _process(self, frame: rtc.AudioFrame) -> rtc.AudioFrame:
        self.frames.append(frame)
        if self.fail:
            raise RuntimeError("model fell over")
        half = (np.frombuffer(frame.data, dtype="<i2") // 2).astype("<i2")
        return rtc.AudioFrame(
            data=half.tobytes(),
            sample_rate=frame.sample_rate,
            num_channels=1,
            samples_per_channel=frame.samples_per_channel,
        )

    def _close(self) -> None:
        self.closed += 1


def _close(a: np.ndarray, b: np.ndarray) -> bool:
    return (
        len(a) == len(b)
        and int(np.abs(a.astype(int) - b.astype(int)).max(initial=0)) <= 2
    )


def ramp(seconds: float) -> bytes:
    """Stereo 48 kHz s16le whose mono samples count up, so order shows."""
    n = int(seconds * 48000)
    mono = (np.arange(n) % 20000).astype("<i2")
    return np.repeat(mono, 2).astype("<i2").tobytes()


async def _through(inp: PcmAudioInput, pcm: bytes) -> list[rtc.AudioFrame]:
    inp.start()
    for i in range(0, len(pcm), FMT.frame_bytes):
        inp.push_pcm(pcm[i : i + FMT.frame_bytes], i // FMT.frame_bytes + 1)
    inp.close()
    return [f async for f in inp]


def _even(seconds: float) -> np.ndarray:
    """The ramp as the filter path resamples it: to 16 kHz, packet by packet,
    with the resampler that hands back audio with every packet."""
    r = rtc.AudioResampler(
        input_rate=48000,
        output_rate=16000,
        num_channels=1,
        quality=rtc.AudioResamplerQuality.QUICK,
    )
    mono = np.frombuffer(ramp(seconds), dtype="<i2")[::2]
    n = FMT.frame_samples
    out = [
        np.frombuffer(f.data, dtype="<i2")
        for i in range(0, len(mono), n)
        for f in r.push(
            rtc.AudioFrame(
                data=mono[i : i + n].tobytes(),
                sample_rate=48000,
                num_channels=1,
                samples_per_channel=len(mono[i : i + n]),
            )
        )
    ]
    return np.concatenate(out)


async def test_frames_reach_the_filter_at_the_sessions_size_and_rate():
    proc = Recorder()
    inp = PcmAudioInput(FMT)
    inp.use_filter(proc, sample_rate=16000, frame_ms=50, room="call-1", caller="ada")
    out = await _through(inp, ramp(1.0))
    assert proc.frames and {f.sample_rate for f in proc.frames} == {16000}
    # 50 ms asked for, a whole number of the SFU's 20 ms packets given, so the
    # filter's frames arrive at an even pace
    assert {f.samples_per_channel for f in proc.frames} == {640}
    assert {f.num_channels for f in proc.frames} == {1}
    assert {f.sample_rate for f in out} == {16000}
    assert proc.info == [
        {
            "room_name": "call-1",
            "participant_identity": "ada",
            "publication_sid": "TR_call-1",
        }
    ]


async def test_order_and_length_are_kept_and_the_tail_is_not_lost():
    proc = Recorder()
    inp = PcmAudioInput(FMT)
    inp.use_filter(proc, sample_rate=16000, frame_ms=50, room="c", caller="x")
    out = await _through(inp, ramp(1.03))  # not a whole number of 40 ms frames
    got = np.concatenate([np.frombuffer(f.data, dtype="<i2") for f in out])
    ref = _even(1.03)
    assert len(got) == len(ref)
    filtered = len(proc.frames) * 640
    # the resampler dithers, so two runs differ by a sample's last bit
    assert _close(got[:filtered], ref[:filtered] // 2)
    assert _close(got[filtered:], ref[filtered:])  # the tail, unfiltered


async def test_the_filter_is_closed_when_the_call_ends():
    proc = Recorder()
    inp = PcmAudioInput(FMT)
    inp.use_filter(proc, sample_rate=16000, frame_ms=50, room="c", caller="x")
    await _through(inp, ramp(0.2))
    assert proc.cleared == 1 and proc.closed == 1


async def test_a_disabled_filter_is_skipped():
    proc = Recorder()
    proc.enabled = False
    inp = PcmAudioInput(FMT)
    inp.use_filter(proc, sample_rate=16000, frame_ms=50, room="c", caller="x")
    out = await _through(inp, ramp(0.5))
    assert proc.frames == []
    assert sum(f.samples_per_channel for f in out) >= 7000


async def test_a_failing_filter_passes_the_audio_through(caplog):
    proc = Recorder(fail=True)
    inp = PcmAudioInput(FMT)
    inp.use_filter(proc, sample_rate=16000, frame_ms=50, room="c", caller="x")
    with caplog.at_level(logging.WARNING):
        out = await _through(inp, ramp(0.5))
    got = np.concatenate([np.frombuffer(f.data, dtype="<i2") for f in out])
    ref = _even(0.5)
    assert len(got) == len(ref) and _close(got, ref)
    assert "passing the original audio through" in caplog.text
    assert caplog.text.count("filter failed") == 1  # logged once, not per frame


def _start_kwargs(**kw: Any) -> dict[str, Any]:
    return kw


def _room(
    identity: str = "ada", kind: int = rtc.ParticipantKind.PARTICIPANT_KIND_SIP
) -> Any:
    return runner._own_room("call-9", runner.Caller(identity=identity, kind=kind))


def test_the_filter_comes_from_room_options():
    proc = Recorder()
    opts = room_io.RoomOptions(
        audio_input=room_io.AudioInputOptions(
            sample_rate=16000, frame_size_ms=40, noise_cancellation=proc
        )
    )
    got = runner._input_filter(_start_kwargs(room_options=opts), _room())
    assert got == (proc, 16000, 40)


def test_the_older_room_input_options_work_too():
    proc = Recorder()
    old = room_io.RoomInputOptions(noise_cancellation=proc, audio_sample_rate=16000)
    got = runner._input_filter(_start_kwargs(room_input_options=old), _room())
    assert got == (proc, 16000, 50)


def test_a_selector_picks_the_filter_for_the_caller():
    proc = Recorder()
    seen: list[str] = []

    def pick(params: Any) -> Any:
        seen.append(params.participant.identity)
        return (
            proc
            if params.participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
            else None
        )

    opts = room_io.RoomOptions(
        audio_input=room_io.AudioInputOptions(noise_cancellation=pick)
    )
    assert runner._input_filter({"room_options": opts}, _room("ada"))[0] is proc
    assert seen == ["ada"]
    std = _room("bob", rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD)
    assert runner._input_filter({"room_options": opts}, std) is None


def test_no_options_or_no_filter_gives_none():
    assert runner._input_filter({}, _room()) is None
    opts = room_io.RoomOptions(audio_input=room_io.AudioInputOptions())
    assert runner._input_filter({"room_options": opts}, _room()) is None


def test_a_livekit_cloud_option_is_warned_about_once(caplog):
    cloud = rtc.NoiseCancellationOptions(module_id="lk.krisp", options={})
    opts = room_io.RoomOptions(
        audio_input=room_io.AudioInputOptions(noise_cancellation=cloud)
    )
    runner._cloud_warned = False
    with caplog.at_level(logging.WARNING):
        assert runner._input_filter({"room_options": opts}, _room()) is None
        assert runner._input_filter({"room_options": opts}, _room()) is None
    assert caplog.text.count("LiveKit Cloud") == 1
