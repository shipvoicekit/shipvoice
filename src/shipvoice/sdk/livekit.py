"""An integration's tools as LiveKit Agents function tools.

    from shipvoice.sdk.livekit import tools
    from shipvoice.plugins.calcom import plugin

    agent = Agent(instructions="You book appointments.", tools=tools(plugin))

Install with the 'livekit' extra. The keys come from SHIPVOICE_<ID>_<FIELD>
variables, or from 'values'. On a phone call the caller's number comes from the
room's SIP participant. Times are said in 'zone'; 'call' replaces both.
"""

# No 'from __future__ import annotations': LiveKit reads each tool's
# annotations at run time to hand it the RunContext.

from collections.abc import Callable, Mapping
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from livekit.agents import RunContext
from livekit.agents.llm import RawFunctionTool, function_tool

from shipvoice.sdk.feature import Feature
from shipvoice.sdk.plugins.contract import IntegrationPlugin
from shipvoice.sdk.tools import AgentTool, Call, agent_tools


def tools(
    plugin: IntegrationPlugin | Feature,
    values: Mapping[str, str] | None = None,
    *,
    zone: str = "UTC",
    call: Callable[[RunContext[Any]], Call] | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[RawFunctionTool[Any, Any]]:
    """This integration's tools, or a memory feature's, ready for
    Agent(tools=...)."""
    here = ZoneInfo(zone)

    def from_room(_context: RunContext[Any]) -> Call:
        return Call(caller=_sip_caller(), zone=here)

    return [
        _function_tool(t, call or from_room)
        for t in agent_tools(plugin, values, client=client)
    ]


def _sip_caller() -> str | None:
    """The phone number of the caller in this room, as LiveKit SIP names it,
    or None on a call that is not a phone call."""
    from livekit.agents import get_job_context

    job = get_job_context(required=False)
    if job is None:
        return None
    for person in job.room.remote_participants.values():
        number = person.attributes.get("sip.phoneNumber")
        if number:
            return number
    return None


def _function_tool(
    tool: AgentTool, call: Callable[[RunContext[Any]], Call]
) -> RawFunctionTool[Any, Any]:
    # LiveKit hands the RunContext by its annotation; the default lets a
    # tool run outside a session too, as in a test.
    async def run(
        raw_arguments: dict[str, object],
        context: RunContext[Any] = None,  # type: ignore[assignment]
    ) -> str:
        return await tool.run(raw_arguments, call(context))

    made: RawFunctionTool[Any, Any] = function_tool(
        run,
        raw_schema={
            "name": tool.name,
            "description": tool.description,
            "parameters": dict(tool.parameters),
        },
    )
    return made


__all__ = ["tools"]
