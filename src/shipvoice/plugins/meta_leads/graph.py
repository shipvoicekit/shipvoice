"""The few Meta Graph API reads lead forms need.

Proven on a real portfolio on 2026-12-10: a system user token, given the Page
with leads access, reads the Page and its Page token from me/accounts, reads a
form's leads and filters them by time. Listing a Page's lead forms is the one
read Meta takes only with the Page token, so it is fetched here and never kept.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from shipvoice.sdk.plugins import FormsRefused

GRAPH = "https://graph.facebook.com/v24.0"
TIMEOUT_S = 15.0
# The most leads read from one form in one round.
MOST_LEADS = 100


async def _get(
    client: httpx.AsyncClient, path: str, token: str, params: dict[str, str]
) -> dict[str, Any]:
    try:
        answer = await client.get(
            f"{GRAPH}/{path}",
            params={**params, "access_token": token},
            timeout=TIMEOUT_S,
        )
    except httpx.HTTPError as failed:
        raise FormsRefused(f"Meta could not be reached: {failed}") from failed
    try:
        body = answer.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    error = body.get("error")
    if answer.status_code != 200 or isinstance(error, dict):
        said = error.get("message") if isinstance(error, dict) else ""
        raise FormsRefused(str(said or f"Meta answered {answer.status_code}"))
    return body


def _rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    found = body.get("data")
    return [x for x in found if isinstance(x, dict)] if isinstance(found, list) else []


async def pages(client: httpx.AsyncClient, token: str) -> list[dict[str, Any]]:
    """The Pages the token reaches, each with its id, name, tasks and Page token."""
    return _rows(
        await _get(
            client, "me/accounts", token, {"fields": "id,name,tasks,access_token"}
        )
    )


def reads_leads(page: dict[str, Any]) -> bool:
    tasks = page.get("tasks")
    return isinstance(tasks, list) and "MANAGE_LEADS" in tasks


async def forms(
    client: httpx.AsyncClient, page_id: str, page_token: str
) -> list[dict[str, Any]]:
    """The Page's lead forms that take leads now, with what each one asks."""
    found = _rows(
        await _get(
            client,
            f"{page_id}/leadgen_forms",
            page_token,
            {"fields": "id,name,status,questions", "limit": "100"},
        )
    )
    return [f for f in found if f.get("status") == "ACTIVE"]


async def leads_after(
    client: httpx.AsyncClient, form_id: str, token: str, after: int
) -> list[dict[str, Any]]:
    """A form's leads made after a time, in seconds since 1970."""
    return _rows(
        await _get(
            client,
            f"{form_id}/leads",
            token,
            {
                "fields": "id,created_time,field_data",
                "filtering": json.dumps(
                    [
                        {
                            "field": "time_created",
                            "operator": "GREATER_THAN",
                            "value": after,
                        }
                    ]
                ),
                "limit": str(MOST_LEADS),
            },
        )
    )
