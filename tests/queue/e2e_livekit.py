"""End to end on a local LiveKit dev server, the way a LiveKit-only team would run it.

    livekit-server --dev                       # ws://127.0.0.1:7880, devkey / secret
    SHIPVOICE_TEST_POSTGRES=postgresql://... uv run python tests/queue/e2e_livekit.py

Three processes, as in production: a FastAPI app with the queue's router on two uvicorn
workers, an agent worker whose agent uses QueueTask, and a webhook receiver. Callers are
plain LiveKit participants, so no phone call is made: "press 1" goes out with
publish_dtmf, and the callback "dialer" opens a room, sends the agent in with the
callback, and has the caller answer there, as a SIP participant would.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
from aiohttp import web
from livekit import api, rtc

LK = os.environ.get("LIVEKIT_URL", "ws://127.0.0.1:7880")
KEY = os.environ.get("LIVEKIT_API_KEY", "devkey")
SECRET = os.environ.get("LIVEKIT_API_SECRET", "secret")
DB = os.environ["SHIPVOICE_TEST_POSTGRES"]
PORT, HOOKS = 8311, 8312
QUEUE = f"e2e-{secrets.token_hex(3)}"
AGENT = "shipvoice-queue-e2e"
BASE = f"http://127.0.0.1:{PORT}/queue-api"
AUTH = {"Authorization": "Bearer e2e-token"}
HERE = Path(tempfile.mkdtemp(prefix="queue-e2e-"))

BACKEND = f'''
import json
from fastapi import FastAPI
from livekit import api
from shipvoice.queue import Booked, Queue
from shipvoice.queue._dialer import METADATA_KEY

async def dial(booked: Booked) -> str:
    """The phone line, played by LiveKit: the room the call rings in, and the agent sent in."""
    room = f"queue-callback-{{booked.id}}"
    async with api.LiveKitAPI("{LK.replace("ws", "http")}", "{KEY}", "{SECRET}") as lk:
        await lk.room.create_room(api.CreateRoomRequest(name=room))
        await lk.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(
            agent_name="{AGENT}", room=room, metadata=json.dumps({{METADATA_KEY: booked.id}})))
    return room

queue = Queue("{QUEUE}", seats=0, offer_callback_after=4, announce_every=4, dialer=dial)
app = FastAPI()
app.include_router(queue.router(), prefix="/queue-api")
'''

WORKER = f'''
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli
from shipvoice.queue import QueueTask

# A busy laptop must not turn the callback's job away: no load limit here.
server = AgentServer(load_threshold=float("inf"))

class FrontDesk(Agent):
    def __init__(self):
        super().__init__(instructions="You are the front desk.")

    async def on_enter(self):
        turn = QueueTask("{QUEUE}")
        got = await turn
        print("QUEUE RESULT", got, turn.outcome, flush=True)

@server.rtc_session(agent_name="{AGENT}")
async def entrypoint(ctx: JobContext):
    session = AgentSession()
    await session.start(agent=FrontDesk(), room=ctx.room)

if __name__ == "__main__":
    cli.run_app(server)
'''


def log(*said: Any) -> None:
    print(f"[{time.strftime('%H:%M:%S')}]", *said, flush=True)


async def caller(name: str, number: str, room: str | None = None) -> rtc.Room:
    """A caller: a room of their own and the agent sent in, or a room already made."""
    if room is None:
        room = f"e2e-{name.lower().replace(' ', '-')}-{secrets.token_hex(2)}"
        async with api.LiveKitAPI(LK.replace("ws", "http"), KEY, SECRET) as lk:
            await lk.room.create_room(api.CreateRoomRequest(name=room))
            await lk.agent_dispatch.create_dispatch(
                api.CreateAgentDispatchRequest(agent_name=AGENT, room=room)
            )
    token = (
        api.AccessToken(KEY, SECRET)
        .with_identity(f"sip_{number[-3:]}")
        .with_name(name)
        .with_attributes({"sip.phoneNumber": number})
        .with_grants(api.VideoGrants(room_join=True, room=room))
        .to_jwt()
    )
    joined = rtc.Room()
    await joined.connect(LK, token)
    return joined


async def until(
    http: httpx.AsyncClient, check: Any, within: float, what: str
) -> tuple[dict, float]:
    started = time.monotonic()
    while time.monotonic() - started < within:
        shown = (await http.get(f"{BASE}/queue", headers=AUTH)).json()
        if check(shown):
            return shown, time.monotonic() - started
        await asyncio.sleep(0.2)
    raise AssertionError(f"never: {what}\n{json.dumps(shown, indent=1)}")


def names(rows: list[dict]) -> list[str]:
    return [row.get("name", "") for row in rows]


async def main() -> int:
    (HERE / "backend.py").write_text(BACKEND)
    (HERE / "worker.py").write_text(WORKER)
    got: list[dict] = []

    async def hook(request: web.Request) -> web.Response:
        got.append(json.loads(await request.read()))
        return web.Response(status=204)

    hooks = web.Application()
    hooks.router.add_post("/", hook)
    runner = web.AppRunner(hooks)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", HOOKS).start()

    env = {
        **os.environ,
        "SHIPVOICE_QUEUE_DB": DB,
        "SHIPVOICE_QUEUE_TOKEN": "e2e-token",
        "SHIPVOICE_QUEUE_API": BASE,
        "SHIPVOICE_QUEUE_WEBHOOK_URL": f"http://127.0.0.1:{HOOKS}/",
        "SHIPVOICE_QUEUE_WEBHOOK_SECRET": "e2e-secret",
        "LIVEKIT_URL": LK,
        "LIVEKIT_API_KEY": KEY,
        "LIVEKIT_API_SECRET": SECRET,
        "PYTHONPATH": str(HERE),
    }
    backend = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend:app", "--port", str(PORT), "--workers", "2",
         "--log-level", "warning"],
        env=env, cwd=HERE,
    )  # fmt: skip
    worker_log = HERE / "worker.log"
    worker = subprocess.Popen(
        [sys.executable, "worker.py", "start"], env=env, cwd=HERE,
        stdout=worker_log.open("w"), stderr=subprocess.STDOUT,
    )  # fmt: skip
    ok = False
    try:
        async with httpx.AsyncClient(timeout=5) as http:
            for _ in range(150):
                try:
                    if (
                        await http.get(f"{BASE}/queue", headers=AUTH)
                    ).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.2)
            for _ in range(150):
                if "registered worker" in worker_log.read_text():
                    break
                await asyncio.sleep(0.2)

            log(
                "1. No seats free. John Doe calls: he waits, and is offered a callback after 4 s"
            )
            john = await caller("John Doe", "+15550000101")
            shown, took = await until(
                http, lambda s: "John Doe" in names(s["callers"]), 20, "John waits"
            )
            log(
                f"   John Doe waits as number {shown['callers'][0]['position']}, {took:.1f} s in"
            )
            await asyncio.sleep(6)
            log("   John Doe presses 1, then 1 again: ring my own number")
            await john.local_participant.publish_dtmf(code=1, digit="1")
            await asyncio.sleep(0.5)
            await john.local_participant.publish_dtmf(code=1, digit="1")
            shown, took = await until(
                http, lambda s: s["callbacks"], 15, "callback booked"
            )
            log(
                f"   callback booked {took:.1f} s later; John's place is kept: {shown['callbacks'][0]['state']}"
            )
            await asyncio.sleep(3)
            ended = (
                john.connection_state != rtc.ConnectionState.CONN_CONNECTED
                or not any(
                    p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
                    for p in john.remote_participants.values()
                )
            )
            log(f"   the agent ended John's call after goodbye: {ended}")
            await john.disconnect()

            log("2. Kai calls and waits behind John's callback")
            kai = await caller("Kai", "+15550000202")
            shown, _ = await until(
                http, lambda s: "Kai" in names(s["callers"]), 20, "Kai waits"
            )
            log(
                f"   Kai is number {shown['callers'][0]['position']} among live callers"
            )

            log(
                "3. A seat opens (0 -> 1, live). John's callback is older, so it rings first"
            )
            await http.patch(f"{BASE}/queue/rules", headers=AUTH, json={"seats": 1})
            shown, took = await until(
                http,
                lambda s: any(c["state"] == "dialing" for c in s["callbacks"]),
                10,
                "dialing",
            )
            log(
                f"   callback dialing {took:.1f} s after the seat change; seats in use {shown['seats']}"
            )
            room = f"queue-callback-{shown['callbacks'][0]['id']}"
            john_again = await caller("John Doe", "+15550000101", room=room)
            shown, took = await until(
                http, lambda s: "John Doe" in names(s["active"]), 20, "John seated"
            )
            log(f"   John answered the callback and has the seat {took:.1f} s later")
            kai_waits = "Kai" in names(shown["callers"])
            log(f"   Kai still waits: {kai_waits}")
            await asyncio.sleep(5)
            shown = (await http.get(f"{BASE}/queue", headers=AUTH)).json()
            kept = "John Doe" in names(shown["active"])
            log(
                f"   5 s later John keeps the seat (the agent beats while it talks): {kept}"
            )

            log("4. John hangs up: Kai gets the seat. Then Kai hangs up")
            await john_again.disconnect()
            shown, took = await until(
                http, lambda s: "Kai" in names(s["active"]), 20, "Kai seated"
            )
            log(f"   Kai seated {took:.1f} s after John hung up")
            await kai.disconnect()
            shown, took = await until(
                http,
                lambda s: s["seats"]["inUse"] == 0 and not s["active"],
                20,
                "empty",
            )
            log(f"   Kai's seat free {took:.1f} s after he hung up")

            log("5. After hours: the queue opens at the next minute but one (UTC)")
            opening = (int(time.time()) + 120) // 60 * 60
            opens = time.gmtime(opening)
            day = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[opens.tm_wday]
            at = f"{opens.tm_hour:02}:{opens.tm_min:02}"
            hours = {"timezone": "UTC", "weekly": {day: [[at, "24:00"]]}}
            await http.patch(f"{BASE}/queue/rules", headers=AUTH, json={"hours": hours})
            shown = (await http.get(f"{BASE}/queue", headers=AUTH)).json()
            log(
                f"   closed: {not shown['hours']['open']}, opens {shown['hours']['nextChange']}"
            )
            ana = await caller("Ana", "+15550000303")
            await asyncio.sleep(3)  # the closed line and its offer
            log("   Ana presses 1, then 2, and keys in 555 000 0404 #")
            for digit in "12" + "5550000404#":
                code = {"#": 11}.get(digit, int(digit) if digit.isdigit() else 0)
                await ana.local_participant.publish_dtmf(code=code, digit=digit)
                await asyncio.sleep(0.3)
            shown, took = await until(
                http, lambda s: s["callbacks"], 20, "Ana's callback booked"
            )
            booked = shown["callbacks"][0]
            changed = booked["number"] == "+15550000404"
            log(f"   booked {took:.1f} s later, rings the keyed number: {changed}")
            await ana.disconnect()
            await asyncio.sleep(5)
            shown = (await http.get(f"{BASE}/queue", headers=AUTH)).json()
            waited = shown["callbacks"][0]["state"] == "pending"
            log(f"   a seat is free, but closed: it waits for opening: {waited}")
            shown, took = await until(
                http,
                lambda s: any(c["state"] == "dialing" for c in s["callbacks"]),
                150,
                "dialed at opening",
            )
            opened_at = time.time()
            late = opened_at - opening  # seconds past the opening time
            log(
                f"   dialed {late:.1f} s after opening time; open now: {shown['hours']['open']}"
            )
            room = f"queue-callback-{shown['callbacks'][0]['id']}"
            ana_again = await caller("Ana", "+15550000404", room=room)
            shown, took = await until(
                http, lambda s: "Ana" in names(s["active"]), 20, "Ana seated"
            )
            log(
                f"   Ana answered on the keyed number and has the seat {took:.1f} s later"
            )
            await ana_again.disconnect()
            after_hours = changed and waited and 0 <= late < 5

            await asyncio.sleep(2)  # the last webhooks
            events = [e["event"] for e in got]
            ids = [e["id"] for e in got]
            log(f"   webhooks: {len(got)}, duplicates: {len(ids) - len(set(ids))}")
            log(f"   {events}")
            wanted = [
                "call.closed",
                "call.callback_booked",
                "call.callback_dialed",
                "call.seated",
                "call.left",
            ]
            ok = (
                ended and kai_waits and kept and after_hours
                and len(ids) == len(set(ids))
                and all(w in events for w in wanted)
            )  # fmt: skip
    finally:
        for process in (worker, backend):
            process.terminate()
        for process in (worker, backend):
            try:
                process.wait(30)
            except subprocess.TimeoutExpired:
                process.kill()
        await runner.cleanup()
    print(
        (HERE / "worker.log").read_text().count("QUEUE RESULT"),
        "agent results in",
        worker_log,
    )
    log("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
