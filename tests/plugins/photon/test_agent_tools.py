"""Photon's message tools in a plain LiveKit Agents agent, with no ShipVoice: the keys
from the environment, Photon stood in for at the network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.photon import plugin
from shipvoice.sdk.livekit import tools
from shipvoice.sdk.tools import Call
from tests.plugins.photon.test_photon import CALLER, KEY, PROJECT, Photon, _message


def _tools(
    photon: Photon, monkeypatch: pytest.MonkeyPatch
) -> dict[str, RawFunctionTool]:
    monkeypatch.setenv("SHIPVOICE_PHOTON_PROJECT_ID", PROJECT)
    monkeypatch.setenv("SHIPVOICE_PHOTON_API_KEY", KEY)
    client = httpx.AsyncClient(transport=httpx.MockTransport(photon))
    found = tools(plugin, call=lambda _context: Call(caller=CALLER), client=client)
    return {t.info.name: t for t in found}


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def test_the_agent_texts_the_caller_from_the_line_they_wrote_to(monkeypatch):
    photon = Photon()
    photon.received.append(_message("Hi, what time do you open?"))
    found = _tools(photon, monkeypatch)
    said = _say(found["send_message"], body="We open at 9.")
    assert said.startswith(f"Sent {CALLER} iMessage. Tell the caller it is on its way.")
    (sent,) = photon.sent
    assert sent["content"]["text"] == "We open at 9."
    ref = said.rsplit("Its ID is ", 1)[1].split(",")[0]
    assert _say(found["check_message"], message_id=ref) == (
        "The message was delivered. Ask the caller whether they have it."
    )
    assert _say(found["check_message"], message_id="pho_msg_other") == (
        "That is not an ID send_message gave."
    )


def test_the_agent_reads_what_the_caller_wrote_before(monkeypatch):
    photon = Photon()
    photon.received.append(_message("Hi, what time do you open?"))
    said = _say(_tools(photon, monkeypatch)["get_recent_messages"])
    assert said == (
        "Recent messages, oldest first: 2026-12-05T10:00:00.000Z caller on"
        " iMessage: Hi, what time do you open?"
    )


def test_a_call_from_the_business_s_own_number_reads_no_one_s_messages(monkeypatch):
    photon = Photon()
    photon.received.append(_message("Hi, what time do you open?"))
    business = "+15555550100"  # the line every customer's message came to
    monkeypatch.setattr(
        "tests.plugins.photon.test_agent_tools.CALLER", business, raising=True
    )
    said = _say(_tools(photon, monkeypatch)["get_recent_messages"])
    assert said == "Messages cannot be read on this call."
    assert "what time" not in said


def test_one_call_writes_to_two_people_at_most(monkeypatch):
    photon = Photon()
    photon.received.append(_message("Hi"))
    found = _tools(photon, monkeypatch)
    _say(found["send_message"], body="One")
    _say(found["send_message"], body="Two", to="+15555550199")
    assert _say(found["send_message"], body="Three", to="+15555550111") == (
        "This call has written to all the people it may."
    )


def test_with_no_line_yet_the_agent_offers_another_way(monkeypatch):
    said = _say(_tools(Photon(), monkeypatch)["send_message"], body="We open at 9.")
    assert said == (
        "There is no line that can write to them yet. Offer to text or email it"
        " another way."
    )
