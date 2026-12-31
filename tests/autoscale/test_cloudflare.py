"""The Cloudflare side: the launcher's request and the container's command."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from shipvoice.autoscale import _worker
from shipvoice.autoscale.cloudflare import CloudflareProvider, main

SRC = str(Path(__file__).resolve().parents[2] / "src")


class Recorder:
    """A small HTTP server that keeps every POST it gets: path, auth header and body."""

    def __init__(self) -> None:
        seen: list[tuple[str, str, Any]] = []
        agents: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                n = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(n) if n else b""
                body = json.loads(raw) if raw else None
                seen.append((self.path, self.headers.get("authorization", ""), body))
                agents.append(self.headers.get("user-agent", ""))
                self.send_response(200)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_: Any) -> None:
                return None

        self.seen = seen
        self.agents = agents
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()


@pytest.fixture
def recorder() -> Any:
    r = Recorder()
    yield r
    r.close()


async def test_the_launcher_asks_the_worker_to_start_a_container(
    recorder: Recorder,
) -> None:
    await CloudflareProvider(recorder.url + "/", "tok").spawn("w-1")
    assert recorder.seen == [("/workers/w-1/start", "Bearer tok", None)]


def test_the_provider_comes_from_the_environment() -> None:
    env = {
        "SHIPVOICE_AUTOSCALE_PROVIDER": "cloudflare",
        "SHIPVOICE_AUTOSCALE_CLOUDFLARE_URL": "https://fleet.example.workers.dev",
        "SHIPVOICE_AUTOSCALE_TOKEN": "tok",
    }
    provider = _worker.provider_from_env(env)
    assert isinstance(provider, CloudflareProvider)
    assert (provider.name, provider.url, provider.token) == (
        "cloudflare",
        "https://fleet.example.workers.dev",
        "tok",
    )


def test_the_command_reports_the_agents_exit_code(
    tmp_path: Path, recorder: Recorder
) -> None:
    agent = tmp_path / "agent.py"
    agent.write_text("import sys; sys.exit(3)\n")
    env = {
        "SHIPVOICE_AUTOSCALE_ID": "w-9",
        "SHIPVOICE_AUTOSCALE_API": recorder.url + "/autoscale",
        "SHIPVOICE_AUTOSCALE_TOKEN": "tok",
        "PORT": "0",
    }
    assert main([str(agent)], environ=env) == 3
    path, auth, body = recorder.seen[-1]
    assert (path, auth, body["code"]) == (
        "/autoscale/workers/w-9/gone",
        "Bearer tok",
        3,
    )


def test_sigterm_drains_the_agent_and_the_health_check_answers(tmp_path: Path) -> None:
    """The command is the container's PID 1, which gets no default signal handlers: it must
    pass SIGTERM on to the agent (LiveKit drains on it) and exit with the agent's code."""
    agent = tmp_path / "agent.py"
    agent.write_text(
        "import signal, sys, time\n"
        "signal.signal(signal.SIGTERM, lambda *_: (print('drained', flush=True), sys.exit(0)))\n"
        "print('ready', flush=True)\n"
        "time.sleep(30)\n"
        "sys.exit(9)\n"
    )
    port = 18000 + os.getpid() % 1000
    env = dict(os.environ, PORT=str(port), PYTHONPATH=SRC, SHIPVOICE_AUTOSCALE_ID="w-2")
    for key in ("SHIPVOICE_AUTOSCALE_API", "SHIPVOICE_AUTOSCALE_CLOUDFLARE_URL"):
        env.pop(key, None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "shipvoice.autoscale.cloudflare", str(agent)],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "ready"
        for _ in range(50):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/health", timeout=1
                ) as r:
                    assert r.status == 200
                    break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("the health check never answered")
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=10) == 0
        assert "drained" in proc.stdout.read()
    finally:
        proc.kill()
