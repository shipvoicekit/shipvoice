"""Treg's call relay and its MCP server, as one team token reaches them.

- POST https://treg.to/call/<tool id>, the token in X-Treg-Token.
- X-Treg-Route-Max-Cost, in US dollars, caps one call; past it Treg answers
  402 and charges nothing. 402 also means the team's balance is empty.
- X-Treg-Cost-Micro, in millionths of a dollar, says what the call cost.
- Idempotency-Key lets a call be sent again without paying twice: Treg hands
  back the first call's answer, or 409 while it still runs. A routed call tries
  several providers in turn, so it can outlast one request.
- The MCP server lists the tools the token may use and reports the balance.

Checked against treg.to/docs, /skill.md and /integrate.md on 2026-12-27.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Mapping
from typing import Any

import httpx

from shipvoice.sdk.extras import require
from shipvoice.sdk.plugins import Paid

CALL = "https://treg.to/call/"
MCP = "https://treg.to/mcp/"
TIMEOUT_S = 30.0
# One call is sent at most this often, always under the same key: about three
# minutes in all, as a routed email lookup was seen to take just over two.
SENDS = 6
# How long to wait when Treg says the first send still runs and names no time.
STILL_RUNNING_S = 5.0
LONGEST_WAIT_S = 20.0


def _wait(answer: httpx.Response) -> float:
    asked = answer.headers.get("Retry-After", "")
    seconds = float(asked) if asked.isdigit() else STILL_RUNNING_S
    return min(seconds, LONGEST_WAIT_S)


async def _send(
    client: httpx.AsyncClient, url: str, headers: Mapping[str, str], given: Any
) -> httpx.Response | None:
    """The answer to one call, sent again under one key while it is slow; None
    when it never came. An error means Treg never got it."""
    keyed = {**headers, "Idempotency-Key": uuid.uuid4().hex}
    answer: httpx.Response | None = None
    reached = False
    for send in range(SENDS):
        try:
            answer = await client.post(
                url, headers=keyed, json=given, timeout=TIMEOUT_S
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            if not reached:
                raise
            return None
        except httpx.TransportError:
            # Sent, but the answer was lost: Treg may be running it, or done.
            reached, answer = True, None
            continue
        if answer.status_code != 409:
            return answer
        reached = True
        if send < SENDS - 1:
            await asyncio.sleep(_wait(answer))
    return answer


async def call(
    client: httpx.AsyncClient,
    token: str,
    tool: str,
    given: Mapping[str, Any],
    *,
    max_usd: float,
    label: str = "",
) -> Paid:
    """One tool under a cap: found, its answer's output, what it cost, who
    served it, and why nothing came back."""
    headers = {
        "X-Treg-Token": token,
        "X-Treg-Route-Max-Cost": f"{max(max_usd, 0):.6f}",
    }
    if label:
        headers["X-Treg-Meta"] = label
    try:
        answer = await _send(client, f"{CALL}{tool}", headers, dict(given))
    except httpx.HTTPError as error:
        return Paid(False, note=f"Treg could not be reached ({type(error).__name__}).")
    if answer is None or answer.status_code in (202, 409):
        # What it cost is unknown, so it counts as the most it could have been:
        # a daily cap must never be passed by calls nobody saw end.
        return Paid(
            False,
            cost_usd=max(max_usd, 0.0),
            note="Treg did not answer in time. The call may have been charged, so it "
            "counts at its cap.",
        )
    body: Any
    try:
        body = answer.json()
    except ValueError:
        body = None
    meta = body.get("_treg") if isinstance(body, dict) else None
    meta = meta if isinstance(meta, dict) else {}
    micro = answer.headers.get("X-Treg-Cost-Micro")
    if not (micro and micro.isdigit()) and isinstance(meta.get("charged_micro"), int):
        micro = str(meta["charged_micro"])
    cost = int(micro) / 1_000_000 if micro and micro.isdigit() else 0.0
    if answer.headers.get("X-Treg-Idempotent-Replay") == "true" and isinstance(
        meta.get("charged_micro"), int
    ):
        # The repeat itself is free; the first send is what was paid for.
        cost = max(cost, meta["charged_micro"] / 1_000_000)
    served = meta.get("provider") or meta.get("served_by")
    served_by = str(served) if served else None
    if answer.status_code == 402:
        return Paid(
            False,
            cost_usd=cost,
            served_by=served_by,
            note="Treg refused: over the cap, or the balance is empty.",
        )
    if answer.status_code >= 400:
        said = body.get("detail") if isinstance(body, dict) else None
        note = f"Treg answered {answer.status_code}" + (f": {said}" if said else ".")
        return Paid(False, cost_usd=cost, served_by=served_by, note=note)
    output = body.get("output") if isinstance(body, dict) else body
    found = output not in (None, "", [], {})
    return Paid(
        found,
        output if found else None,
        cost_usd=cost,
        served_by=served_by,
        note=None if found else "Nothing found.",
    )


class McpRefused(Exception):
    """Treg's MCP server did not answer as asked. The message says why."""


async def _session_call(client: httpx.AsyncClient, token: str, tool: str | None) -> Any:
    require("treg", "Treg", "mcp")
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from shipvoice.sdk.plugins.lent import own_client

    try:
        async with (
            own_client(client, headers={"Authorization": f"Bearer {token}"}) as own,
            streamable_http_client(MCP, http_client=own) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            if tool is None:
                return await session.list_tools()
            return await session.call_tool(tool, {})
    except Exception as error:
        raise McpRefused(_problem(error)) from error


def _status(error: BaseException) -> int | None:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code
    for inner in getattr(error, "exceptions", ()) or ():
        found = _status(inner)
        if found is not None:
            return found
    cause = error.__cause__ or error.__context__
    return _status(cause) if cause is not None and cause is not error else None


def _problem(error: BaseException) -> str:
    status = _status(error)
    if status in (401, 403):
        return f"Treg refused the token ({status})."
    if status is not None:
        return f"Treg answered {status}."
    return f"Treg could not be reached ({type(error).__name__})."


async def tools(client: httpx.AsyncClient, token: str) -> list[str]:
    """The names of the tools Treg's MCP server lists for the token."""
    listed = await _session_call(client, token, None)
    return [t.name for t in listed.tools]


async def balance(client: httpx.AsyncClient, token: str) -> float | None:
    """The balance in US dollars Treg's 'balance' tool reports, or None."""
    try:
        ran = await _session_call(client, token, "balance")
    except McpRefused:
        return None
    if getattr(ran, "isError", False):
        return None
    text = "\n".join(
        getattr(part, "text", "") for part in ran.content if getattr(part, "text", "")
    )
    if not text and getattr(ran, "structuredContent", None) is not None:
        text = json.dumps(ran.structuredContent)
    return balance_of(text)


def balance_of(text: str) -> float | None:
    """The balance in US dollars from the 'balance' tool's answer, or None.

    Its exact shape is not documented, so a number is looked for under a key
    that names a balance or dollars; one in millionths says so.
    """
    try:
        body: Any = json.loads(text)
    except ValueError:
        return None

    def find(node: Any) -> float | None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                name = str(key).lower()
                if isinstance(value, int | float) and not isinstance(value, bool):
                    if "micro" in name and ("balance" in name or "usd" in name):
                        return float(value) / 1_000_000
                    if "balance" in name or name in ("usd", "balance_usd"):
                        return float(value)
            for value in node.values():
                got = find(value)
                if got is not None:
                    return got
        return None

    return find(body)
