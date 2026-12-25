"""``cloudflare.run_app(server, mode="meeting")``: the agent in one RealtimeKit meeting.

It joins at once and waits. When someone else is there, the entrypoint runs, once for
everyone together: the job's remote participant is the first person who came. When everyone
has left, that job ends and the agent waits for the next people. It leaves for good when the
meeting ends, when a host removes it, or when the agent ends the call itself.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time

from aiohttp import web
from livekit.agents import AgentServer

from shipvoice.anysfu._core.capacity import Capacity, Full
from shipvoice.anysfu._core.runner import Caller, CallRunner
from shipvoice.anysfu._core.serve import on_stop_signals

from ..mode import MEETING_KEYS, check_meeting_keys
from .api import RealtimeKitAPI, RealtimeKitError
from .engine import ENGINES, engine_command, meeting_setup
from .meeting import Meeting

logger = logging.getLogger("shipvoice.anysfu.realtimekit")

FULL_RETRY_S = 5.0
CALL_END_S = 20.0


async def _first(*events: asyncio.Event, timeout: float | None = None) -> None:
    """Wait until one of these is set."""
    waits = [asyncio.create_task(e.wait()) for e in events]
    try:
        await asyncio.wait(waits, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for wait in waits:
            wait.cancel()


async def serve_meeting(
    server: AgentServer,
    meeting: Meeting,
    token: str,
    *,
    meeting_id: str,
    stop: asyncio.Event,
    capacity: Capacity | None = None,
) -> None:
    """Join with ``token`` and run ``server``'s entrypoint for the people in the meeting,
    until ``stop`` is set or the agent is out of it."""
    runner = CallRunner(server, capacity)
    await runner.start()
    calls = 0
    try:
        await meeting.join(token)
        while not (stop.is_set() or meeting.left.is_set()):
            await _first(meeting.occupied, meeting.left, stop)
            if not meeting.occupied.is_set() or stop.is_set():
                continue
            try:
                held = await runner.capacity.reserve()
            except Full as e:
                logger.warning("not starting the agent: %s", e.reason)
                await _first(stop, meeting.left, timeout=FULL_RETRY_S)
                continue
            calls += 1
            held.release()  # spawn_call counts the call from here
            if not await _one_call(runner, meeting, meeting_id, calls, stop):
                break
    finally:
        logger.info("leaving the meeting")
        await meeting.aclose()
        await runner.aclose()


async def _one_call(
    runner: CallRunner, meeting: Meeting, meeting_id: str, n: int, stop: asyncio.Event
) -> bool:
    """Run the entrypoint until everyone has left. False if the agent ended the call while
    people were still there: then it leaves the meeting too."""
    first = next(iter(meeting.people.values()), None)
    if first is None:  # gone again while we asked for room
        return True
    transport = meeting.start_call()
    started = time.monotonic()
    call = runner.spawn_call(
        f"meeting-{meeting_id[:8]}-{n}",
        transport,
        caller=Caller(
            identity=first.id,
            name=first.name,
            attributes={"rtk.meetingId": meeting_id},
        ),
    )
    await _first(transport.closed, stop)  # the job's end closes the transport too
    ended_by_agent = meeting.occupied.is_set() and not stop.is_set()
    transport.closed.set()
    await asyncio.wait({call}, timeout=CALL_END_S)
    if call.done() and not call.cancelled() and call.exception() is not None:
        logger.error("the agent's job failed", exc_info=call.exception())
    logger.info(
        "call over after %.0fs: %s",
        time.monotonic() - started,
        json.dumps(transport.stats.as_dict()),
    )
    return not ended_by_agent


def run_app(
    server: AgentServer,
    *,
    engine: str | None = None,
    rtk_app_id: str | None = None,
    meeting_id: str | None = None,
    agent_name: str | None = None,
) -> None:
    """Meeting mode's half of ``cloudflare.run_app`` (blocking)."""
    command = sys.argv[1] if len(sys.argv) > 1 else "start"
    if command in ("-h", "--help", "help"):
        print(_HELP.format(prog=os.path.basename(sys.argv[0])))
        return
    if command == "meeting-setup":
        meeting_setup()
        return
    engine = engine or os.environ.get("RTK_ENGINE") or "chrome"
    if engine not in ENGINES:
        raise SystemExit(f'engine must be "chrome" or "node", got "{engine}"')
    keys = {name: os.environ.get(name, "") for name in MEETING_KEYS}
    keys["RTK_APP_ID"] = rtk_app_id or keys["RTK_APP_ID"]
    meeting_id = keys["RTK_MEETING_ID"] = meeting_id or keys["RTK_MEETING_ID"]
    check_meeting_keys(keys, os.environ)
    start = engine_command(engine)
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
        )
    logger.warning('mode="meeting" is experimental and may change')
    if os.environ.get("CF_TRANSPORT"):
        logger.warning('CF_TRANSPORT is ignored: it only applies to mode="call"')

    async def main() -> Meeting:
        stop = asyncio.Event()
        capacity = Capacity.from_env(server)
        health = await _serve_health(capacity)
        try:
            async with RealtimeKitAPI(
                keys["CF_ACCOUNT_ID"], keys["CF_API_TOKEN"], keys["RTK_APP_ID"]
            ) as api:
                preset = os.environ.get("RTK_PRESET", "group_call_participant")
                participant, token = await api.add_participant(
                    meeting_id,
                    name=agent_name or os.environ.get("RTK_AGENT_NAME") or "George",
                    preset=preset,
                )
                meeting = Meeting(start)
                try:
                    # the first signal drains, a second stops at once
                    with on_stop_signals(capacity, stop.set):
                        await serve_meeting(
                            server,
                            meeting,
                            token,
                            meeting_id=meeting_id,
                            stop=stop,
                            capacity=capacity,
                        )
                finally:
                    try:
                        await api.remove_participant(meeting_id, participant)
                    except RealtimeKitError as e:
                        logger.warning("the agent's participant was not removed: %s", e)
                return meeting
        finally:
            if health is not None:
                await health.cleanup()

    try:
        meeting = asyncio.run(main())
    except RealtimeKitError as e:
        raise SystemExit(str(e)) from None
    if meeting.reason in ("failed", "rejected"):
        raise SystemExit(f"out of the meeting: {meeting.error or meeting.reason}")


async def _serve_health(capacity: Capacity) -> web.AppRunner | None:
    """/healthz, /readyz and /metrics on HEALTH_PORT, if it is set."""
    port = os.environ.get("HEALTH_PORT")
    if not port:
        return None
    app = web.Application()
    app.add_routes(capacity.routes())
    site = web.AppRunner(app, access_log=None)
    await site.setup()
    await web.TCPSite(site, "0.0.0.0", int(port)).start()
    return site


_HELP = """usage: python {prog} [start | dev | meeting-setup]

Joins a Cloudflare RealtimeKit meeting with your LiveKit Agents entrypoint (experimental).

  start, dev      join the meeting and talk with whoever is there
  meeting-setup   install Cloudflare's RealtimeKit SDK from npm; run it once

environment:
  CF_ACCOUNT_ID    your Cloudflare account id
  CF_API_TOKEN     an API token with Realtime Admin
  RTK_APP_ID       the RealtimeKit app (dashboard > Realtime > RealtimeKit)
  RTK_MEETING_ID   the meeting to join
  RTK_ENGINE       chrome (default) or node
  RTK_PRESET       the agent's preset (default group_call_participant)
  RTK_AGENT_NAME   the agent's name in the meeting (default George)
  RTK_PARTS_DIR    where meeting-setup installs (default: your cache folder)
  CHROME_PATH      Chrome's binary, if it is not found by itself
  LOAD_THRESHOLD, DRAIN_TIMEOUT, HEALTH_PORT
                   as in mode="call"; health checks are off unless HEALTH_PORT is set
"""
