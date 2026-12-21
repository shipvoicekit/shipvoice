"""An integration offers lead forms: an object with the LeadForms methods,
on Integration.lead_forms."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.integrations import (
    FormLead,
    FormPage,
    Integration,
    LeadForm,
    LeadForms,
    Outcome,
    Session,
)


class Fake:
    async def open(self, client: Any, values: Mapping[str, str]) -> Session:
        return Session(token=values["token"])

    async def pages(self, client: Any, s: Session) -> list[FormPage]:
        return [FormPage("p1", "Clinic", key="page-token")]

    async def forms(self, client: Any, s: Session, page: FormPage) -> list[LeadForm]:
        return [LeadForm("f1", "Book a visit", page)]

    async def leads(
        self, client: Any, s: Session, form: LeadForm, after: int
    ) -> list[FormLead]:
        return [FormLead("l1", after + 1, {"email": "a@x.io"}, email="a@x.io")]


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_an_object_with_the_lead_form_methods_is_lead_forms_on_its_integration():
    fake = Fake()
    assert isinstance(fake, LeadForms)
    made = Integration(id="forms", name="Forms", test=_ok, lead_forms=fake)
    assert made.lead_forms is fake
    assert Integration(id="forms", name="Forms", test=_ok).lead_forms is None


def test_a_page_key_is_never_shown():
    assert "page-token" not in repr(FormPage("p1", "Clinic", key="page-token"))
