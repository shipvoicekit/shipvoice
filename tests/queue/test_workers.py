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


@pytest.mark.skipif(
    not os.environ.get("SHIPVOICE_LOAD_TEST"),
    reason="a timing benchmark: set SHIPVOICE_LOAD_TEST=1 on a machine with cores to spare",
)
async def test_two_hundred_callers_at_once_and_everyone_beating(served):
    """The load test: 200 joins at once, then every call beats at once, twice.

    Prints the p95 of a beat's round trip. A beat is two small transactions behind one
    lock per queue, so it grows with the callers beating in the same instant.
    """
    url, name = served
    auth = {"Authorization": "Bearer tok"}
    limits = httpx.Limits(max_connections=200)
    async with httpx.AsyncClient(
        base_url=url, headers=auth, timeout=30, limits=limits
    ) as client:

        async def join(n: int) -> dict:
            body = {"queue": name, "call_id": f"c{n}", "token": f"token-{n:04}"}
            answer = await client.post("/calls", json=body)
            assert answer.status_code == 200, answer.text
            return answer.json()

        answers = await asyncio.gather(*(join(n) for n in range(200)))
        assert sum(a["action"] == "seat" for a in answers) == 5
        assert sorted(a["position"] for a in answers if a["action"] != "seat") == list(
            range(1, 196)
        )

        took: list[float] = []

        async def beat(n: int) -> dict:
            body = {"queue": name, "token": f"token-{n:04}"}
            start = time.perf_counter()
            answer = await client.post(f"/calls/c{n}/beat", json=body)
            took.append(time.perf_counter() - start)
            assert answer.status_code == 200, answer.text
            return answer.json()

        for _ in range(2):
            beats = await asyncio.gather(*(beat(n) for n in range(200)))
            assert sum(b["action"] == "seat" for b in beats) == 5
            places = sorted(b["position"] for b in beats if b["action"] != "seat")
            assert places == list(range(1, 196))
        shown = (await client.get("/queue")).json()
        assert shown["seats"] == {"inUse": 5, "max": 5}
        burst = sorted(took)
        took.clear()

        # As it runs for real: each call beats every two seconds, at its own moment.
        async def beating(n: int) -> None:
            await asyncio.sleep(n / 100)  # spread over the two seconds
            for _ in range(3):
                start = time.perf_counter()
                await beat(n)
                await asyncio.sleep(max(0.0, 2.0 - (time.perf_counter() - start)))

        await asyncio.gather(*(beating(n) for n in range(200)))
        steady = sorted(took)
        for name_, found in (("all at once", burst), ("every 2 s", steady)):
            p50, p95 = found[len(found) // 2], found[int(len(found) * 0.95)]
            print(
                f"\nbeats {name_}: {len(found)}, p50 {p50 * 1000:.0f} ms, p95 {p95 * 1000:.0f} ms"
            )
        assert steady[int(len(steady) * 0.95)] < 1.0
