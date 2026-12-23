"""Meta Lead Ads behind ShipVoice's LeadForms capability."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import httpx

from shipvoice.plugins.meta_leads import graph
from shipvoice.sdk.plugins import (
    FormAnswer,
    FormLead,
    FormPage,
    FormQuestion,
    LeadForm,
    Session,
)


def seconds(created: str) -> int:
    """Meta's created_time ('2026-12-10T18:07:17+0000') in seconds since 1970."""
    try:
        return int(datetime.strptime(created, "%Y-%m-%dT%H:%M:%S%z").timestamp())
    except ValueError:
        return 0


# What a lead's own name, phone and email come under.
WHO = {"full_name", "first_name", "last_name", "email"}


def _is_who(key: str) -> bool:
    return key in WHO or "phone" in key.lower()


def _slug(words: str) -> str:
    return re.sub(r"[\W_]+", "_", words.casefold()).strip("_")


def _words(key: str) -> str:
    """A field name with no question to go by, as words: Meta makes it from
    the question itself, 'what_do_you_need_help_with?'."""
    said = key.replace("_", " ").strip()
    return said[:1].upper() + said[1:]


def questions_of(form: Mapping[str, Any]) -> tuple[FormQuestion, ...]:
    """What a form asks besides name, phone and email."""
    found: list[FormQuestion] = []
    for asked in form.get("questions") or []:
        if not isinstance(asked, dict) or not asked.get("key"):
            continue
        key = str(asked["key"])
        if _is_who(key):
            continue
        options = {
            str(o.get("key") or o["value"]): str(o["value"]).strip()
            for o in asked.get("options") or []
            if isinstance(o, dict) and o.get("value")
        }
        label = str(asked.get("label") or "").strip() or _words(key)
        found.append(FormQuestion(key, label, options))
    return tuple(found)


def asks_for(form: Mapping[str, Any]) -> tuple[bool | None, bool | None]:
    """Whether a form asks for a phone number, and for an email: the same
    answers lead_of reads them from. None when Meta lists no questions."""
    keys = [
        str(q["key"])
        for q in form.get("questions") or []
        if isinstance(q, dict) and q.get("key")
    ]
    if not keys:
        return None, None
    return any("phone" in k.lower() for k in keys), "email" in keys


def values_of(lead: Mapping[str, Any]) -> dict[str, list[str]]:
    """Everything answered on the form, by field name."""
    found: dict[str, list[str]] = {}
    for field in lead.get("field_data") or []:
        if not isinstance(field, dict) or not field.get("name"):
            continue
        said = [str(v).strip() for v in field.get("values") or []]
        if said := [v for v in said if v]:
            found[str(field["name"])] = said
    return found


def _choice(said: str, question: FormQuestion | None) -> str:
    """A choice in the form's words. Meta sends its key, its words, or its
    words made into a name."""
    if question is None:
        return said
    if said in question.options:
        return question.options[said]
    slug = _slug(said)
    return next((w for w in question.options.values() if _slug(w) == slug), said)


def lead_of(lead: Mapping[str, Any], questions: tuple[FormQuestion, ...]) -> FormLead:
    """A lead with its name, phone and email read from the form's answers, and
    the rest in the form's words."""
    values = values_of(lead)
    answers = {k: v[0] for k, v in values.items()}
    phone = next((v for k, v in answers.items() if "phone" in k.lower()), "")
    name = answers.get("full_name") or " ".join(
        x for x in (answers.get("first_name"), answers.get("last_name")) if x
    )
    asked = {q.key: q for q in questions}
    return FormLead(
        id=str(lead.get("id") or ""),
        created_at=seconds(str(lead.get("created_time") or "")),
        answers=answers,
        name=name or None,
        phone=phone or None,
        email=answers.get("email") or None,
        said=tuple(
            FormAnswer(
                asked[key].label if key in asked else _words(key),
                tuple(_choice(v, asked.get(key)) for v in said),
            )
            for key, said in values.items()
            if not _is_who(key)
        ),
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
        found: list[LeadForm] = []
        for f in await graph.forms(client, page.id, page.key):
            phone, email = asks_for(f)
            found.append(
                LeadForm(
                    id=str(f["id"]),
                    name=str(f.get("name") or f["id"]),
                    page=page,
                    questions=questions_of(f),
                    asks_phone=phone,
                    asks_email=email,
                )
            )
        return found

    async def leads(
        self, client: httpx.AsyncClient, s: Session, form: LeadForm, after: int
    ) -> list[FormLead]:
        return [
            lead_of(x, form.questions)
            for x in await graph.leads_after(client, form.id, s.token, after)
        ]
