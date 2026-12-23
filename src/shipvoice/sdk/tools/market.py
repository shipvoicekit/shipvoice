"""Paid lookups during a call, for every marketplace of paid APIs (Treg
first): one tool per common use the builder allows, named <id>_<use>, such as
<id>_company for a company by its website.

Spending is the builder's choice, made twice and both required:

- 'max_usd_per_call' (SHIPVOICE_<ID>_MAX_USD_PER_CALL): the most one call may
  spend, in US dollars. Each lookup goes out capped at what is left, and the
  market refuses one that would cost more.
- 'uses' (SHIPVOICE_<ID>_USES): the common uses allowed, comma separated,
  from company, person, people, work_email, similar_companies and x_profile.

Without both there are no tools, and the log says what is missing. The model
never names a tool of the market's own. Build the tools once per call.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.plugins.market import (
    COMPANY,
    PEOPLE,
    PERSON,
    SIMILAR_COMPANIES,
    WORK_EMAIL,
    X_PROFILE,
    Market,
)
from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.booking import _schema, _string, _text

logger = logging.getLogger("shipvoice.tools.market")

LOOKUPS_PER_CALL = 5
PEOPLE_SAID = 3
COULD_NOT = "The lookup could not be made. Carry on without it."
NOTHING = "Nothing was found. Carry on without it."
# The note a market gives a lookup that was answered and found nothing.
MISS = "Nothing found."

# What the model gives for each use, the fields the market is given, and
# what the tool does, in the tool's words.
_ASKS: dict[str, tuple[str, dict[str, str], tuple[str, ...], str]] = {
    COMPANY: (
        "Look up a company by its website: its name, industry, size and what it does.",
        {"domain": "The company's website, such as example.com."},
        ("domain",),
        "Ask for the company's website first.",
    ),
    PERSON: (
        "Look up a person by their LinkedIn profile: their title and company.",
        {"linkedin_url": "The person's LinkedIn profile address."},
        ("linkedin_url",),
        "Ask for their LinkedIn profile address first.",
    ),
    PEOPLE: (
        "Find people by name, title or company: their title, company and where"
        " they are.",
        {
            "full_name": "The person's full name.",
            "title": "A job title, such as office manager.",
            "company_domain": "Their company's website, such as example.com.",
            "location": "A city or country.",
        },
        (),
        "Say a name, a title or a company website to look for.",
    ),
    WORK_EMAIL: (
        "Find a person's work email address from their LinkedIn profile.",
        {"linkedin_url": "The person's LinkedIn profile address."},
        ("linkedin_url",),
        "Ask for their LinkedIn profile address first.",
    ),
    SIMILAR_COMPANIES: (
        "Find companies like one, by its website.",
        {"domain": "The company's website, such as example.com."},
        ("domain",),
        "Ask for the company's website first.",
    ),
    X_PROFILE: (
        "Look up a profile on X by its username: name, bio and followers.",
        {"username": "The X username, without the @."},
        ("username",),
        "Ask for the X username first.",
    ),
}


def _said(found: Any) -> str:
    """A use's plain answer as lines the agent reads."""
    if isinstance(found, Mapping):
        return "; ".join(f"{k}: {v}" for k, v in found.items() if v not in (None, ""))
    if isinstance(found, list):
        rows = [_said(row) for row in found[:PEOPLE_SAID] if row]
        more = (
            " There are more; ask the caller to narrow it."
            if len(found) > PEOPLE_SAID
            else ""
        )
        return "\n".join(rows) + more
    return str(found)


def _cap(connection: Connection) -> float | None:
    try:
        cap = float(connection.setting("max_usd_per_call"))
    except ValueError:
        return None
    return cap if math.isfinite(cap) and cap > 0 else None


def market_tools(market: Market, connection: Connection) -> list[AgentTool]:
    """One tool per allowed use the market serves, under the call's cap."""
    plugin_id = connection.plugin.id
    prefix = f"SHIPVOICE_{plugin_id}_".upper()
    cap = _cap(connection)
    asked = [u.lower() for u in connection.settings("uses")]
    missing = []
    if cap is None:
        missing.append(
            f"{prefix}MAX_USD_PER_CALL (the most one call may spend, in US dollars)"
        )
    if not asked:
        missing.append(f"{prefix}USES (the lookups allowed, such as company,person)")
    if missing:
        logger.warning("%s gives no tools: set %s.", plugin_id, " and ".join(missing))
        return []
    assert cap is not None
    served = [u for u in asked if u in _ASKS and u in market.uses]
    for use in asked:
        if use not in served:
            logger.warning("%s cannot look up %r; it is left out.", plugin_id, use)
    if not served:
        return []
    spent = 0.0
    lookups = 0
    # Tools can run side by side: one lookup at a time reads and spends the
    # budget, so two together cannot go over the cap.
    budget = asyncio.Lock()

    def lookup(use: str) -> Any:
        does, fields, required, ask = _ASKS[use]

        async def run(args: Mapping[str, Any], call: Call) -> str:
            nonlocal spent, lookups
            given: dict[str, Any] = {
                name: value for name in fields if (value := _text(args, name))
            }
            if not given or any(name not in given for name in required):
                return ask
            if use == PEOPLE:
                given["limit"] = PEOPLE_SAID
            async with budget:
                left = round(cap - spent, 6)
                if left <= 0:
                    return (
                        "This call has spent all it may on lookups. Carry on"
                        " without one."
                    )
                if lookups >= LOOKUPS_PER_CALL:
                    return (
                        "This call has made all the lookups it may. Carry on"
                        " without one."
                    )
                lookups += 1
                try:
                    client = connection.http()
                    session = await market.open(client, connection.values)
                    paid = await market.call(
                        client,
                        session,
                        market.uses[use],
                        given,
                        max_usd=left,
                        label=f"{plugin_id}_{use}",
                    )
                except Exception:
                    # The request may have reached the market and been charged:
                    # an unknown charge counts as all that was left.
                    spent = cap
                    logger.exception("[%s_%s] not looked up", plugin_id, use)
                    return COULD_NOT
                if not paid.found and paid.note != MISS and paid.cost_usd <= 0:
                    # A failure with no charge named: the market may not have
                    # said what it took, so it too counts as all that was left.
                    # A plain miss is an answer, and costs what it says.
                    spent = cap
                else:
                    spent += max(paid.cost_usd, 0.0)
            if not paid.found:
                if paid.note and paid.note != MISS:
                    logger.warning("[%s_%s] %s", plugin_id, use, paid.note)
                    return COULD_NOT
                return NOTHING
            found = market.read(use, paid.output)
            if not found:
                return NOTHING
            return _said(found)

        return AgentTool(
            f"{plugin_id}_{use}",
            does,
            _schema({n: _string(d) for n, d in fields.items()}, required),
            run,
        )

    return [lookup(use) for use in served]
