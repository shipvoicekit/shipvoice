"""Treg behind ShipVoice's Market capability: its catalog, its balance, one
tool called under a cap, and its routed tools for the common uses.

Treg's routed tools each pick the best of several providers and answer
{output, raw, _treg}, passing on that provider's own field names, so each
is read here by its common names. A miss is a 200 whose key field is empty.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from shipvoice.integrations.treg import catalog, relay
from shipvoice.sdk.integrations import (
    COMPANY,
    PEOPLE,
    PERSON,
    SIMILAR_COMPANIES,
    WORK_EMAIL,
    X_PROFILE,
    MarketTool,
    Paid,
    Session,
)

# Treg's routed tools for each common use (its public catalog, 2026-12-06).
USES: dict[str, str] = {
    X_PROFILE: "treg.x.user.profile",
    COMPANY: "treg.companies.enrich",
    PEOPLE: "treg.people.search",
    PERSON: "treg.people.enrich",
    SIMILAR_COMPANIES: "treg.companies.similar",
    WORK_EMAIL: "treg.people.email.find",
}


def _first(record: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        value = record.get(name)
        if value not in (None, "", [], {}):
            return value
    return None


def _plain(found: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in found.items() if v not in (None, "")}


def person_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """One person a provider gave, in the contract's plain fields."""
    name = _first(row, "full_name", "name")
    if not name:
        name = " ".join(
            str(p) for p in (row.get("first_name"), row.get("last_name")) if p
        )
    company = _first(row, "company_name", "company", "organization", "employer")
    domain = _first(row, "company_domain", "employer_domain", "domain")
    if isinstance(company, Mapping):
        domain = domain or _first(company, "domain", "website_url", "website", "url")
        company = _first(company, "name", "company_name")
    location = _first(row, "location", "city", "country")
    if isinstance(location, Mapping):
        location = ", ".join(
            str(v) for v in (location.get("city"), location.get("country")) if v
        )
    return _plain(
        {
            "name": str(name or ""),
            "title": _first(row, "title", "job_title", "headline"),
            "company": company,
            "company_domain": domain,
            "location": location,
            "linkedin_url": _first(
                row, "linkedin_url", "linkedin", "profile_url", "linkedin_profile"
            ),
            "email": _first(row, "email", "work_email"),
            "website": _first(
                row,
                "company_website",
                "website",
                "website_url",
                "organization_website",
            ),
            "seniority": _first(row, "seniority"),
            "source_url": _first(row, "email_source", "email_source_url", "source_url"),
        }
    )


def read(use: str, output: Any) -> Any:
    """A routed tool's output in the use's plain fields; None for a miss."""
    found = output if isinstance(output, Mapping) else {}
    if use == X_PROFILE:
        if found.get("username") in (None, ""):
            return None
        return _plain(
            {
                "name": _first(found, "name", "display_name"),
                "bio": _first(found, "description", "bio"),
                "url": _first(found, "url", "website", "expanded_url"),
                "location": _first(found, "location"),
                "followers": _first(found, "followers_count", "followers"),
            }
        )
    if use == COMPANY:
        if found.get("name") in (None, "") and not found.get("company_name"):
            return None
        return _plain(
            {
                "name": _first(found, "name", "company_name"),
                "industry": _first(found, "industry"),
                "employees": _first(
                    found, "employee_count", "employees", "size", "headcount"
                ),
                "description": _first(found, "description", "short_description"),
            }
        )
    if use == PEOPLE:
        rows = found.get("people")
        return [person_of(r) for r in rows or [] if isinstance(r, Mapping)]
    if use == PERSON:
        person = person_of(found)
        return person if person.get("title") or person.get("company") else None
    if use == SIMILAR_COMPANIES:
        out: list[dict[str, Any]] = []
        for row in found.get("companies") or []:
            if isinstance(row, Mapping):
                out.append(
                    _plain(
                        {
                            "name": _first(row, "name", "company_name"),
                            "domain": _first(
                                row, "domain", "website", "company_domain", "url"
                            ),
                        }
                    )
                )
        return out
    if use == WORK_EMAIL:
        email = _first(found, "email", "work_email")
        return {"email": str(email)} if email else None
    return output


class TregMarket:
    """ShipVoice's Market capability, on one Treg team."""

    uses: Mapping[str, str] = USES

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        return Session(token=values.get("token") or "")

    async def catalog(self, client: httpx.AsyncClient) -> list[MarketTool]:
        return await catalog.read(client)

    async def balance(self, client: httpx.AsyncClient, s: Session) -> float | None:
        return await relay.balance(client, s.token) if s.token else None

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
        if not s.token:
            return Paid(False, note="This Treg connection has no team token.")
        return await relay.call(
            client, s.token, tool, given, max_usd=max_usd, label=label
        )

    def read(self, use: str, output: Any) -> Any:
        return read(use, output)
