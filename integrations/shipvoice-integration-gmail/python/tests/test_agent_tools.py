"""Gmail's send_email tool in a plain Pipecat bot, with no ShipVoice: the
mailbox's access token from the environment, Gmail stood in for at the
network."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.llm_service import FunctionCallParams
from shipvoice.integrations.gmail import plugin
from shipvoice.sdk.pipecat import tools
from tests.test_gmail import ADDRESS, TOKEN, Box, Gmail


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


def _tool(box: Box, monkeypatch: pytest.MonkeyPatch) -> FunctionSchema:
    monkeypatch.setenv("SHIPVOICE_GMAIL_ACCESS_TOKEN", TOKEN)
    client = httpx.AsyncClient(transport=httpx.MockTransport(Gmail(box)))
    (tool,) = tools(plugin, client=client)
    return tool


def test_a_pipecat_bot_emails_the_caller_from_the_mailbox(monkeypatch):
    box = Box(ADDRESS)
    said = _say(
        _tool(box, monkeypatch),
        to="Ada@Example.com",
        subject="Your quote",
        text="It is 120 dollars.",
    )
    assert said == "Sent. Tell the caller to check their inbox."
    (sent,) = box.sent
    assert sent["message"]["To"] == "ada@example.com"
    assert sent["message"].get_content().strip() == "It is 120 dollars."


def test_an_address_that_is_not_one_is_asked_again(monkeypatch):
    tool = _tool(Box(ADDRESS), monkeypatch)
    assert _say(tool, to="ada at example", subject="x", text="y") == (
        "That is not an email address. Ask the caller to spell it again."
    )
