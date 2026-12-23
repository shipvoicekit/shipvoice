"""An integration offers outreach: an object with the Outreach methods, on
Integration.outreach, the way a CRM sits on Integration.crm."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from shipvoice.sdk.plugins import (
    Campaign,
    Click,
    Email,
    EmailLead,
    EmailPage,
    Integration,
    Mailbox,
    MailboxDay,
    NewCampaign,
    Outcome,
    Outreach,
    Session,
    Step,
    Window,
)


class Fake:
    def fills(self, name: str) -> bool:
        return name.lower() == "firstname"

    async def open(self, client: Any, values: Any) -> Session:
        return Session(token=values["api_key"])

    async def mailboxes(self, client: Any, s: Session) -> list[Mailbox]:
        return [Mailbox("a@x.io")]

    async def days(
        self, client: Any, s: Session, start: date, end: date, addresses: Sequence[str]
    ) -> list[MailboxDay]:
        return []

    async def campaigns(self, client: Any, s: Session) -> list[Campaign]:
        return []

    async def campaign(self, client: Any, s: Session, campaign_id: str) -> Campaign:
        return Campaign(campaign_id, "One")

    async def create_campaign(
        self, client: Any, s: Session, new: NewCampaign
    ) -> Campaign:
        return Campaign("c1", new.name)

    async def set_steps(
        self, client: Any, s: Session, campaign_id: str, steps: Sequence[Step]
    ) -> None:
        return None

    async def set_mailboxes(
        self, client: Any, s: Session, campaign_id: str, addresses: Sequence[str]
    ) -> None:
        return None

    async def set_window(
        self, client: Any, s: Session, campaign_id: str, window: Window
    ) -> None:
        return None

    async def start(self, client: Any, s: Session, campaign_id: str) -> None:
        return None

    async def pause(self, client: Any, s: Session, campaign_id: str) -> None:
        return None

    async def add_leads(
        self,
        client: Any,
        s: Session,
        campaign_id: str,
        leads: Sequence[EmailLead],
        *,
        once_ever: bool = False,
        skip_if_in_campaign: bool = True,
    ) -> set[str]:
        return {lead.email.lower() for lead in leads}

    async def remove_lead(
        self, client: Any, s: Session, campaign_id: str, email: str
    ) -> None:
        return None

    async def clicks(self, client: Any, s: Session, campaign_id: str) -> list[Click]:
        return []

    async def emails(
        self, client: Any, s: Session, since: datetime, after: str | None, most: int
    ) -> EmailPage:
        return EmailPage((Email("e1", "t1", "<m@x.io>", "a@x.io"),))

    async def email(self, client: Any, s: Session, email_id: str) -> Email | None:
        return None

    async def reply(
        self,
        client: Any,
        s: Session,
        email_id: str,
        *,
        mailbox: str,
        subject: str,
        text: str,
        html: str = "",
        cc: Sequence[str] = (),
    ) -> Email:
        return Email("e2", "t1", "<m2@x.io>", mailbox, sent=True)


async def _ok(ctx: Any) -> Outcome:
    return Outcome(ok=True, message="ok")


def test_an_object_with_the_outreach_methods_is_outreach_on_its_integration():
    fake = Fake()
    made = Integration(id="mailer", name="Mailer", test=_ok, outreach=fake)
    assert isinstance(fake, Outreach)
    assert made.outreach is fake
    assert Integration(id="other", name="Other", test=_ok).outreach is None
