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
from shipvoice.sdk.tools.crm import ENOUGH, WRITES_PER_CALL
from tests.plugins.attio.test_attio import LIST, FakeAttio, client

CALLER = "+15555550123"


@pytest.fixture(autouse=True)
def _fresh_caches() -> None:
    crm._tags.clear()
    crm._statuses.clear()


def _tools(
    attio: FakeAttio, monkeypatch: pytest.MonkeyPatch, caller: str | None = CALLER
) -> dict[str, RawFunctionTool]:
    monkeypatch.setenv("SHIPVOICE_ATTIO_TOKEN", "good")
    monkeypatch.setenv("SHIPVOICE_ATTIO_PIPELINE", LIST)
    found = tools(
        plugin, call=lambda _context: Call(caller=caller), client=client(attio)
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


@pytest.mark.parametrize("hidden", ["anonymous", "Restricted", None])
def test_a_withheld_number_reads_and_changes_no_ones_record(monkeypatch, hidden):
    attio = FakeAttio()
    attio.person("per_a", name="Ada Lovelace", email="ada@acme.io", phone=CALLER)
    found = _tools(attio, monkeypatch, caller=hidden)
    assert "cannot be read on this call" in _say(found["find_deal"])
    assert "cannot be opened on this call" in _say(found["create_deal"], name="X")
    assert "cannot be" in _say(found["update_contact"], first_name="Someone")
    assert not attio.entries


def test_one_call_makes_only_so_many_changes(monkeypatch):
    attio = FakeAttio()
    attio.person("per_a", name="Ada Lovelace", email="ada@acme.io", phone=CALLER)
    found = _tools(attio, monkeypatch)
    said = [
        _say(found["update_contact"], first_name=f"Ada{n}")
        for n in range(WRITES_PER_CALL)
    ]
    assert all(s == "Saved on their record." for s in said)
    assert _say(found["update_contact"], first_name="Ada") == ENOUGH
