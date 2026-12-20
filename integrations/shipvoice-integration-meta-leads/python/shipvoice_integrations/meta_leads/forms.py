"""Meta Lead Ads behind ShipVoice's LeadForms capability."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

import httpx
from shipvoice_integrations.meta_leads import graph
from shipvoice_sdk.integrations import FormLead, FormPage, LeadForm, Session


def seconds(created: str) -> int:
    """Meta's created_time ('2026-12-10T18:07:17+0000') in seconds since 1970."""
    try:
        return int(datetime.strptime(created, "%Y-%m-%dT%H:%M:%S%z").timestamp())
    except ValueError:
        return 0


def answers_of(lead: Mapping[str, Any]) -> dict[str, str]:
    """The answers on the form, by field name, first value of each."""
    found: dict[str, str] = {}
    for field in lead.get("field_data") or []:
        if not isinstance(field, dict):
            continue
        values = field.get("values") or []
        if field.get("name") and values:
            found[str(field["name"])] = str(values[0]).strip()
    return found


def lead_of(lead: Mapping[str, Any]) -> FormLead:
    """A lead with its name, phone and email read from the form's answers."""
    answers = answers_of(lead)
    phone = next((v for k, v in answers.items() if "phone" in k.lower() and v), "")
    name = answers.get("full_name") or " ".join(
        x for x in (answers.get("first_name"), answers.get("last_name")) if x
    )
    return FormLead(
        id=str(lead.get("id") or ""),
        created_at=seconds(str(lead.get("created_time") or "")),
        answers=answers,
        name=name or None,
        phone=phone or None,
        email=answers.get("email") or None,
    )


class MetaLeadForms:
    """The Pages a system user token reads leads on, their forms, their leads."""

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        return Session(
            token=values.get("access_token") or "",
            extra={"page": (values.get("page") or "").strip()},
        )

    async def pages(self, client: httpx.AsyncClient, s: Session) -> list[FormPage]:
        """Those the token reads leads on, narrowed to the one the client
        named, by id or name, when they named one."""
        found = [p for p in await graph.pages(client, s.token) if graph.reads_leads(p)]
        wanted = s.extra.get("page", "").casefold()
        if wanted:
            found = [
                p
                for p in found
                if wanted in (str(p.get("id")), str(p.get("name") or "").casefold())
            ]
        return [
            FormPage(
                id=str(p["id"]),
                name=str(p.get("name") or p["id"]),
                key=str(p.get("access_token") or ""),
            )
            for p in found
        ]

    async def forms(
        self, client: httpx.AsyncClient, s: Session, page: FormPage
    ) -> list[LeadForm]:
        return [
            LeadForm(id=str(f["id"]), name=str(f.get("name") or f["id"]), page=page)
            for f in await graph.forms(client, page.id, page.key)
        ]

    async def leads(
        self, client: httpx.AsyncClient, s: Session, form: LeadForm, after: int
    ) -> list[FormLead]:
        return [
            lead_of(x) for x in await graph.leads_after(client, form.id, s.token, after)
        ]
