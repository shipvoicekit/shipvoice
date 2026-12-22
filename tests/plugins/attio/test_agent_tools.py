"""Attio's deal tools in a plain LiveKit Agents agent, with no ShipVoice: the
token and list from the environment, Attio stood in for at the network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.attio import crm, plugin
from shipvoice.sdk.livekit import tools
from shipvoice.sdk.tools import Call
from tests.plugins.attio.test_attio import LIST, FakeAttio, client

CALLER = "+15555550123"


@pytest.fixture(autouse=True)
def _fresh_caches() -> None:
    crm._tags.clear()
    crm._statuses.clear()


def _tools(
    attio: FakeAttio, monkeypatch: pytest.MonkeyPatch
) -> dict[str, RawFunctionTool]:
    monkeypatch.setenv("SHIPVOICE_ATTIO_TOKEN", "good")
    monkeypatch.setenv("SHIPVOICE_ATTIO_PIPELINE", LIST)
    found = tools(
        plugin, call=lambda _context: Call(caller=CALLER), client=client(attio)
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


def test_a_livekit_agent_opens_and_moves_the_callers_deal_on_attio(monkeypatch):
    attio = FakeAttio()
    attio.person("per_a", name="Ada Lovelace", email="ada@acme.io", phone=CALLER)
    found = _tools(attio, monkeypatch)
    assert {"find_deal", "create_deal", "move_deal", "update_contact"} <= set(found)

    opened = _say(found["create_deal"], name="Ada Lovelace, new matter")
    assert "Lead" in opened
    (entry,) = attio.entries.values()
    assert "per_a" in json.dumps(entry)

    listed = _say(found["find_deal"])
    deal_id = listed.split("deal_id ")[1].split(")")[0]
    moved = _say(found["move_deal"], deal_id=deal_id, stage="Won")
    assert "Won" in moved
