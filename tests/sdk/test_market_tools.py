"""Agent tools for a marketplace of paid APIs: only the uses the builder
allows, and only under the builder's spend cap for the call. Fakes stand in
for the service; the Treg test runs on mocked HTTP."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import Any

import httpx
import pytest

from shipvoice.sdk.plugins import (
    COMPANY,
    PEOPLE,
    PERSON,
    Integration,
    MarketTool,
    Outcome,
    Paid,
    Session,
)
from shipvoice.sdk.tools import AgentTool, Call, agent_tools


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


class FakeMarket:
    uses: Mapping[str, str] = {
        COMPANY: "m.company",
        PEOPLE: "m.people",
        PERSON: "m.person",
    }

    def __init__(self, cost: float = 0.02, found: Any = None) -> None:
        self.calls: list[tuple[str, dict[str, Any], float]] = []
        self.cost = cost
        self.found = found

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        return Session(token=values.get("token", ""))

    async def catalog(self, client: httpx.AsyncClient) -> list[MarketTool]:
        return []

    async def balance(self, client: httpx.AsyncClient, s: Session) -> float | None:
        return None

    async def call(
        self,
        client: httpx.AsyncClient,
        s: Session,
        tool: str,
        given: Mapping[str, Any],
        *,
        max_usd: float,
        label: str = "",
    ) -> Paid:
        self.calls.append((tool, dict(given), max_usd))
        if self.cost > max_usd:
            return Paid(False, note="over the cap")
        return Paid(True, output=self.found, cost_usd=self.cost)

    def read(self, use: str, output: Any) -> Any:
        return output


def _tools(
    fake: FakeMarket, values: Mapping[str, str], plugin_id: str = "paid"
) -> dict[str, AgentTool]:
    plugin = Integration(id=plugin_id, name="Paid", test=_ok, market=fake)
    return {t.name: t for t in agent_tools(plugin, values)}


def _run(tool: AgentTool, args: Mapping[str, Any]) -> str:
    return asyncio.run(tool.run(args, Call()))


ALL = {"token": "t", "max_usd_per_call": "0.05", "uses": "company,person"}


def test_without_a_cap_or_without_uses_there_are_no_tools_and_the_log_says_why(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        assert _tools(FakeMarket(), {"token": "t", "uses": "company"}) == {}
        assert _tools(FakeMarket(), {"token": "t", "max_usd_per_call": "0.05"}) == {}
        assert _tools(FakeMarket(), {**ALL, "max_usd_per_call": "nothing"}) == {}
        assert _tools(FakeMarket(), {**ALL, "max_usd_per_call": "0"}) == {}
    assert "SHIPVOICE_PAID_MAX_USD_PER_CALL" in caplog.text
    assert "SHIPVOICE_PAID_USES" in caplog.text


def test_only_the_allowed_uses_the_market_serves_become_tools(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        found = _tools(FakeMarket(), {**ALL, "uses": "company,work_email,people"})
    assert set(found) == {"paid_company", "paid_people"}
    assert "work_email" in caplog.text


def test_a_company_is_looked_up_under_the_cap_and_said_plainly() -> None:
    fake = FakeMarket(found={"name": "Maple Street Clinic", "industry": "Health"})
    found = _tools(fake, ALL)
    said = _run(found["paid_company"], {"domain": "maplestreet.example"})
    assert "Maple Street Clinic" in said and "Health" in said
    tool, given, cap = fake.calls[0]
    assert (tool, given) == ("m.company", {"domain": "maplestreet.example"})
    assert cap == pytest.approx(0.05)


def test_the_cap_is_for_the_whole_call_and_runs_down_with_each_lookup() -> None:
    fake = FakeMarket(cost=0.02, found={"name": "Kai", "title": "Owner"})
    found = _tools(fake, ALL)
    for _ in range(2):
        _run(found["paid_person"], {"linkedin_url": "https://linkedin.com/in/kai"})
    caps = [c for _, _, c in fake.calls]
    assert caps == [pytest.approx(0.05), pytest.approx(0.03)]
    # 0.01 is left: the next lookup goes out capped at it, and the market
    # refuses it; after that nothing is left to try.
    said = _run(found["paid_person"], {"linkedin_url": "https://linkedin.com/in/kai"})
    assert fake.calls[-1][2] == pytest.approx(0.01)
    assert "could not" in said.lower() or "nothing" in said.lower()


def test_nothing_is_called_once_the_call_s_budget_is_spent() -> None:
    fake = FakeMarket(cost=0.05, found={"name": "Kai"})
    found = _tools(fake, ALL)
    _run(found["paid_person"], {"linkedin_url": "https://linkedin.com/in/kai"})
    said = _run(found["paid_company"], {"domain": "maplestreet.example"})
    assert len(fake.calls) == 1
    assert "spent" in said.lower()


def test_a_miss_says_nothing_was_found() -> None:
    found = _tools(FakeMarket(found=None), ALL)
    said = _run(found["paid_company"], {"domain": "maplestreet.example"})
    assert "nothing" in said.lower()


def test_a_lookup_needs_what_its_use_is_given() -> None:
    fake = FakeMarket()
    found = _tools(fake, ALL)
    said = _run(found["paid_company"], {})
    assert fake.calls == []
    assert "website" in said.lower()


def test_treg_is_called_with_the_cap_on_mocked_http() -> None:
    from shipvoice.plugins.treg import plugin

    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            headers={"X-Treg-Cost-Micro": "20000"},
            json={"output": {"name": "Maple Street Clinic", "industry": "Health"}},
        )

    async def go() -> str:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            found = {
                t.name: t
                for t in agent_tools(
                    plugin,
                    {
                        "token": "test-token",
                        "max_usd_per_call": "0.10",
                        "uses": "company",
                    },
                    client=client,
                )
            }
            assert set(found) == {"treg_company"}
            return await found["treg_company"].run(
                {"domain": "maplestreet.example"}, Call()
            )

    said = asyncio.run(go())
    request = seen[0]
    assert request.url.path == "/call/treg.companies.enrich"
    assert request.headers["X-Treg-Route-Max-Cost"] == "0.100000"
    assert json.loads(request.content) == {"domain": "maplestreet.example"}
    assert "Maple Street Clinic" in said


class SlowMarket(FakeMarket):
    """Each lookup waits, so two can be in flight at once."""

    async def call(
        self,
        client: httpx.AsyncClient,
        s: Session,
        tool: str,
        given: Mapping[str, Any],
        *,
        max_usd: float,
        label: str = "",
    ) -> Paid:
        await asyncio.sleep(0.01)
        return await super().call(client, s, tool, given, max_usd=max_usd, label=label)


def test_lookups_at_the_same_time_share_the_cap() -> None:
    fake = SlowMarket(cost=0.04, found={"name": "Kai"})
    person = _tools(fake, ALL)["paid_person"]

    async def both() -> list[str]:
        args = {"linkedin_url": "https://linkedin.com/in/kai"}
        return list(
            await asyncio.gather(person.run(args, Call()), person.run(args, Call()))
        )

    asyncio.run(both())
    # The first spends 0.04 of 0.05; the second may only go out under 0.01.
    caps = sorted(c for _, _, c in fake.calls)
    assert caps[-1] == pytest.approx(0.05)
    assert len(caps) == 1 or caps[0] == pytest.approx(0.01)


class BrokenMarket(FakeMarket):
    def __init__(self, how: str) -> None:
        super().__init__()
        self.how = how

    async def call(
        self,
        client: httpx.AsyncClient,
        s: Session,
        tool: str,
        given: Mapping[str, Any],
        *,
        max_usd: float,
        label: str = "",
    ) -> Paid:
        self.calls.append((tool, dict(given), max_usd))
        if self.how == "raise":
            raise httpx.ReadTimeout("slow")
        return Paid(False, note="could not be reached")


def test_a_lookup_whose_charge_is_unknown_counts_as_all_that_was_left() -> None:
    for how in ("raise", "unreached"):
        fake = BrokenMarket(how)
        found = _tools(fake, ALL)
        _run(found["paid_company"], {"domain": "maplestreet.example"})
        said = _run(found["paid_company"], {"domain": "maplestreet.example"})
        assert len(fake.calls) == 1
        assert "spent" in said.lower()


def test_an_endless_cap_is_no_cap() -> None:
    for cap in ("inf", "nan", "-1"):
        assert _tools(FakeMarket(), {**ALL, "max_usd_per_call": cap}) == {}


def test_a_plain_miss_costs_only_what_it_says() -> None:
    class Missing(FakeMarket):
        async def call(self, *a: Any, max_usd: float, **k: Any) -> Paid:
            self.calls.append(("m", {}, max_usd))
            return Paid(False, note="Nothing found.")

    fake = Missing()
    found = _tools(fake, ALL)
    for _ in range(2):
        assert "nothing" in _run(found["paid_company"], {"domain": "a.example"}).lower()
    assert len(fake.calls) == 2
