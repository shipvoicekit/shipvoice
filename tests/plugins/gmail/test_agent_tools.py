"""Gmail's send_email tool in a plain LiveKit Agents agent, with no ShipVoice: the
mailbox's access token from the environment, Gmail stood in for at the
network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.gmail import plugin
from shipvoice.sdk.livekit import tools
from tests.plugins.gmail.test_gmail import ADDRESS, TOKEN, Box, Gmail


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def _tool(box: Box, monkeypatch: pytest.MonkeyPatch) -> RawFunctionTool:
    monkeypatch.setenv("SHIPVOICE_GMAIL_ACCESS_TOKEN", TOKEN)
    client = httpx.AsyncClient(transport=httpx.MockTransport(Gmail(box)))
    (tool,) = tools(plugin, client=client)
    return tool


def test_a_livekit_agent_emails_the_caller_from_the_mailbox(monkeypatch):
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
