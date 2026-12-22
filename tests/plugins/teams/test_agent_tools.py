"""Teams' take_message tool in a plain LiveKit Agents agent, with no ShipVoice: the
workflow from the environment, Teams stood in for at the network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.teams import plugin
from shipvoice.sdk.livekit import tools
from tests.plugins.teams.test_teams import HOOK, Workflow


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def _tool(workflow: Workflow) -> RawFunctionTool:
    client = httpx.AsyncClient(transport=httpx.MockTransport(workflow))
    (tool,) = tools(plugin, {"webhook": HOOK}, client=client)
    return tool


def test_a_livekit_agent_leaves_the_team_a_message_on_teams():
    workflow = Workflow()
    said = _say(
        _tool(workflow),
        caller_name="Ada",
        callback_number="+14165550142",
        reason="Wants a quote",
    )
    assert said.startswith("The message is with the team.")
    assert "Reason: Wants a quote" in json.dumps(workflow.posted[0])


def test_a_refused_post_is_said_and_no_callback_is_promised():
    said = _say(_tool(Workflow(status=500)), caller_name="Ada", callback_number="1")
    assert said == (
        "The message was not sent to the team. Tell the caller it is noted, and do"
        " not promise when someone will call back."
    )
