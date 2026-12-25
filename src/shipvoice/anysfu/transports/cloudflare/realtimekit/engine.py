"""The engine: Cloudflare's RealtimeKit SDK in a process of its own, Chrome or Node.

``meeting_setup`` installs the SDK and its WebRTC library from npm at the exact versions in
``engine/package-lock.json``. ``engine_command`` says how to start an engine, or what is
missing. ``Engine`` runs one and speaks the contract with it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import contract

logger = logging.getLogger("shipvoice.anysfu.realtimekit")

ENGINES = ("chrome", "node")
ENGINE_DIR = Path(__file__).parent / "engine"
MIN_NODE = 20
EXIT_TIMEOUT_S = 5.0
STUCK_S = 30  # nothing at all from an engine that says "alive" every second

CHROMES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)


def setup_command() -> str:
    return f"python {os.path.basename(sys.argv[0])} meeting-setup"


def npm_versions() -> dict[str, str]:
    """The npm packages an engine needs, at their exact versions."""
    return json.loads((ENGINE_DIR / "package.json").read_text())["dependencies"]


def parts_dir() -> Path:
    """Where ``meeting-setup`` puts them: ``RTK_PARTS_DIR``, or a folder in the user's
    cache named after the versions, so a new release never runs on old parts."""
    if chosen := os.environ.get("RTK_PARTS_DIR"):
        return Path(chosen)
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return (
        Path(cache) / "shipvoice" / f"realtimekit-{'-'.join(npm_versions().values())}"
    )


def parts_installed(folder: Path) -> bool:
    for name, version in npm_versions().items():
        try:
            found = json.loads(
                (folder / "node_modules" / name / "package.json").read_text()
            )
        except (OSError, ValueError):
            return False
        if found.get("version") != version:
            return False
    return True


def find_chrome() -> str | None:
    if chosen := os.environ.get("CHROME_PATH"):
        return shutil.which(chosen)
    return next((path for name in CHROMES if (path := shutil.which(name))), None)


def find_node() -> str | None:
    """Node's path, if it is new enough."""
    node = shutil.which("node")
    if node is None:
        return None
    out = subprocess.run(
        [node, "--version"], capture_output=True, text=True, check=False
    )
    major = re.match(r"v(\d+)", out.stdout)
    return node if major and int(major[1]) >= MIN_NODE else None


def engine_command(engine: str) -> list[str]:
    """How to start this engine, or a SystemExit that names what is missing."""
    node, chrome = find_node(), find_chrome()
    if node is None:
        raise SystemExit(
            f'mode="meeting" needs Node.js {MIN_NODE} or newer. Install it, then run: '
            f"{setup_command()}"
        )
    if engine == "chrome" and chrome is None:
        raise SystemExit(
            'engine="chrome" needs Google Chrome or Chromium. Install it (or set '
            f"CHROME_PATH), then run: {setup_command()}"
        )
    folder = parts_dir()
    if not parts_installed(folder):
        raise SystemExit(
            f"RealtimeKit's npm packages are not installed yet. Run: {setup_command()}"
        )
    command = [node, str(ENGINE_DIR / f"{engine}.mjs"), str(folder)]
    return [*command, chrome] if engine == "chrome" and chrome else command


def meeting_setup() -> None:
    """``python agent.py meeting-setup``: install the npm packages the engines need."""
    npm = shutil.which("npm")
    if npm is None or find_node() is None:
        raise SystemExit(
            f"meeting-setup needs Node.js {MIN_NODE} or newer, with npm: https://nodejs.org"
        )
    folder = parts_dir()
    if not parts_installed(folder):
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("package.json", "package-lock.json"):
            shutil.copy(ENGINE_DIR / name, folder / name)
        done = subprocess.run(
            [npm, "ci", "--no-audit", "--no-fund"], cwd=folder, check=False
        )
        if done.returncode or not parts_installed(folder):
            raise SystemExit(f"npm could not install the packages in {folder}")
    for name, version in npm_versions().items():
        print(f"{name} {version}: installed")
    chrome = find_chrome()
    print(
        f"Chrome: {chrome}"
        if chrome
        else 'Chrome: not found. Install it or set CHROME_PATH, or pass engine="node".'
    )


class Engine:
    """One running engine. ``on_event`` gets each event, ``on_audio`` each person's 10 ms.
    A last ``{"type": "left"}`` always comes, also when the process dies."""

    def __init__(
        self,
        command: list[str],
        *,
        on_event: Callable[[dict[str, Any]], None],
        on_audio: Callable[[str, bytes], None],
    ) -> None:
        self._command = command
        self._on_event = on_event
        self._on_audio = on_audio
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._watch: asyncio.Task[None] | None = None
        self._quiet_s = 0
        self._left = False

    async def start(self) -> None:
        # its own session, so Ctrl-C reaches only us and we choose when it leaves
        self._process = await asyncio.create_subprocess_exec(
            *self._command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        self._reader = asyncio.create_task(self._read())
        self._watch = asyncio.create_task(self._watch_for_life())

    def send(self, command: dict[str, Any]) -> None:
        self._write(contract.encode_command(command))

    async def speak(self, pcm: bytes) -> None:
        self._write(contract.encode_audio(pcm))
        assert self._process is not None and self._process.stdin is not None
        await self._process.stdin.drain()

    def _write(self, frame: bytes) -> None:
        stdin = self._process.stdin if self._process else None
        if stdin is None or stdin.is_closing():
            raise ConnectionError("the meeting engine is gone")
        stdin.write(frame)

    async def _read(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        stdout = self._process.stdout
        try:
            while True:
                kind, size = contract.HEADER.unpack(
                    await stdout.readexactly(contract.HEADER.size)
                )
                payload = await stdout.readexactly(size)
                self._quiet_s = 0
                if kind == contract.AUDIO_FRAME:
                    self._on_audio(*contract.decode_person_audio(payload))
                elif kind == contract.JSON_FRAME:
                    event = json.loads(payload)
                    self._left = self._left or event["type"] == "left"
                    self._on_event(event)
        except asyncio.IncompleteReadError:
            pass
        finally:
            self._lost("the meeting engine stopped without leaving")

    async def _watch_for_life(self) -> None:
        """Give up on an engine that hangs. It counts its own seconds, so a pause of this
        whole process (a laptop asleep) is not the engine's silence."""
        while self._quiet_s < STUCK_S:
            await asyncio.sleep(1)
            self._quiet_s += 1
        self._lost(f"nothing from the meeting engine for {STUCK_S} seconds")

    def _lost(self, why: str) -> None:
        if not self._left:
            self._left = True
            logger.warning(why)
            self._on_event({"type": "error", "message": why})
            self._on_event({"type": "left", "reason": "failed"})

    async def aclose(self) -> None:
        """Leave the meeting and wait for the process to end."""
        if self._process is None:
            return
        if self._watch is not None:
            self._watch.cancel()
        with contextlib.suppress(ConnectionError):
            self.send({"type": "leave"})
        try:
            await asyncio.wait_for(self._process.wait(), EXIT_TIMEOUT_S)
        except TimeoutError:
            logger.warning("the meeting engine did not exit; stopping it")
            # closing stdin is its other signal to leave, and Chrome's to close
            if self._process.stdin is not None:
                self._process.stdin.close()
            try:
                await asyncio.wait_for(self._process.wait(), EXIT_TIMEOUT_S)
            except TimeoutError:
                self._process.kill()
                await self._process.wait()
        if self._reader is not None:
            await self._reader
