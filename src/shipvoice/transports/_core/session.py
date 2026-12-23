"""Run an ``AgentSession`` over any SFU transport.

A transport is anything with a ``PcmAudioInput``, a ``PcmAudioOutput``, a ``CallStats``
and a ``closed`` event. ``run_agent`` wires it into the session the way RoomIO would, feeds
LiveKit's per-turn metrics into the stats, and tears down when either side ends.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any, Protocol

from livekit.agents import Agent, AgentSession

from .audio import PcmAudioInput, PcmAudioOutput
from .stats import CallStats

logger = logging.getLogger("shipvoice.transports.session")


class Transport(Protocol):
    audio_input: PcmAudioInput
    audio_output: PcmAudioOutput
    stats: CallStats
    closed: asyncio.Event

    async def aclose(self) -> None: ...


def attach(session: AgentSession, transport: Transport) -> None:
    """Point the session's audio at the transport and collect per-turn metrics."""
    session.input.audio = transport.audio_input
    session.output.audio = transport.audio_output

    @session.on("conversation_item_added")
    def _on_item(ev: Any) -> None:
        item = ev.item
        if getattr(item, "type", None) == "message":
            transport.stats.turns.on_message(
                item.role, dict(item.metrics or {}), item.text_content or ""
            )


async def start_session(
    session: AgentSession, agent: Agent, transport: Transport, **start_kwargs: Any
) -> None:
    """Attach the transport and start the session. Returns once the session is running."""
    attach(session, transport)
    transport.audio_input.start()
    transport.audio_output.start()
    start_kwargs.setdefault("record", False)
    await session.start(agent, **start_kwargs)


async def wait_for_end(session: AgentSession | None, transport: Transport) -> None:
    """Wait until the SFU side closes or the session closes itself, then close both."""
    try:
        waits = [asyncio.create_task(transport.closed.wait())]
        if session is not None:
            session_closed = asyncio.Event()
            session.on("close", lambda _ev: session_closed.set())
            waits.append(asyncio.create_task(session_closed.wait()))
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for w in waits:
                w.cancel()
    finally:
        if session is not None:
            with contextlib.suppress(Exception):
                await session.aclose()
        await transport.aclose()


async def run_agent(
    session: AgentSession,
    agent: Agent,
    transport: Transport,
    *,
    greeting: str | None = None,
    **start_kwargs: Any,
) -> None:
    """Start the session on the transport and return when the call ends."""
    try:
        await start_session(session, agent, transport, **start_kwargs)
        if greeting:
            session.generate_reply(instructions=greeting)
    except BaseException:
        with contextlib.suppress(Exception):
            await session.aclose()
        await transport.aclose()
        raise
    await wait_for_end(session, transport)
