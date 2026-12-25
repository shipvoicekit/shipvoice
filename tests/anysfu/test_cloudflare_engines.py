"""The two real engines, with a fake SDK and real WebRTC in between: what the agent says
goes out through the engine and comes back as a person's voice. Needs Node, Chrome and
``meeting-setup``'s packages, so it is skipped where those aren't installed."""

import asyncio
import json
import time
from pathlib import Path

import numpy as np
import pytest

from shipvoice.anysfu.transports.cloudflare.realtimekit import engine

SDK = Path(__file__).parent / "fake_rtk_sdk.js"
PARTS = engine.parts_dir()

pytestmark = pytest.mark.skipif(
    not (engine.find_node() and engine.parts_installed(PARTS)),
    reason="needs Node and meeting-setup",
)


class Seat:
    """One engine, and everything it said."""

    def __init__(self, command):
        self.events = []
        self.audio = bytearray()
        self.engine = engine.Engine(
            command, on_event=self.events.append, on_audio=self._audio
        )

    def _audio(self, person, pcm):
        assert person == "john-1"
        assert len(pcm) == 960  # 10 ms at 48 kHz, whatever WebRTC decoded to
        self.audio += pcm

    def types(self):
        return [e["type"] for e in self.events if e["type"] not in ("played", "alive")]

    async def until(self, check, timeout=15):
        async with asyncio.timeout(timeout):
            while not check():
                await asyncio.sleep(0.01)

    async def joined(self, token="good"):
        await self.engine.start()
        await self.until(lambda: "ready" in self.types())
        self.engine.send({"type": "join", "token": token})
        await self.until(lambda: {"joined", "left"} & set(self.types()))

    def chat(self, text):
        self.engine.send({"type": "chat", "text": text})

    async def speak(self, seconds, hz=440):
        """A tone, 20 ms at a time in real time, as the agent's voice arrives."""
        n = int(seconds * 48000)
        tone = np.sin(np.arange(n) * 2 * np.pi * hz / 48000) * 12000
        data = tone.astype("<i2").tobytes()
        for at in range(0, len(data), 1920):
            await self.engine.speak(data[at : at + 1920])
            await asyncio.sleep(0.019)

    def played(self):
        return max([e["samples"] for e in self.events if e["type"] == "played"] or [0])


@pytest.fixture(params=engine.ENGINES)
async def seat(request, tmp_path, monkeypatch):
    if request.param == "chrome" and engine.find_chrome() is None:
        pytest.skip("needs Chrome")
    # the real WebRTC library next to the fake SDK
    modules = tmp_path / "node_modules"
    fake = modules / "@cloudflare" / "realtimekit"
    fake.mkdir(parents=True)
    version = engine.npm_versions()["@cloudflare/realtimekit"]
    (fake / "package.json").write_text(
        json.dumps(
            {
                "version": version,
                "exports": {".": "./sdk.js", "./inlined": "./sdk.js"},
            }
        )
    )
    (fake / "sdk.js").write_text(SDK.read_text())
    for folder in (PARTS / "node_modules").iterdir():
        if folder.name not in ("@cloudflare", ".bin"):
            (modules / folder.name).symlink_to(folder.resolve())
    monkeypatch.setenv("RTK_PARTS_DIR", str(tmp_path))
    seat = Seat(engine.engine_command(request.param))
    yield seat
    await seat.engine.aclose()


def loudest_hz(pcm):
    x = np.frombuffer(bytes(pcm), dtype="<i2").astype(float)
    return np.argmax(np.abs(np.fft.rfft(x * np.hanning(x.size)))) * 48000 / x.size


async def test_the_agents_voice_goes_out_and_a_persons_comes_in(seat):
    await seat.joined()
    await seat.until(lambda: "person_joined" in seat.types())
    assert {"type": "person_joined", "id": "john-1", "name": "John Doe"} in seat.events
    await seat.until(lambda: seat.audio)
    await asyncio.sleep(0.5)  # WebRTC settles
    seat.audio.clear()
    await seat.speak(2)
    second = bytes(seat.audio[-96000:])
    assert loudest_hz(second) == pytest.approx(440, abs=5)
    assert np.abs(np.frombuffer(second, "<i2")).max() > 3000
    await seat.until(lambda: seat.played() == 96000)


async def test_clear_drops_what_has_not_played(seat):
    await seat.joined()
    await seat.until(lambda: seat.audio)
    await seat.engine.speak(np.full(48000 * 5, 9000, "<i2").tobytes())
    await asyncio.sleep(0.3)
    seat.engine.send({"type": "clear"})
    await seat.until(lambda: seat.played() == 48000 * 5, timeout=2)


async def test_people_chat_mute_and_reconnect(seat):
    await seat.joined()
    await seat.until(lambda: seat.audio)
    seat.chat("hello")
    await seat.until(lambda: "chat" in seat.types())
    # its own message is not repeated to it
    assert [e for e in seat.events if e["type"] == "chat"] == [
        {"type": "chat", "id": "john", "name": "John Doe", "text": "hi George"}
    ]
    seat.chat("fail")
    await seat.until(lambda: "log" in seat.types())
    seat.chat("mute")
    await seat.until(lambda: "muted" in seat.types())
    await asyncio.sleep(0.1)
    seat.audio.clear()
    await asyncio.sleep(0.2)
    assert not seat.audio
    seat.chat("reconnect")
    await seat.until(lambda: seat.types().count("person_joined") == 2)
    assert seat.types().count("joined") == 2
    assert "left" not in seat.types()

    # the seat this agent left behind is not a person
    assert "agent-0" not in [e.get("id") for e in seat.events]


async def test_a_hosts_mute_silences_the_agent(seat):
    async def loudness():
        seat.audio.clear()
        await seat.speak(1)
        return np.abs(
            np.frombuffer(bytes(seat.audio[-48000:]), "<i2").astype(int)
        ).max()

    await seat.joined()
    await seat.until(lambda: seat.audio)
    await asyncio.sleep(0.5)
    assert await loudness() > 3000
    seat.chat("host-mutes")
    await seat.until(lambda: {"type": "silenced", "on": True} in seat.events)
    await asyncio.sleep(0.3)
    assert await loudness() < 50
    seat.chat("host-allows")
    await seat.until(lambda: {"type": "silenced", "on": False} in seat.events)
    assert await loudness() > 3000


async def test_a_python_stall_keeps_only_the_newest_audio(seat):
    await seat.joined()
    await seat.until(lambda: seat.audio)
    seat.audio.clear()
    time.sleep(6)  # this whole loop stops reading
    await asyncio.sleep(0.3)
    behind = len(seat.audio) / 96000
    assert 0.3 < behind < 4.5
    alive = [e for e in seat.events if e["type"] == "alive"]
    assert len(alive) >= 5  # events are never dropped


@pytest.mark.parametrize(("how", "reason"), [("end", "ended"), ("kick", "kicked")])
async def test_the_meeting_ends(seat, how, reason):
    await seat.joined()
    seat.chat(how)
    await seat.until(lambda: "left" in seat.types())
    assert {"type": "left", "reason": reason} in seat.events


async def test_a_refused_token(seat):
    await seat.joined("bad")
    await seat.until(lambda: "left" in seat.types())
    assert seat.types()[-2:] == ["error", "left"]
    assert "Invalid auth token" in [e.get("message") for e in seat.events]


async def test_the_engine_exits_when_python_is_gone(seat):
    await seat.joined()
    process = seat.engine._process
    process.stdin.close()
    await asyncio.wait_for(process.wait(), 5)
    assert process.returncode == 0
