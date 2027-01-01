"""Run autoscaled LiveKit workers on Cloudflare Containers.

``shipvoice-sdk autoscale cloudflare agent.py --name front-desk`` writes the Worker you deploy
with wrangler into a ``cloudflare`` folder beside your agent. The rest runs in its containers:

- ``CloudflareProvider``: how the scaler starts a worker, by asking your Worker to start a
  container for it (``POST <url>/workers/<id>/start``). Each worker is one container behind
  its own Durable Object.
- ``backend``: the FastAPI app that decides how many workers to keep.
- ``python -m shipvoice.autoscale.cloudflare <agent>``: the container's command. It answers
  the Durable Object's health check, keeps the Durable Object awake while calls run (it
  stops its container after a stretch with no requests, and calls send none), runs your
  agent as ``python <agent> start`` (or ``python -m <module> start``), drains on SIGTERM,
  and reports how the worker ended to your backend.

Settings, read from the environment: ``SHIPVOICE_AUTOSCALE_PROVIDER=cloudflare`` and
``SHIPVOICE_AUTOSCALE_CLOUDFLARE_URL`` (your Worker's URL) in the backend; the Worker passes
``SHIPVOICE_AUTOSCALE_ID``, ``SHIPVOICE_AUTOSCALE_API`` and the URL to each container.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.request
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any

from ._process import run_agent

if TYPE_CHECKING:
    from fastapi import FastAPI

URL_ENV = "SHIPVOICE_AUTOSCALE_CLOUDFLARE_URL"
ID_ENV = "SHIPVOICE_AUTOSCALE_ID"
API_ENV = "SHIPVOICE_AUTOSCALE_API"
AGENT_NAME_ENV = "AUTOSCALE_AGENT_NAME"
TOKEN_ENV = "SHIPVOICE_AUTOSCALE_TOKEN"
PORT_ENV = "PORT"
# how often the container tells its Durable Object it is still busy
ALIVE_S = 60.0
START_TIMEOUT_S = 120.0
# Cloudflare's bot check refuses Python's default urllib user agent with a 403
USER_AGENT = "shipvoice-autoscale"


class CloudflareProvider:
    """Starts a worker by asking your Worker to start its container."""

    name = "cloudflare"

    def __init__(self, url: str, token: str) -> None:
        self.url = url.rstrip("/")
        self.token = token

    @classmethod
    def from_env(cls, environ: Any = None) -> CloudflareProvider:
        """``SHIPVOICE_AUTOSCALE_CLOUDFLARE_URL`` and ``SHIPVOICE_AUTOSCALE_TOKEN``."""
        env = os.environ if environ is None else environ
        return cls(env[URL_ENV], env.get(TOKEN_ENV, ""))

    async def spawn(self, worker_id: str) -> None:
        import aiohttp

        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        timeout = aiohttp.ClientTimeout(total=START_TIMEOUT_S)
        async with (
            aiohttp.ClientSession(headers=headers, timeout=timeout) as http,
            http.post(f"{self.url}/workers/{worker_id}/start") as r,
        ):
            r.raise_for_status()


def backend() -> FastAPI:
    """The backend's app, run in its own small container: the autoscale router, and the
    health check its Durable Object waits for."""
    from fastapi import FastAPI

    from ._server import Autoscale

    app = FastAPI()
    fleet = Autoscale(os.environ[AGENT_NAME_ENV])
    app.include_router(fleet.router(), prefix="/autoscale")

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    return app


def _post(url: str, token: str, body: dict[str, Any] | None = None) -> None:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"user-agent": USER_AGENT}
    if data:
        headers["content-type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url, data=data or b"", method="POST", headers=headers
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        response.read()


class _Health(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("content-length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_: Any) -> None:
        return None


def _keep_awake(url: str, worker_id: str, token: str, stop: threading.Event) -> None:
    while not stop.wait(ALIVE_S):
        try:
            _post(f"{url}/workers/{worker_id}/alive", token)
        except Exception as error:  # the Worker is away for a moment: calls go on
            print(f"autoscale: no keep-alive ({type(error).__name__})", flush=True)


def report_exit(api: str, worker_id: str, token: str, code: int, ran_s: float) -> bool:
    """Tell the backend this worker is gone, and how it ended; False if it is away."""
    try:
        _post(
            f"{api.rstrip('/')}/workers/{worker_id}/gone",
            token,
            {"code": code, "ran_s": ran_s},
        )
        return True
    except Exception as error:
        print(
            f"autoscale: could not report the exit ({type(error).__name__})", flush=True
        )
        return False


def main(argv: Sequence[str] | None = None, environ: Any = None) -> int:
    """The container's command: health check, keep-alive, the agent, the exit report."""
    parser = argparse.ArgumentParser(prog="python -m shipvoice.autoscale.cloudflare")
    parser.add_argument("agent", help="your agent's file, or its module")
    parser.add_argument(
        "args", nargs="*", default=["start"], help="the agent's command"
    )
    opts = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    worker_id = env.get(ID_ENV) or f"cf-{os.getpid()}"
    token = env.get(TOKEN_ENV, "")
    born = time.time()

    health = ThreadingHTTPServer(("0.0.0.0", int(env.get(PORT_ENV, "8080"))), _Health)
    threading.Thread(target=health.serve_forever, daemon=True).start()
    stop = threading.Event()
    if env.get(URL_ENV):
        threading.Thread(
            target=_keep_awake, args=(env[URL_ENV], worker_id, token, stop), daemon=True
        ).start()
    try:
        code = run_agent(opts.agent, worker_id, args=opts.args)
    finally:
        stop.set()
        health.shutdown()
    print(f"autoscale: worker {worker_id} exited with code {code}", flush=True)
    if env.get(API_ENV):
        report_exit(env[API_ENV], worker_id, token, code, round(time.time() - born, 1))
    return code


if __name__ == "__main__":
    sys.exit(main())
