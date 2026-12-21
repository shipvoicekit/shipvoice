"""Cal.com's agent tools in a plain Pipecat bot, with no ShipVoice: the keys
from the environment, Cal.com stood in for at the network."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.llm_service import FunctionCallParams
from shipvoice_integrations.calcom import plugin
from shipvoice_sdk.pipecat import tools
from tests.test_calcom import EVENT, KEY, CalCom


def _tools(cal: CalCom, monkeypatch: pytest.MonkeyPatch) -> dict[str, FunctionSchema]:
    monkeypatch.setenv("SHIPVOICE_CALCOM_API_KEY", KEY)
    monkeypatch.setenv("SHIPVOICE_CALCOM_EVENT_TYPE_ID", EVENT)
    client = httpx.AsyncClient(transport=httpx.MockTransport(cal))
    found = tools(plugin, zone="America/Toronto", client=client)
    return {t.name: t for t in found}


def _say(tool: FunctionSchema, **arguments: Any) -> str:
    # As Pipecat runs a handler the model called: the answer goes back
    # through result_callback.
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
    assert len(said) == 1
    return str(said[0])


def test_a_pipecat_context_takes_the_six_booking_tools(monkeypatch):
    found = _tools(CalCom(), monkeypatch)
    context = LLMContext([], tools=list(found.values()))
    names = sorted(t.name for t in context.tools.standard_tools)
    assert names == [
        "book_appointment",
        "cancel_appointment",
        "find_appointment",
        "find_free_slots",
        "list_people",
        "move_appointment",
    ]
    assert found["book_appointment"].required == ["person", "start", "name"]


def test_a_pipecat_tool_answers_the_way_shipvoice_agents_hear_it(monkeypatch):
    found = _tools(CalCom(), monkeypatch)
    assert _say(found["list_people"]) == "One calendar, Cal.com's: use person 'owner'."
    assert (
        _say(found["book_appointment"], person="owner", start="soon", name="Ada")
        == "Give start as YYYY-MM-DDTHH:MM, for example 2026-12-14T14:30."
    )
