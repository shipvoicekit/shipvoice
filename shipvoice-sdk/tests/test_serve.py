"""The standalone host: an integration's page routes and tools, without ShipVoice."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from shipvoice_sdk.integrations import (
    Field,
    Integration,
    Outcome,
    Param,
    Route,
    RouteRefused,
    Tool,
)
from shipvoice_sdk.integrations.contract import Context, RouteRequest
from shipvoice_sdk.integrations.serve import env_values, router


async def _test(http: Any, values: Mapping[str, str]) -> Outcome:
    return Outcome(ok=True, message="ok")


async def _campaigns(context: Context, request: RouteRequest) -> Any:
    answer = await context.http.get("https://api.acme.test/campaigns")
    return {
        "key": context.values["api_key"],
        "found": answer.json(),
        "q": dict(request.query),
    }


async def _rename(context: Context, request: RouteRequest) -> Any:
    await context.host.save_values({"label": request.body["label"]})
    return {"label": context.values["label"]}


async def _refuse(context: Context, request: RouteRequest) -> Any:
    raise RouteRefused(409, "That campaign is already running.")


async def _count(context: Context, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
    entry = await context.state.get("count")
    n = (entry.value if entry else 0) + int(arguments.get("by", 1))
    await context.state.put("count", n)
    return {"count": n}


plugin = Integration(
    id="acme",
    name="Acme",
    test=_test,
    fields=(
        Field("api_key", "API key", secret=True),
        Field("label", "Label", required=False),
    ),
    routes=(
        Route("GET", "/campaigns", _campaigns),
        Route("POST", "/label", _rename, access="write"),
        Route("POST", "/start", _refuse, access="write"),
    ),
    tools=(
        Tool(
            id="count_up",
            name="Count up",
            does="Adds to a count.",
            access="write",
            run=_count,
            params=(Param("by", "number", "How much to add.", required=False),),
        ),
    ),
)


def _vendor(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[{"id": "c1"}])


@asynccontextmanager
async def _client():  # type: ignore[no-untyped-def]
    async with httpx.AsyncClient(transport=httpx.MockTransport(_vendor)) as client:
        yield client


def _app(values: Mapping[str, str] | None) -> TestClient:
    app = FastAPI()
    app.include_router(router(plugin, values=values, client=_client), prefix="/acme")
    return TestClient(app)


def test_a_page_route_runs_with_the_values_it_was_given() -> None:
    answer = _app({"api_key": "k1"}).get("/acme/x/campaigns?status=active")
    assert answer.status_code == 200
    assert answer.json() == {
        "key": "k1",
        "found": [{"id": "c1"}],
        "q": {"status": "active"},
    }


def test_values_come_from_shipvoice_variables_by_default() -> None:
    assert env_values(plugin, {"SHIPVOICE_ACME_API_KEY": "k2", "OTHER": "x"}) == {
        "api_key": "k2"
    }


def test_without_its_key_it_says_which_variable_to_set() -> None:
    answer = _app({}).get("/acme/x/campaigns")
    assert answer.status_code == 404
    assert (
        answer.json()["detail"] == "Acme is not connected. Set SHIPVOICE_ACME_API_KEY."
    )


def test_an_unknown_route_or_method_is_not_found() -> None:
    app = _app({"api_key": "k1"})
    assert app.post("/acme/x/campaigns").status_code == 404
    assert app.get("/acme/x/nothing").status_code == 404


def test_a_saved_value_is_kept_for_the_next_call() -> None:
    app = _app({"api_key": "k1"})
    assert app.post("/acme/x/label", json={"label": "Team"}).json() == {"label": "Team"}


def test_a_tool_runs_with_its_arguments_and_keeps_its_state() -> None:
    app = _app({"api_key": "k1"})
    assert app.post("/acme/tools/count_up", json={"by": 2}).json() == {"count": 2}
    assert app.post("/acme/tools/count_up").json() == {"count": 3}


def test_the_root_says_what_it_offers() -> None:
    about = _app({}).get("/acme/").json()
    assert about["connected"] is False
    assert [r["path"] for r in about["routes"]] == ["/campaigns", "/label", "/start"]
    assert about["tools"][0]["id"] == "count_up"


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]"])
def test_a_body_that_is_not_json_arguments_is_refused(body: bytes) -> None:
    answer = _app({"api_key": "k1"}).post("/acme/tools/count_up", content=body)
    assert answer.status_code == 422


def test_a_route_that_refuses_answers_with_its_status_and_words() -> None:
    answer = _app({"api_key": "k1"}).post("/acme/x/start")
    assert answer.status_code == 409
    assert answer.json()["detail"] == "That campaign is already running."
