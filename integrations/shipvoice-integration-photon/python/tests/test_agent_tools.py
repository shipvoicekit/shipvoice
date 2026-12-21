"""Photon's message tools in a plain Pipecat bot, with no ShipVoice: the keys
from the environment, Photon stood in for at the network."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.llm_service import FunctionCallParams
from shipvoice.integrations.photon import plugin
from shipvoice.sdk.pipecat import tools
from shipvoice.sdk.tools import Call
from tests.test_photon import CALLER, KEY, PROJECT, Photon, _message


def _tools(
    photon: Photon, monkeypatch: pytest.MonkeyPatch
) -> dict[str, FunctionSchema]:
    monkeypatch.setenv("SHIPVOICE_PHOTON_PROJECT_ID", PROJECT)
    monkeypatch.setenv("SHIPVOICE_PHOTON_API_KEY", KEY)
    client = httpx.AsyncClient(transport=httpx.MockTransport(photon))
    found = tools(plugin, call=lambda _params: Call(caller=CALLER), client=client)
    return {t.name: t for t in found}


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
    return str(said[0])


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
