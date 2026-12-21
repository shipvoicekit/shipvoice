"""Teams' take_message tool in a plain Pipecat bot, with no ShipVoice: the
workflow from the environment, Teams stood in for at the network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.llm_service import FunctionCallParams
from shipvoice.integrations.teams import plugin
from shipvoice.sdk.pipecat import tools
from tests.test_teams import HOOK, Workflow


def _say(tool: FunctionSchema, **arguments: Any) -> str:
    said: list[Any] = []

    async def answered(result: Any, *, properties: Any = None) -> None:
        said.append(result)

    async def go() -> None:
        assert tool.handler is not None
        await tool.handler(
            FunctionCallParams(
                function_name=tool.name,
                tool_call_id="call-1",
                arguments=arguments,
                llm=None,  # type: ignore[arg-type]
                pipeline_worker=None,  # type: ignore[arg-type]
                context=LLMContext(),
                result_callback=answered,
            )
        )

    asyncio.run(go())
    (answer,) = said
    return str(answer)


def _tool(workflow: Workflow) -> FunctionSchema:
    client = httpx.AsyncClient(transport=httpx.MockTransport(workflow))
    (tool,) = tools(plugin, {"webhook": HOOK}, client=client)
    return tool


def test_a_pipecat_bot_leaves_the_team_a_message_on_teams():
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
