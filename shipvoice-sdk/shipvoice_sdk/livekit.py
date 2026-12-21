"""An integration's tools as LiveKit Agents function tools.

    from shipvoice_sdk.livekit import tools
    from shipvoice_integrations.calcom import plugin

    agent = Agent(instructions="You book appointments.", tools=tools(plugin))

Install with the 'livekit' extra. The keys come from SHIPVOICE_<ID>_<FIELD>
variables, or from 'values'. Times are said in 'zone', or in the zone 'call'
reads from each call (for example from the caller's number).
"""

# No 'from __future__ import annotations': LiveKit reads each tool's
# annotations at run time to hand it the RunContext.

from collections.abc import Callable, Mapping
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from livekit.agents import RunContext
from livekit.agents.llm import RawFunctionTool, function_tool

from shipvoice_sdk.integrations.contract import IntegrationPlugin
from shipvoice_sdk.tools import AgentTool, Call, agent_tools


def tools(
    plugin: IntegrationPlugin,
    values: Mapping[str, str] | None = None,
    *,
    zone: str = "UTC",
    call: Callable[[RunContext[Any]], Call] | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[RawFunctionTool[Any, Any]]:
    """This integration's tools, ready for Agent(tools=...)."""
    fixed = Call(zone=ZoneInfo(zone))
    return [
        _function_tool(t, call or (lambda _context: fixed))
        for t in agent_tools(plugin, values, client=client)
    ]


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
