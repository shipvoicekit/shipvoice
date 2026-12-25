"""Discord's take_message tool in a plain LiveKit Agents agent, with no
ShipVoice: the webhook from the environment, Discord stood in for at the
network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.discord import plugin
from shipvoice.sdk.livekit import tools
from shipvoice.sdk.tools import Call
from tests.plugins.discord.test_discord import HOOK, Webhook


def _tools(
    hook: Webhook, values: dict[str, str] | None = None
) -> dict[str, RawFunctionTool]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(hook))
    found = tools(
        plugin,
        values,
        call=lambda _context: Call(caller="+14165550142"),
        client=client,
    )
    return {t.info.name: t for t in found}


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def test_a_livekit_agent_leaves_the_team_a_message_on_discord(monkeypatch):
    monkeypatch.setenv("SHIPVOICE_DISCORD_WEBHOOK", HOOK)
    hook = Webhook()
    found = _tools(hook)
    assert list(found) == ["take_message"]

    said = _say(found["take_message"], caller_name="Ada", reason="Leaking pipe")

    assert (
        said == "The message is with the team. Tell the caller someone will call back."
    )
    (posted,) = hook.posted
    assert "Name: Ada" in json.dumps(posted)
    assert "Callback: +14165550142" in json.dumps(posted)


def test_without_a_webhook_the_agent_is_told_so(monkeypatch):
    monkeypatch.delenv("SHIPVOICE_DISCORD_WEBHOOK", raising=False)
    found = _tools(Webhook())
    assert _say(found["take_message"], caller_name="Ada").startswith(
        "No team channel is connected."
    )


@pytest.mark.parametrize("name", ["webhook", "webhook_url"])
def test_the_tool_takes_the_webhook_under_either_name(monkeypatch, name):
    monkeypatch.delenv("SHIPVOICE_DISCORD_WEBHOOK", raising=False)
    hook = Webhook()
    _say(_tools(hook, {name: HOOK})["take_message"], caller_name="Kai")
    assert len(hook.posted) == 1
