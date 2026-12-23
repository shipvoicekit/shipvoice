"""Agent tools for an email campaign: add the caller, and take a person out.
Fakes stand in for the service; the Instantly test runs on mocked HTTP."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import pytest

from shipvoice.sdk.plugins import (
    EmailLead,
    Integration,
    Outcome,
    OutreachRefused,
    OutreachUnreachable,
    Session,
)
from shipvoice.sdk.tools import AgentTool, Call, agent_tools


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


class FakeOutreach:
    """The parts of an Outreach the tools use, recording each call."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.added: list[tuple[str, list[EmailLead]]] = []
        self.removed: list[tuple[str, str]] = []
        self.opened: list[Mapping[str, str]] = []
        self.fail = fail
        self.already: set[str] = set()

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        self.opened.append(dict(values))
        return Session(token=values.get("api_key", ""))

    async def add_leads(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        leads: Sequence[EmailLead],
        *,
        once_ever: bool = False,
        skip_if_in_campaign: bool = True,
    ) -> set[str]:
        if self.fail:
            raise self.fail
        self.added.append((campaign_id, list(leads)))
        return {lead.email for lead in leads if lead.email not in self.already}

    async def remove_lead(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str, email: str
    ) -> None:
        if self.fail:
            raise self.fail
        self.removed.append((campaign_id, email))


def _tools(
    fake: FakeOutreach, values: Mapping[str, str], plugin_id: str = "mailer"
) -> dict[str, AgentTool]:
    plugin = Integration(id=plugin_id, name="Mailer", test=_ok, outreach=fake)
    return {t.name: t for t in agent_tools(plugin, values)}


def _run(tool: AgentTool, args: Mapping[str, Any], caller: str | None = None) -> str:
    return asyncio.run(tool.run(args, Call(caller=caller)))


def test_without_a_campaign_there_are_no_tools_and_the_log_says_why(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        assert _tools(FakeOutreach(), {"api_key": "k"}) == {}
    assert "SHIPVOICE_MAILER_CAMPAIGN" in caplog.text


def test_the_tools_are_named_after_the_plugin() -> None:
    found = _tools(FakeOutreach(), {"api_key": "k", "campaign": "c1"}, "acme")
    assert set(found) == {"acme_add_leads", "acme_stop_lead"}
    assert "agree" in found["acme_add_leads"].description
    assert "email" in found["acme_add_leads"].description
    # The model never picks a campaign: no argument names one.
    for tool in found.values():
        assert "campaign" not in json.dumps(tool.parameters["properties"])


def test_adding_the_caller_joins_the_builder_s_campaign_with_their_number() -> None:
    fake = FakeOutreach()
    found = _tools(fake, {"api_key": "k", "campaign": "c1"})
    said = _run(
        found["mailer_add_leads"],
        {"email": "John.Doe@Example.com", "first_name": "John", "last_name": "Doe"},
        caller="+14165550142",
    )
    assert "added" in said.lower()
    campaign, leads = fake.added[0]
    assert campaign == "c1"
    assert leads[0].email == "john.doe@example.com"
    assert (leads[0].first_name, leads[0].last_name) == ("John", "Doe")
    assert leads[0].phone == "+14165550142"
    assert fake.opened[0]["api_key"] == "k"


def test_an_address_that_is_not_one_is_asked_again() -> None:
    fake = FakeOutreach()
    found = _tools(fake, {"api_key": "k", "campaign": "c1"})
    said = _run(found["mailer_add_leads"], {"email": "john at example"})
    assert "spell" in said.lower()
    assert fake.added == []


def test_someone_already_on_the_list_is_told_so() -> None:
    fake = FakeOutreach()
    fake.already = {"john.doe@example.com"}
    found = _tools(fake, {"api_key": "k", "campaign": "c1"})
    said = _run(found["mailer_add_leads"], {"email": "john.doe@example.com"})
    assert "already" in said.lower()


def test_one_call_adds_at_most_two_people() -> None:
    fake = FakeOutreach()
    found = _tools(fake, {"api_key": "k", "campaign": "c1"})
    for address in ("a@example.com", "b@example.com"):
        _run(found["mailer_add_leads"], {"email": address})
    said = _run(found["mailer_add_leads"], {"email": "c@example.com"})
    assert len(fake.added) == 2
    assert "all" in said.lower()


def test_stopping_a_lead_takes_them_out_of_that_campaign_only() -> None:
    fake = FakeOutreach()
    found = _tools(fake, {"api_key": "k", "campaign": "c1"})
    said = _run(found["mailer_stop_lead"], {"email": "John.Doe@example.com"})
    assert fake.removed == [("c1", "john.doe@example.com")]
    assert "no more" in said.lower()


def test_a_refusal_or_an_outage_is_said_in_words() -> None:
    for error in (OutreachRefused(401, "bad key"), OutreachUnreachable("down")):
        found = _tools(FakeOutreach(error), {"api_key": "k", "campaign": "c1"})
        said = _run(found["mailer_add_leads"], {"email": "a@example.com"})
        assert "could not" in said.lower()
        said = _run(found["mailer_stop_lead"], {"email": "a@example.com"})
        assert "could not" in said.lower()


def test_instantly_adds_and_stops_through_its_api_on_mocked_http() -> None:
    from shipvoice.plugins.instantly import plugin

    seen: list[tuple[str, str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        assert request.headers["Authorization"] == "Bearer test-key"
        if request.url.path.endswith("/leads/add"):
            return httpx.Response(
                200,
                json={
                    "leads_uploaded": 1,
                    "created_leads": [{"email": "john.doe@example.com", "id": "l1"}],
                },
            )
        if request.url.path.endswith("/leads/list"):
            return httpx.Response(
                200, json={"items": [{"id": "l1", "email": "john.doe@example.com"}]}
            )
        if request.method == "DELETE":
            return httpx.Response(200, json={})
        return httpx.Response(404, json={})

    async def go() -> tuple[str, str]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            found = {
                t.name: t
                for t in agent_tools(
                    plugin, {"api_key": "test-key", "campaign": "c1"}, client=client
                )
            }
            added = await found["instantly_add_leads"].run(
                {"email": "john.doe@example.com", "first_name": "John"}, Call()
            )
            stopped = await found["instantly_stop_lead"].run(
                {"email": "john.doe@example.com"}, Call()
            )
            return added, stopped

    added, stopped = asyncio.run(go())
    assert "added" in added.lower() and "no more" in stopped.lower()
    method, path, body = seen[0]
    assert (method, path) == ("POST", "/api/v2/leads/add")
    assert body["campaign_id"] == "c1"
    assert body["leads"][0]["email"] == "john.doe@example.com"
    assert ("DELETE", "/api/v2/leads/l1", None) in seen


class SlowOutreach(FakeOutreach):
    async def add_leads(self, *a: Any, **k: Any) -> set[str]:
        await asyncio.sleep(0.01)
        return await super().add_leads(*a, **k)


def test_adds_at_the_same_time_keep_to_the_limit() -> None:
    fake = SlowOutreach()
    add = _tools(fake, {"api_key": "k", "campaign": "c1"})["mailer_add_leads"]

    async def three() -> None:
        await asyncio.gather(
            *(add.run({"email": f"{n}@example.com"}, Call()) for n in "abc")
        )

    asyncio.run(three())
    assert len(fake.added) == 2


def test_an_address_the_list_did_not_take_is_said_without_guessing_why() -> None:
    fake = FakeOutreach()
    fake.already = {"john.doe@example.com"}
    found = _tools(fake, {"api_key": "k", "campaign": "c1"})
    said = _run(found["mailer_add_leads"], {"email": "john.doe@example.com"})
    assert "already get" not in said.lower()
    assert "did not take" in said.lower()


def test_stopping_says_it_leaves_this_list_only_and_a_later_add_is_tried() -> None:
    fake = FakeOutreach()
    found = _tools(fake, {"api_key": "k", "campaign": "c1"})
    stop = found["mailer_stop_lead"]
    assert "this" in stop.description.lower() and "only" in stop.description.lower()
    said = _run(stop, {"email": "john.doe@example.com"})
    assert "if they were on it" in said.lower()
    _run(found["mailer_add_leads"], {"email": "john.doe@example.com"})
    assert len(fake.added) == 1
