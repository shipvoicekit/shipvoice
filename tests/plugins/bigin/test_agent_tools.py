"""Bigin's deal tools in a plain LiveKit Agents agent, with no ShipVoice: the
keys from the environment, Bigin stood in for at the network."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from livekit.agents.llm import RawFunctionTool
from livekit.agents.llm.utils import prepare_function_arguments

from shipvoice.plugins.bigin import crm, plugin
from shipvoice.sdk.livekit import tools
from shipvoice.sdk.tools import Call
from tests.plugins.bigin.test_bigin import CALLER, GOOD, Bigin


class BiginWithDeals(Bigin):
    """Bigin with the caller's deal on their contact, and deal, contact and
    task writes."""

    def __init__(self) -> None:
        super().__init__()
        self.writes: list[tuple[str, str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        if path == "/bigin/v2/Pipelines" and request.method == "GET":
            self.asked.append(request)
            mine = {
                "id": "d1",
                "Deal_Name": "Doe estate",
                "Stage": "Proposal",
                "Sub_Pipeline": "Renewals",
                "Layout": {"id": "pl1"},
                "Contact_Name": {"id": "b1", "name": "John Doe"},
            }
            other = {"id": "d9", "Deal_Name": "Acme", "Stage": "Proposal"}
            return httpx.Response(200, json={"data": [mine, other], "info": {}})
        if path in ("/bigin/v2/Pipelines", "/bigin/v2/Tasks") or (
            path == "/bigin/v2/Contacts" and request.method == "PUT"
        ):
            self.asked.append(request)
            self.writes.append((request.method, path, body))
            return httpx.Response(
                201 if request.method == "POST" else 200,
                json={"data": [{"status": "success", "details": {"id": "w1"}}]},
            )
        return super().__call__(request)


@pytest.fixture(autouse=True)
def _fresh_tokens():
    crm._zoho_tokens.clear()
    yield
    crm._zoho_tokens.clear()


def _tools(
    bigin: Bigin, monkeypatch: pytest.MonkeyPatch, caller: str | None = CALLER
) -> dict[str, RawFunctionTool]:
    for name, value in GOOD.items():
        monkeypatch.setenv(f"SHIPVOICE_BIGIN_{name.upper()}", value)
    client = httpx.AsyncClient(transport=httpx.MockTransport(bigin))
    found = tools(plugin, call=lambda _context: Call(caller=caller), client=client)
    return {t.info.name: t for t in found}


def _say(tool: RawFunctionTool, **arguments: Any) -> str:
    async def go() -> str:
        args, kwargs = prepare_function_arguments(
            fnc=tool, json_arguments=json.dumps(arguments)
        )
        said: str = await tool(*args, **kwargs)
        return said

    return asyncio.run(go())


def test_a_livekit_agent_gets_the_five_deal_tools(monkeypatch):
    assert sorted(_tools(BiginWithDeals(), monkeypatch)) == [
        "create_deal",
        "create_task",
        "find_deal",
        "move_deal",
        "update_contact",
    ]


def test_the_caller_hears_only_their_own_deals(monkeypatch):
    said = _say(_tools(BiginWithDeals(), monkeypatch)["find_deal"])
    assert said == (
        "Their deals: Doe estate: Sales Pipeline Standard, Renewals, at Proposal"
        " (deal_id d1). Never read the deal_id aloud."
    )


def test_a_move_to_a_stage_the_sub_pipeline_lacks_names_its_stages(monkeypatch):
    bigin = BiginWithDeals()
    found = _tools(bigin, monkeypatch)
    said = _say(found["move_deal"], deal_id="d1", stage="Qualification")
    assert said == (
        "Qualification is not a stage of Doe estate. The stages are: Proposal,"
        " Closed Won."
    )
    assert _say(found["move_deal"], deal_id="d1", stage="Closed Won") == (
        "Moved Doe estate to Closed Won."
    )
    assert bigin.writes[-1][2] == {
        "data": [{"id": "d1", "Stage": "Closed Won", "Sub_Pipeline": "Renewals"}]
    }
    assert _say(found["move_deal"], deal_id="d9", stage="Proposal") == (
        "That deal is not the caller's."
    )


def test_a_new_deal_opens_at_the_first_stage_of_the_pipeline_named(monkeypatch):
    bigin = BiginWithDeals()
    said = _say(
        _tools(bigin, monkeypatch)["create_deal"],
        name="John Doe, will",
        pipeline="sales",
        sub_pipeline="renewals",
    )
    assert said == "Opened John Doe, will at Proposal."
    (row,) = bigin.writes[-1][2]["data"]
    assert row["Pipeline"] == {"id": "pl1"}
    assert row["Contact_Name"] == {"id": "b1"}


def test_details_and_a_task_land_on_the_caller_s_contact(monkeypatch):
    bigin = BiginWithDeals()
    found = _tools(bigin, monkeypatch)
    assert _say(found["update_contact"], email="not-an-email") == (
        "not-an-email is not an email address. Ask again."
    )
    assert _say(found["update_contact"], first_name="John", last_name="Doe") == (
        "Saved on their record."
    )
    assert bigin.writes[-1][2] == {
        "data": [{"id": "b1", "First_Name": "John", "Last_Name": "Doe"}]
    }
    assert _say(found["create_task"], subject="Call John back", due_date="soon") == (
        "soon is not a date. Give it as year-month-day."
    )
    assert _say(found["create_task"], subject="Call John back") == (
        "The team has it. Tell the caller someone will follow up."
    )


def test_without_the_caller_s_number_the_agent_takes_a_message(monkeypatch):
    found = _tools(BiginWithDeals(), monkeypatch, caller=None)
    assert _say(found["find_deal"]) == (
        "Deals cannot be read on this call. Offer to take a message."
    )
