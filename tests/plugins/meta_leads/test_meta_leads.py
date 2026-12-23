"""Meta Lead Ads through ShipVoice's LeadForms capability, against the Graph
API stood in for at the network. The stand-in keeps the rules the smoke test
of 2026-12-10 found on the real API: a Page's lead forms are listed only with
the Page token, and a form's leads are read with the system user token."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx

from shipvoice.plugins.meta_leads import LEAD_FORMS, plugin
from shipvoice.plugins.meta_leads import test as check_token
from shipvoice.sdk.plugins import FormsRefused, LeadForms
from shipvoice.sdk.plugins.testing import load_integration

SYSTEM = "EAAsystem-token"
PAGE_TOKEN = "EAApage-token"
PAGE = "735754476283282"
FORM = "1840761530595931"


def _when(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%S+0000")


def _error(code: int, message: str) -> httpx.Response:
    return httpx.Response(400, json={"error": {"message": message, "code": code}})


class Meta:
    def __init__(self) -> None:
        self.tasks = ["ADVERTISE", "MANAGE_LEADS"]
        self.leads: list[dict[str, Any]] = []
        self.questions: list[dict[str, Any]] = []

    def lead(self, lead_id: str, at: int, **answers: str) -> None:
        self.leads.append(
            {
                "id": lead_id,
                "created_time": _when(at),
                "field_data": [{"name": k, "values": [v]} for k, v in answers.items()],
            }
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        token = request.url.params.get("access_token")
        path = request.url.path.removeprefix("/v24.0/")
        if token not in (SYSTEM, PAGE_TOKEN):
            return _error(190, "Invalid OAuth access token.")
        if path == "me/accounts":
            page = {
                "id": PAGE,
                "name": "Acme Law",
                "tasks": self.tasks,
                "access_token": PAGE_TOKEN,
            }
            return httpx.Response(200, json={"data": [page]})
        if path == f"{PAGE}/leadgen_forms":
            if token != PAGE_TOKEN:
                return _error(
                    190, "This method must be called with a Page Access Token"
                )
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": FORM,
                            "name": "Consult",
                            "status": "ACTIVE",
                            "questions": self.questions,
                        },
                        {"id": "old", "name": "Old", "status": "ARCHIVED"},
                    ]
                },
            )
        if path == f"{FORM}/leads":
            if token != SYSTEM:
                return _error(190, "Leads are read with the system user token.")
            (rule,) = json.loads(request.url.params["filtering"])
            after = int(rule["value"])
            found = [
                x
                for x in self.leads
                if datetime.strptime(
                    x["created_time"], "%Y-%m-%dT%H:%M:%S%z"
                ).timestamp()
                > after
            ]
            return httpx.Response(200, json={"data": found})
        return _error(100, f"Unknown path {path}")


def _run(meta: Meta, body: Any) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(meta)) as client:
            return await body(client)

    return asyncio.run(go())


def test_the_plugin_loads_and_offers_lead_forms() -> None:
    assert load_integration("meta_leads") is plugin
    assert isinstance(plugin.lead_forms, LeadForms)
    assert [f.name for f in plugin.fields] == ["access_token", "page"]


def test_a_lead_after_the_cursor_comes_with_its_name_phone_and_email() -> None:
    meta = Meta()
    meta.lead(
        "l1", 1_000, full_name="Ana Diaz", phone_number="+15145550100", email="ana@x.io"
    )
    meta.lead("l0", 500, full_name="Too old")

    async def body(client: httpx.AsyncClient) -> Any:
        s = await LEAD_FORMS.open(client, {"access_token": SYSTEM})
        (page,) = await LEAD_FORMS.pages(client, s)
        forms = await LEAD_FORMS.forms(client, s, page)
        return page, forms, await LEAD_FORMS.leads(client, s, forms[0], 999)

    page, forms, leads = _run(meta, body)
    assert (page.id, page.name) == (PAGE, "Acme Law")
    assert [(f.id, f.name) for f in forms] == [(FORM, "Consult")]
    (lead,) = leads
    assert (lead.id, lead.created_at) == ("l1", 1_000)
    assert (lead.name, lead.phone, lead.email) == (
        "Ana Diaz",
        "+15145550100",
        "ana@x.io",
    )


def test_a_first_and_last_name_make_the_name_when_there_is_no_full_name() -> None:
    meta = Meta()
    meta.lead("l2", 2_000, first_name="Bo", last_name="Li", work_phone="+15145550101")

    async def body(client: httpx.AsyncClient) -> Any:
        s = await LEAD_FORMS.open(client, {"access_token": SYSTEM})
        (page,) = await LEAD_FORMS.pages(client, s)
        (form,) = await LEAD_FORMS.forms(client, s, page)
        return await LEAD_FORMS.leads(client, s, form, 0)

    (lead,) = _run(meta, body)
    assert (lead.name, lead.phone, lead.email) == ("Bo Li", "+15145550101", None)


def test_a_page_named_by_the_client_narrows_the_pages() -> None:
    async def body(client: httpx.AsyncClient) -> Any:
        named = await LEAD_FORMS.open(
            client, {"access_token": SYSTEM, "page": "acme law"}
        )
        other = await LEAD_FORMS.open(client, {"access_token": SYSTEM, "page": "Other"})
        return await LEAD_FORMS.pages(client, named), await LEAD_FORMS.pages(
            client, other
        )

    named, other = _run(Meta(), body)
    assert [p.id for p in named] == [PAGE]
    assert other == []


def test_the_token_test_names_the_pages_it_reads_leads_on() -> None:
    outcome = _run(Meta(), lambda c: check_token(c, {"access_token": SYSTEM}))
    assert (
        outcome.ok
        and outcome.message == "Reads leads on Acme Law."
        and outcome.detail == "1 Page"
    )


def test_a_token_without_leads_access_is_refused_in_plain_words() -> None:
    meta = Meta()
    meta.tasks = ["ADVERTISE"]
    outcome = _run(meta, lambda c: check_token(c, {"access_token": SYSTEM}))
    assert not outcome.ok and "cannot read leads on any Page" in outcome.message


def test_a_token_meta_refuses_is_refused_with_meta_s_words() -> None:
    outcome = _run(Meta(), lambda c: check_token(c, {"access_token": "bad"}))
    assert not outcome.ok and "Invalid OAuth access token" in outcome.message

    async def body(client: httpx.AsyncClient) -> Any:
        s = await LEAD_FORMS.open(client, {"access_token": "bad"})
        try:
            await LEAD_FORMS.pages(client, s)
        except FormsRefused as refused:
            return str(refused)
        return None

    assert _run(Meta(), body) == "Invalid OAuth access token."


def _said(meta: Meta) -> Any:
    async def body(client: httpx.AsyncClient) -> Any:
        s = await LEAD_FORMS.open(client, {"access_token": SYSTEM})
        (page,) = await LEAD_FORMS.pages(client, s)
        (form,) = await LEAD_FORMS.forms(client, s, page)
        return form, await LEAD_FORMS.leads(client, s, form, 0)

    return _run(meta, body)


def test_every_other_answer_comes_in_the_words_the_form_used() -> None:
    meta = Meta()
    meta.questions = [
        {"key": "full_name", "label": "Full name", "type": "FULL_NAME"},
        {"key": "phone_number", "label": "Phone number", "type": "PHONE"},
        {
            "key": "what_do_you_need?",
            "label": "What do you need?",
            "type": "CUSTOM",
            "options": [
                {"key": "k1", "value": "Whitening / Bleaching"},
                {"key": "k2", "value": "An implant"},
            ],
        },
        {"key": "city", "label": "City", "type": "CITY"},
    ]
    # Meta may send a choice as its key, its words or its words as a name.
    for lead_id, choice in (
        ("a", "k1"),
        ("b", "Whitening / Bleaching"),
        ("c", "whitening_/_bleaching"),
    ):
        answers = {"what_do_you_need?": choice, "city": "Ottawa"}
        meta.lead(lead_id, 1_000, full_name="Ana Diaz", **answers)

    form, leads = _said(meta)
    assert [q.label for q in form.questions] == ["What do you need?", "City"]
    assert list(form.questions[0].options.values()) == [
        "Whitening / Bleaching",
        "An implant",
    ]
    for lead in leads:
        assert [(a.question, a.answers) for a in lead.said] == [
            ("What do you need?", ("Whitening / Bleaching",)),
            ("City", ("Ottawa",)),
        ]


def test_several_choices_are_all_kept_and_an_unknown_question_reads_as_words() -> None:
    meta = Meta()
    meta.leads.append(
        {
            "id": "a",
            "created_time": _when(1_000),
            "field_data": [{"name": "which_days_suit_you?", "values": ["Mon", "Tue"]}],
        }
    )
    _, (lead,) = _said(meta)
    ((question, answers),) = [(a.question, a.answers) for a in lead.said]
    assert (question, answers) == ("Which days suit you?", ("Mon", "Tue"))


def test_a_form_says_whether_it_asks_for_a_phone_number_or_an_email() -> None:
    meta = Meta()

    def asked(*keys: str) -> tuple[bool | None, bool | None]:
        meta.questions = [{"key": k, "label": k} for k in keys]
        form, _ = _said(meta)
        return form.asks_phone, form.asks_email

    assert asked("full_name", "phone_number") == (True, False)
    assert asked("full_name", "email") == (False, True)
    assert asked("full_name", "city") == (False, False)
    # Meta listed no questions, so nothing is known.
    assert asked() == (None, None)
