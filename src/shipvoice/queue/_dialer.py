"""Callbacks: the backend rings the caller back through a LiveKit outbound trunk.

A ``Dialer`` gets a callback whose turn has come (it holds a seat already) and starts
the call, or raises. The queue offers callbacks only when it has one: without an
outbound trunk, nobody is promised a call that can't be made.

Voicemail is not detected: a callback a machine answers counts as answered, and the
agent talks to the machine. LiveKit Agents 1.9 has answering machine detection
(``livekit.agents.AMD``), but it has to start in the agent's session before the agent
places the call, and here the backend places it. Using it means letting the agent dial.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from collections.abc import Awaitable, Callable

from ._store import Booked

TRUNK_ENV = "SHIPVOICE_QUEUE_SIP_TRUNK"
AGENT_ENV = "SHIPVOICE_QUEUE_AGENT"
METADATA_KEY = "shipvoice_queue_callback"

# Gets the callback, gives the room it rings in.
Dialer = Callable[[Booked], Awaitable[str]]


def livekit_dialer(
    trunk_id: str,
    agent_name: str,
    *,
    url: str | None = None,
    api_key: str | None = None,
    api_secret: str | None = None,
) -> Dialer:
    """Rings ``number`` through ``trunk_id``; once they answer, sends ``agent_name`` in.

    The agent's ``QueueTask`` finds the callback in its job's metadata and takes the
    seat the callback held, so the caller never waits again.
    """
    from livekit import api

    async def dial(booked: Booked) -> str:
        room = f"queue-callback-{booked.id}"
        async with api.LiveKitAPI(url, api_key, api_secret) as lk:
            try:
                await lk.sip.create_sip_participant(
                    api.CreateSIPParticipantRequest(
                        sip_trunk_id=trunk_id,
                        sip_call_to=booked.call.number,
                        room_name=room,
                        participant_identity=f"callback-{booked.id}",
                        participant_name=booked.call.name or booked.call.number,
                        wait_until_answered=True,
                    )
                )
                await lk.agent_dispatch.create_dispatch(
                    api.CreateAgentDispatchRequest(
                        agent_name=agent_name,
                        room=room,
                        metadata=json.dumps({METADATA_KEY: booked.id}),
                    )
                )
            except BaseException:
                # Answered with no agent sent in, or stopped mid-dial: hang up, so the
                # caller never sits in silence, and let the next try ring them again.
                with contextlib.suppress(Exception):
                    await asyncio.shield(
                        lk.room.delete_room(api.DeleteRoomRequest(room=room))
                    )
                raise
        return room

    return dial


def dialer_from_env() -> Dialer | None:
    """A LiveKit dialer when SHIPVOICE_QUEUE_SIP_TRUNK, SHIPVOICE_QUEUE_AGENT and LiveKit's
    keys are set; None, and no callback offers, when any is missing."""
    trunk, agent = os.environ.get(TRUNK_ENV, ""), os.environ.get(AGENT_ENV, "")
    keys = all(
        os.environ.get(k)
        for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
    )
    if trunk and agent and keys:
        return livekit_dialer(trunk, agent)
    return None
