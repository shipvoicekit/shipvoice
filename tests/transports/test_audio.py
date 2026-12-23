import asyncio

import numpy as np
from livekit import rtc

from shipvoice.transports._core.audio import (
    PcmAudioInput,
    PcmAudioOutput,
    PcmFormat,
    downmix,
    upmix,
)

FMT = PcmFormat()  # 48 kHz stereo, 20 ms


def tone(seconds: float, rate: int = 48000, channels: int = 1) -> rtc.AudioFrame:
    n = int(seconds * rate)
    mono = (np.sin(np.arange(n) * 2 * np.pi * 440 / rate) * 8000).astype("<i2")
    data = np.repeat(mono, channels) if channels == 2 else mono
    return rtc.AudioFrame(
        data=data.tobytes(),
        sample_rate=rate,
        num_channels=channels,
        samples_per_channel=n,
    )


def is_silence(b: bytes) -> bool:
    return not any(b)


def test_channel_conversion_roundtrip():
    mono = np.array([1, -2, 300, -32768, 32767], dtype="<i2").tobytes()
    assert downmix(upmix(mono, 2), 2) == mono
    assert downmix(mono, 1) == mono


async def test_input_downmixes_and_resamples_to_24k():
    inp = PcmAudioInput(FMT)
    inp.push_pcm(bytes(FMT.frame_bytes), 1)  # before start(): dropped
    inp.start()
    stereo = bytes(tone(0.2, channels=2).data)
    for i in range(10):
        inp.push_pcm(stereo[i * FMT.frame_bytes : (i + 1) * FMT.frame_bytes], i + 1)
    inp.close()
    frames = [f async for f in inp]
    assert {f.sample_rate for f in frames} == {24000}
    assert {f.num_channels for f in frames} == {1}
    assert 4000 <= sum(f.samples_per_channel for f in frames) <= 4800
    assert inp.stats.packets == 10


async def test_input_other_formats():
    inp = PcmAudioInput(
        PcmFormat(sample_rate=16000, channels=1), output_sample_rate=16000
    )
    inp.start()
    inp.push_pcm(bytes(tone(0.1, rate=16000).data))
    inp.close()
    frames = [f async for f in inp]
    assert sum(f.samples_per_channel for f in frames) == 1600


async def test_output_paces_in_real_time_and_reports_playout():
    sent: list[bytes] = []

    async def send(b: bytes) -> None:
        sent.append(b)

    out = PcmAudioOutput(send, FMT, keepalive=False)
    out.start()
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await out.capture_frame(tone(0.5))
    out.flush()
    ev = await asyncio.wait_for(out.wait_for_playout(), 3)
    elapsed = loop.time() - t0

    assert not ev.interrupted
    assert abs(ev.playback_position - 0.5) < 0.01
    assert 0.4 <= elapsed <= 1.0, elapsed  # paced, not dumped at once
    assert all(len(p) == FMT.frame_bytes for p in sent)
    assert len(sent) == 25
    assert out.stats.frames == 25
    await out.aclose()


async def test_keepalive_sends_silence_between_utterances():
    sent: list[bytes] = []

    async def send(b: bytes) -> None:
        sent.append(b)

    out = PcmAudioOutput(send, FMT, keepalive=True)
    out.start()
    await asyncio.sleep(0.2)
    idle = len(sent)
    assert 7 <= idle <= 12, idle  # ~one silent frame per 20 ms
    assert all(is_silence(b) for b in sent)

    await out.capture_frame(tone(0.2))
    out.flush()
    ev = await asyncio.wait_for(out.wait_for_playout(), 2)
    assert not ev.interrupted
    speech = [b for b in sent if not is_silence(b)]
    assert len(speech) == 10
    assert out.stats.frames == 10  # silence is not counted as agent audio
    await out.aclose()


async def test_clear_buffer_interrupts_quickly():
    sent: list[bytes] = []

    async def send(b: bytes) -> None:
        sent.append(b)

    out = PcmAudioOutput(send, FMT)
    out.start()
    await out.capture_frame(tone(3.0))
    out.flush()
    await asyncio.sleep(0.3)
    out.clear_buffer()
    ev = await asyncio.wait_for(out.wait_for_playout(), 1)
    assert ev.interrupted
    assert 0.2 <= ev.playback_position <= 0.5
    n = len([b for b in sent if not is_silence(b)])
    await asyncio.sleep(0.2)
    assert (
        len([b for b in sent if not is_silence(b)]) == n
    )  # only silence after barge-in
    await out.aclose()


async def test_send_failure_reports_disconnect():
    lost = asyncio.Event()

    async def send(b: bytes) -> None:
        raise ConnectionError("gone")

    out = PcmAudioOutput(send, FMT, on_disconnected=lost.set)
    out.start()
    await asyncio.wait_for(lost.wait(), 1)
    assert out.disconnected
    await out.aclose()
