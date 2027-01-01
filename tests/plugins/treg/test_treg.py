"""Treg through ShipVoice's Market capability, against Treg's catalog, MCP
server and call relay stood in for at the network with httpx's MockTransport."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from shipvoice.plugins.treg import MARKET, plugin, relay
from shipvoice.plugins.treg import test as check_token
from shipvoice.plugins.treg.catalog import tool_of
from shipvoice.plugins.treg.market import read
from shipvoice.plugins.treg.relay import balance_of
from shipvoice.sdk.plugins import (
    COMPANY,
    PERSON,
    SIMILAR_COMPANIES,
    WORK_EMAIL,
    X_PROFILE,
    CatalogUnreachable,
    Market,
)
from shipvoice.sdk.plugins import (
    PEOPLE as PEOPLE_USE,
)
from shipvoice.sdk.plugins.testing import load_integration

TOKEN = "treg_team_test_token_9fK2"

PLATFORMS = {
    "platforms": [
        {"slug": "people", "label": "People", "category": "Enrichment"},
        {"slug": "x", "label": "X (Twitter)", "category": "Social"},
    ]
}
PEOPLE = {
    "capabilities": [
        {
            "description": "Find a person's work email",
            "endpoints": [
                {
                    "id": "treg.people.email.find",
                    "kind": "routed",
                    "name": "routed: best of 20 providers",
                    "summary": "A work email from a name and a domain.",
                    "cost": {"type": "per_success", "usd": 0.004, "unit": "call"},
                },
                {
                    "id": "acme.people.email.find",
                    "provider_display": "Acme",
                    "name": "Acme email finder",
                    "summary": "A work email from Acme.",
                    "cost": {"type": "per_success", "usd": 0.01, "unit": "call"},
                },
            ],
        }
    ],
    "extended": [],
}
X = {
    "capabilities": [
        {
            "description": "Get a user's public profile",
            "endpoints": [
                {
                    "id": "acme.x.user.profile",
                    "provider_display": "Acme",
                    "name": "An X profile",
                    "summary": "One X account's profile.",
                    "cost": {"type": "free", "value": 0, "unit": "call"},
                },
                # Listed on two platforms: shown once.
                {
                    "id": "acme.people.email.find",
                    "provider_display": "Acme",
                    "name": "Acme email finder",
                    "summary": "A work email from Acme.",
                },
            ],
        }
    ],
    "extended": [],
}


class Treg:
    """Treg's catalog, MCP server and call relay, as this test needs them."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.catalog_down = False
        self.cost_micro = 2000
        self.answer: tuple[int, Any] = (200, {"output": {"email": "a@b.co"}})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/catalog"):
            if self.catalog_down:
                return httpx.Response(503)
            body = {
                "/catalog/platforms": PLATFORMS,
                "/catalog/platforms/people": PEOPLE,
                "/catalog/platforms/x": X,
            }.get(path)
            return httpx.Response(200, json=body) if body else httpx.Response(404)
        if path.startswith("/mcp"):
            return self._mcp(request)
        if path.startswith("/call/"):
            self.calls.append(request)
            status, body = self.answer
            return httpx.Response(
                status,
                json=body,
                headers={"X-Treg-Cost-Micro": str(self.cost_micro)},
            )
        return httpx.Response(404)

    def _mcp(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return httpx.Response(405)
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"detail": "bad token"})
        sent = json.loads(request.content)
        method = sent.get("method")
        if "id" not in sent:
            return httpx.Response(202)
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": sent["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "treg", "version": "1"},
            }
        elif method == "tools/list":
            result = {
                "tools": [
                    {"name": n, "inputSchema": {"type": "object"}}
                    for n in ("catalog_search", "call", "balance")
                ]
            }
        elif method == "tools/call":
            text = json.dumps({"team": "t", "balance_usd": 18.42})
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        else:
            result = {}
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": sent["id"], "result": result}
        )


def _run(stand: Any, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(stand)) as client:
            s = await MARKET.open(client, {"token": TOKEN})
            out = await body(client, s)
            # The token went on this call only: the lent client is as it was, and open.
            assert "authorization" not in client.headers
            assert not client.is_closed
            return out

    return asyncio.run(go())


def test_the_plugin_offers_a_market_found_by_its_entry_point():
    assert isinstance(MARKET, Market)
    assert load_integration("treg").market is MARKET
    assert plugin.fields[0].secret
    assert MARKET.uses[PEOPLE_USE] == "treg.people.search"


def test_a_token_treg_lists_tools_for_passes_and_a_refused_one_says_where_to_make_one():
    stand = Treg()

    async def check(token: str) -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(stand)) as client:
            return await check_token(client, {"token": token})

    ok = asyncio.run(check(TOKEN))
    no = asyncio.run(check("wrong"))
    assert ok.ok and ok.detail == "3 tools"
    assert not no.ok and "team token" in no.message


def test_the_balance_is_read_from_treg_and_from_dollars_or_millionths():
    assert _run(Treg(), lambda c, s: MARKET.balance(c, s)) == 18.42
    assert balance_of(json.dumps({"balance_usd": 3.5})) == 3.5
    assert balance_of(json.dumps({"team": {"balance_micro": 2_500_000}})) == 2.5
    assert balance_of("not json") is None


def test_the_whole_catalog_is_read_and_a_tool_on_two_platforms_shows_once():
    tools = _run(Treg(), lambda c, s: MARKET.catalog(c))
    assert [t.id for t in tools] == [
        "treg.people.email.find",
        "acme.people.email.find",
        "acme.x.user.profile",
    ]
    routed = tools[0]
    assert (routed.name, routed.provider, routed.price_usd) == (
        "Find a person's work email",
        "Routed across providers",
        None,
    )
    assert tools[2].price_usd == 0.0 and tools[2].category == "Social"


def test_a_catalog_treg_cannot_list_says_so():
    stand = Treg()
    stand.catalog_down = True
    with pytest.raises(CatalogUnreachable):
        _run(stand, lambda c, s: MARKET.catalog(c))


def test_a_call_carries_its_cap_and_reports_what_it_cost_and_who_served_it():
    stand = Treg()
    stand.answer = (200, {"output": {"email": "a@b.co"}, "_treg": {"provider": "Acme"}})
    paid = _run(
        stand,
        lambda c, s: MARKET.call(
            c,
            s,
            "treg.people.email.find",
            {"linkedin_url": "x"},
            max_usd=0.05,
            label="use=find_people",
        ),
    )
    sent = stand.calls[0]
    assert sent.headers["X-Treg-Route-Max-Cost"] == "0.050000"
    assert (
        sent.headers["X-Treg-Token"] == TOKEN
        and sent.headers["X-Treg-Meta"] == "use=find_people"
    )
    assert (paid.found, paid.cost_usd, paid.served_by) == (True, 0.002, "Acme")
    assert read(WORK_EMAIL, paid.output) == {"email": "a@b.co"}


def test_a_call_past_its_cap_is_refused_and_a_miss_says_nothing_found():
    stand = Treg()
    stand.answer = (402, {"detail": "over"})
    refused = _run(stand, lambda c, s: MARKET.call(c, s, "t", {}, max_usd=0.01))
    stand.answer = (200, {"output": {}})
    missed = _run(stand, lambda c, s: MARKET.call(c, s, "t", {}, max_usd=0.01))
    assert not refused.found and "over the cap" in (refused.note or "")
    assert not missed.found and missed.note == "Nothing found."


def _slow(monkeypatch, *steps):
    """Treg answering each step in turn: an error to raise, or an answer."""
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(relay.asyncio, "sleep", sleep)
    sent: list[httpx.Request] = []
    left = list(steps)

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        step = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(step, Exception):
            raise step
        return step

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as c:
            return await relay.call(c, TOKEN, "t", {}, max_usd=0.05)

    return asyncio.run(go()), sent, waited


def test_a_call_that_timed_out_is_asked_for_again_without_paying_twice(monkeypatch):
    paid, sent, waited = _slow(
        monkeypatch,
        httpx.ReadTimeout("slow"),
        httpx.Response(409, headers={"Retry-After": "3"}),
        httpx.Response(
            200,
            json={"output": {"email": "a@b.co"}},
            headers={"X-Treg-Cost-Micro": "23500"},
        ),
    )
    assert (paid.found, paid.cost_usd) == (True, 0.0235)
    keys = {r.headers["Idempotency-Key"] for r in sent}
    assert len(sent) == 3 and len(keys) == 1
    assert waited == [3.0]


def test_a_repeated_call_reports_what_the_first_send_cost(monkeypatch):
    paid, _, _ = _slow(
        monkeypatch,
        httpx.ReadTimeout("slow"),
        httpx.Response(
            200,
            json={"output": {"email": "a@b.co"}, "_treg": {"charged_micro": 8000}},
            headers={"X-Treg-Cost-Micro": "0", "X-Treg-Idempotent-Replay": "true"},
        ),
    )
    assert (paid.found, paid.cost_usd) == (True, 0.008)


def test_two_calls_never_share_a_key(monkeypatch):
    done = httpx.Response(200, json={"output": {}})
    _, first, _ = _slow(monkeypatch, done)
    _, second, _ = _slow(monkeypatch, done)
    assert first[0].headers["Idempotency-Key"] != second[0].headers["Idempotency-Key"]


def test_a_call_with_no_answer_counts_at_its_cap_and_says_so(monkeypatch):
    for never in (
        httpx.ReadTimeout("slow"),
        httpx.Response(409),
        httpx.Response(202, json={"_treg": {"outcome": "pending"}}),
    ):
        paid, _, _ = _slow(monkeypatch, never)
        assert not paid.found and paid.cost_usd == 0.05
        assert "may have been charged" in (paid.note or "")


def test_a_call_that_never_reached_treg_costs_nothing(monkeypatch):
    paid, sent, _ = _slow(monkeypatch, httpx.ConnectError("down"))
    assert not paid.found and paid.cost_usd == 0 and len(sent) == 1


def test_each_use_reads_its_answer_in_plain_fields():
    assert read(
        X_PROFILE, {"username": "ada", "display_name": "Ada", "followers_count": 9}
    ) == {
        "name": "Ada",
        "followers": 9,
    }
    assert read(X_PROFILE, {"username": ""}) is None
    assert read(COMPANY, {"company_name": "Acme", "headcount": 40}) == {
        "name": "Acme",
        "employees": 40,
    }
    (row,) = read(
        PEOPLE_USE,
        {
            "people": [
                {
                    "first_name": "Ada",
                    "last_name": "Lo",
                    "job_title": "CTO",
                    "company": {"name": "Acme", "domain": "acme.io"},
                    "location": {"city": "Toronto", "country": "Canada"},
                    "linkedin": "linkedin.com/in/ada",
                }
            ]
        },
    )
    assert row == {
        "name": "Ada Lo",
        "title": "CTO",
        "company": "Acme",
        "company_domain": "acme.io",
        "location": "Toronto, Canada",
        "linkedin_url": "linkedin.com/in/ada",
    }
    assert (
        read(PERSON, {"headline": "Founder", "employer": "Acme"})["title"] == "Founder"
    )
    assert read(PERSON, {}) is None
    assert read(
        SIMILAR_COMPANIES, {"companies": [{"name": "B", "website": "b.io"}]}
    ) == [{"name": "B", "domain": "b.io"}]
    assert read(WORK_EMAIL, {}) is None
    assert tool_of({"id": ""}, "x") is None
