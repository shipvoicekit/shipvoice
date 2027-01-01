"""Host a transport's aiohttp app: logging, ``--help``, a public URL, then serve.

Each transport's ``run_app(server)`` builds its app and hands it to ``serve``. Everything
here is SFU-agnostic.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import shutil
import signal
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from aiohttp import web

from .capacity import Capacity

logger = logging.getLogger("shipvoice.anysfu")

_TUNNEL_URL = re.compile(rb"https://[a-z0-9-]+\.trycloudflare\.com")


def serve(
    make_app: Callable[[str], Awaitable[web.Application]],
    *,
    public_url: str = "",
    host: str = "0.0.0.0",
    port: int = 8080,
    tunnel: bool = True,
    help_text: str = "",
) -> None:
    """Serve ``await make_app(public_url)`` until interrupted (blocking).

    Without ``public_url``, a ``cloudflared`` quick tunnel to ``port`` provides one when
    ``tunnel`` is on and ``cloudflared`` is installed. If the app holds a ``Capacity``
    (``CAPACITY``), the first SIGTERM or Ctrl-C drains it before stopping; a second stops at
    once.
    """
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
        )
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help", "help"):
        print(help_text.format(prog=os.path.basename(sys.argv[0])))
        return

    async def build() -> web.Application:
        url = public_url.rstrip("/")
        stop_tunnel: Callable[[], None] | None = None
        if not url:
            if not (tunnel and shutil.which("cloudflared")):
                raise SystemExit(
                    "PUBLIC_URL is not set. The SFU must reach this server over https: set "
                    "PUBLIC_URL, or install cloudflared and a quick tunnel starts for you."
                )
            url, stop_tunnel = await quick_tunnel(port)
        app = await make_app(url)
        if stop_tunnel is not None:

            async def _stop(_: web.Application) -> None:
                stop_tunnel()

            app.on_cleanup.append(_stop)
        logger.info("ready: open %s", url)
        return app

    async def main() -> None:
        app = await build()
        runner = web.AppRunner(
            app,
            access_log=None,  # SFU callback URLs can carry secrets in the query string
            handle_signals=False,
        )
        await runner.setup()
        await web.TCPSite(runner, host, port).start()
        stop = asyncio.Event()
        try:
            with on_stop_signals(app.get(CAPACITY), stop.set):
                await stop.wait()
        finally:
            await runner.cleanup()

    asyncio.run(main())


CAPACITY = web.AppKey("capacity", Capacity)


@contextlib.contextmanager
def on_stop_signals(capacity: Capacity | None, stop: Callable[[], None]) -> Any:
    """While inside: the first SIGTERM or SIGINT drains ``capacity`` (if any) and then calls
    ``stop``; a second calls ``stop`` at once. The autoscaler's own signal
    (``asked_to_leave``) is not counted: a host that stops the worker after it cuts no call."""
    loop = asyncio.get_running_loop()
    draining: list[asyncio.Task[Any]] = []

    async def drain_then_stop() -> None:
        assert capacity is not None
        await capacity.drain()
        stop()

    def on_signal() -> None:
        if capacity is not None and draining and capacity.asked_to_leave:
            capacity.asked_to_leave = False
            logger.info("the host is stopping this worker too; still draining")
            return
        if capacity is None or draining:
            if draining:
                logger.warning("second stop signal: ending live calls now")
            stop()
            return
        draining.append(loop.create_task(drain_then_stop()))

    signals = (signal.SIGINT, signal.SIGTERM)
    installed = []
    for sig in signals:
        with contextlib.suppress(
            NotImplementedError, RuntimeError
        ):  # Windows, not main thread
            loop.add_signal_handler(sig, on_signal)
            installed.append(sig)
    try:
        yield on_signal
    finally:
        for sig in installed:
            loop.remove_signal_handler(sig)
        for t in draining:
            t.cancel()


async def quick_tunnel(port: int) -> tuple[str, Callable[[], None]]:
    """Start ``cloudflared tunnel --url http://localhost:{port}``; return its URL and a stop."""
    logger.info("PUBLIC_URL not set; starting a cloudflared quick tunnel")
    proc = await asyncio.create_subprocess_exec(
        "cloudflared",
        "tunnel",
        "--no-autoupdate",
        "--url",
        f"http://localhost:{port}",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    assert proc.stderr is not None
    stderr = proc.stderr

    async def find_url() -> str | None:
        while line := await stderr.readline():
            if m := _TUNNEL_URL.search(line):
                return m.group(0).decode()
        return None

    def stop() -> None:
        if proc.returncode is None:
            proc.terminate()

    url = None
    with contextlib.suppress(asyncio.TimeoutError):
        url = await asyncio.wait_for(find_url(), 30)
    if not url:
        stop()
        raise SystemExit(
            "cloudflared did not print a tunnel URL; set PUBLIC_URL instead"
        )
    drain = asyncio.create_task(_drain(stderr))  # keep cloudflared's pipe from filling
    proc._drain_task = drain  # type: ignore[attr-defined]  # keep a reference
    return url, stop


async def _drain(stream: asyncio.StreamReader) -> None:
    with contextlib.suppress(Exception):
        while await stream.readline():
            pass


def update_env_file(path: Path, values: dict[str, str]) -> None:
    """Set ``KEY=value`` lines in a .env file, keeping every other line. Created mode 600."""
    lines = path.read_text().splitlines() if path.exists() else []
    left = dict(values)
    out = []
    for line in lines:
        key = line.split("=", 1)[0].strip().removeprefix("export ").strip()
        if "=" in line and not line.lstrip().startswith("#") and key in left:
            out.append(f"{key}={left.pop(key)}")
        else:
            out.append(line)
    out += [f"{k}={v}" for k, v in left.items()]
    if not path.exists():
        path.touch(mode=0o600)
    path.write_text("\n".join(out) + "\n")
