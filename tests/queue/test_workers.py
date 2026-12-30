"""``shipvoice-sdk queue serve`` with two workers on one Postgres: one line, never oversold.

Runs when SHIPVOICE_TEST_POSTGRES is set, as in CI.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import socket
import subprocess
import sys
import time

import httpx
import pytest

POSTGRES = os.environ.get("SHIPVOICE_TEST_POSTGRES", "")
pytestmark = pytest.mark.skipif(not POSTGRES, reason="set SHIPVOICE_TEST_POSTGRES")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def served():
    port, name = free_port(), f"q-{secrets.token_hex(4)}"
    env = {
        **os.environ,
        "SHIPVOICE_QUEUE_TOKEN": "tok",
        "SHIPVOICE_QUEUE_SIP_TRUNK": "",
    }
    command = [sys.executable, "-m", "shipvoice.sdk.cli", "queue", "serve", name]
    command += ["--seats", "5", "--port", str(port), "--db", POSTGRES, "--workers", "2"]
    process = subprocess.Popen(
        command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
    )
    url = f"http://127.0.0.1:{port}"
    ends = time.monotonic() + 30
    while True:
        assert process.poll() is None, (
            process.stderr.read().decode() if process.stderr else ""
        )
        try:
            if httpx.get(f"{url}/health").status_code == 200:
                break
        except httpx.TransportError:
            pass
        assert time.monotonic() < ends, "the server never came up"
        time.sleep(0.2)
    yield url, name
    process.terminate()
    process.wait(20)


async def test_forty_callers_at_once_over_two_workers(served):
    url, name = served
    auth = {"Authorization": "Bearer tok"}
    async with httpx.AsyncClient(base_url=url, headers=auth, timeout=10) as client:

        async def join(n: int) -> dict:
            body = {"queue": name, "call_id": f"c{n}", "token": f"token-{n:04}"}
            answer = await client.post("/calls", json=body)
            assert answer.status_code == 200, answer.text
            return answer.json()

        answers = await asyncio.gather(*(join(n) for n in range(40)))
        assert sum(a["action"] == "seat" for a in answers) == 5
        assert sorted(a["position"] for a in answers if a["action"] != "seat") == list(
            range(1, 36)
        )
        shown = (await client.get("/queue")).json()
        assert shown["seats"] == {"inUse": 5, "max": 5}
        assert len(shown["callers"]) == 35
