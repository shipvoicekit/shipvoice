"""Instantly behind ShipVoice's Outreach capability: its accounts as
mailboxes, its campaigns with their one sequence and schedule, leads, and
its emails for the host to file on contacts.

Instantly's shapes stay here. A step's wait lives on the step before it in
Instantly ('delay', in 'delay_unit'); its days run Sunday 0 to Saturday 6,
ours Monday 0 to Sunday 6; its time zones are a fixed list (zones.py).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from html import escape
from typing import Any

import httpx

from shipvoice.plugins.instantly.api import InstantlyApi
from shipvoice.plugins.instantly.zones import GMT, instantly_zone
from shipvoice.sdk.plugins import (
    Campaign,
    Click,
    Email,
    EmailLead,
    EmailPage,
    Mailbox,
    MailboxDay,
    NewCampaign,
    OutreachRefused,
    Session,
    Step,
    Variant,
    Window,
)

# Our own line, not Instantly's: a warm-up score under it reads as still
# warming. Instantly gives the score; it names no healthy threshold.
HEALTHY_SCORE = 80
# Instantly's campaign status codes. 4 is a campaign running its subsequences;
# the codes below zero are Instantly stopping one (unhealthy accounts, bounce
# protection, suspended), shown as paused.
STATUSES = {0: "draft", 1: "active", 2: "paused", 3: "completed", 4: "active"}
# A reply ends that person's sequence; an auto-reply does not (2026-12-17).
STOP_ON_REPLY = {"stop_on_reply": True, "stop_on_auto_reply": False}
DAY = 24 * 60
# Instantly's delay units; days when a step names none.
IN_MINUTES = {"minutes": 1, "hours": 60, "days": DAY, "weeks": 7 * DAY}
# Instantly's own lead fields and the sender's, filled by Instantly itself
# (its docs, variables in emails).
OWN = frozenset(
    {
        "firstname",
        "lastname",
        "companyname",
        "email",
        "phone",
        "website",
        "personalization",
    }
)


def _problem(account: Mapping[str, Any]) -> str | None:
    said = account.get("status_message") or {}
    if isinstance(said, dict):
        for key in ("e_message", "response"):
            if isinstance(said.get(key), str) and said[key]:
                return str(said[key])
    return None


def mailbox_of(account: Mapping[str, Any]) -> Mailbox:
    """One Instantly account as a mailbox, with its warm-up state."""
    status, warm = account.get("status"), account.get("warmup_status")
    score = account.get("stat_warmup_score")
    state, problem = "healthy", None
    if isinstance(status, int) and status < 0:
        state, problem = (
            "problem",
            _problem(account)
            or ("Instantly stopped sending from it. Open it in Instantly to see why."),
        )
    elif isinstance(warm, int) and warm < 0:
        state, problem = (
            "problem",
            _problem(account) or ("Its warm-up stopped with an error in Instantly."),
        )
    elif warm == 0 or status == 2:
        state = "paused"
    elif isinstance(score, int) and score < HEALTHY_SCORE:
        state = "warming"
    limit = account.get("daily_limit")
    return Mailbox(
        address=str(account.get("email") or "").lower(),
        state=state,
        problem=problem,
        warmup_score=score if isinstance(score, int) else None,
        daily_limit=limit if isinstance(limit, int) else None,
    )


def _status(value: Any) -> str:
    return STATUSES.get(value, "paused") if isinstance(value, int) else "paused"


def steps_of(found: Mapping[str, Any]) -> tuple[Step, ...]:
    """A campaign's first sequence (Instantly uses only the first) as steps,
    each with its wait after the one before."""
    sequences = found.get("sequences") or []
    raw = (sequences[0] or {}).get("steps") or [] if sequences else []
    steps: list[Step] = []
    wait = 0
    for step in raw:
        variants = tuple(
            Variant(str(v.get("subject") or ""), str(v.get("body") or ""))
            for v in step.get("variants") or []
            if not v.get("v_disabled")
        )
        steps.append(Step(wait // DAY, variants, wait % DAY))
        unit = str(step.get("delay_unit") or "days")
        wait = int(step.get("delay") or 0) * IN_MINUTES.get(unit, DAY)
    return tuple(steps)


def sequence_of(steps: Sequence[Step]) -> list[dict[str, Any]]:
    """Steps as Instantly's one sequence: the wait shown on a step is kept as
    the delay on the step before it."""
    made: list[dict[str, Any]] = []
    for at, step in enumerate(steps):
        days, minutes = 0, 0
        if at + 1 < len(steps):
            days, minutes = steps[at + 1].wait_days, steps[at + 1].wait_minutes
        made.append(
            {
                "type": "email",
                "delay": days * DAY + minutes if minutes else days,
                "delay_unit": "minutes" if minutes else "days",
                "variants": [
                    {"subject": v.subject, "body": v.body} for v in step.variants
                ],
            }
        )
    return [{"steps": made}]


def window_of(found: Mapping[str, Any]) -> Window | None:
    """A campaign's send window, or None when it has no schedule."""
    schedules = (found.get("campaign_schedule") or {}).get("schedules") or []
    if not schedules:
        return None
    first = schedules[0] or {}
    on = first.get("days") or {}
    timing = first.get("timing") or {}
    zone = first.get("timezone")
    return Window(
        days=tuple(sorted((int(d) - 1) % 7 for d, yes in on.items() if yes)),
        start=str(timing.get("from") or "09:00"),
        end=str(timing.get("to") or "17:00"),
        time_zone=str(zone) if zone else None,
    )


def schedule_days(days: Sequence[int]) -> dict[str, bool]:
    """Our days (Monday 0 to Sunday 6) as Instantly's (Sunday 0 to Saturday 6)."""
    on = {(d + 1) % 7 for d in days if 0 <= d <= 6}
    return {str(d): d in on for d in range(7)}


def schedule_of(window: Window) -> dict[str, Any]:
    return {
        "schedules": [
            {
                "name": "Sending hours",
                "timing": {"from": window.start, "to": window.end},
                "days": schedule_days(window.days),
                "timezone": instantly_zone(window.time_zone)
                if window.time_zone
                else GMT,
            }
        ]
    }


def campaign_of(
    found: Mapping[str, Any],
    counts: Mapping[str, Any] | None = None,
    *,
    whole: bool = False,
) -> Campaign:
    """One Instantly campaign, with its counts; whole adds its steps."""
    counts = counts or {}
    replies = counts.get("reply_count_unique")
    if replies is None:
        replies = counts.get("reply_count")
    return Campaign(
        id=str(found.get("id") or ""),
        name=str(found.get("name") or ""),
        status=_status(found.get("status")),
        leads=int(counts.get("leads_count") or 0),
        sent=int(counts.get("emails_sent_count") or 0),
        replies=int(replies or 0),
        mailboxes=tuple(str(a).lower() for a in found.get("email_list") or []),
        window=window_of(found),
        steps=steps_of(found) if whole else (),
    )


# Instantly's email types: 1 a campaign step it sent, 2 a reply it received,
# 3 an email sent by hand from its inbox.
SENT_TYPES = frozenset({1, 3})


def _when(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def email_of(item: Mapping[str, Any]) -> Email:
    """One Instantly email in the contract's shape."""
    body = item.get("body") or {}
    html = body.get("html") if isinstance(body, dict) else None
    text = body.get("text") if isinstance(body, dict) else None
    created = _when(item.get("timestamp_created"))
    return Email(
        id=str(item.get("id") or ""),
        thread_id=str(item.get("thread_id") or item.get("id") or ""),
        message_id=str(item.get("message_id") or ""),
        sender=str(item.get("from_address_email") or "").strip().lower(),
        to=str(item.get("to_address_email_list") or "").replace(";", ","),
        cc=str(item.get("cc_address_email_list") or "").replace(";", ","),
        subject=str(item.get("subject") or ""),
        at=_when(item.get("timestamp_email")) or created,
        created_at=created,
        text=str(text or ""),
        html=str(html or ""),
        sent=item.get("ue_type") in SENT_TYPES,
        mailbox=str(item.get("eaccount") or "").lower(),
        automatic=bool(item.get("is_auto_reply")),
    )


def lead_of(lead: EmailLead) -> dict[str, Any]:
    made: dict[str, Any] = {"email": lead.email}
    for key, value in (
        ("first_name", lead.first_name),
        ("last_name", lead.last_name),
        ("company_name", lead.company),
        ("phone", lead.phone),
        ("website", lead.website),
    ):
        if value:
            made[key] = value
    if lead.values:
        made["custom_variables"] = dict(lead.values)
    return made


def _taken(result: Mapping[str, Any], sent: Sequence[EmailLead]) -> set[str]:
    created = result.get("created_leads")
    if isinstance(created, list):
        return {str(c.get("email") or "").lower() for c in created}
    if int(result.get("leads_uploaded") or 0) >= len(sent):
        return {lead.email.lower() for lead in sent}
    return set()


class InstantlyOutreach:
    """ShipVoice's Outreach capability, on one Instantly workspace."""

    def fills(self, name: str) -> bool:
        low = name.lower()
        return low in OWN or low.startswith(("sendingaccount", "account"))

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session:
        key = values.get("api_key") or ""
        if not key:
            raise OutreachRefused(401, "This Instantly connection has no API key.")
        return Session(token=key)

    async def mailboxes(self, client: httpx.AsyncClient, s: Session) -> list[Mailbox]:
        return [mailbox_of(a) for a in await InstantlyApi(client, s.token).accounts()]

    async def days(
        self,
        client: httpx.AsyncClient,
        s: Session,
        start: date,
        end: date,
        addresses: Sequence[str],
    ) -> list[MailboxDay]:
        rows = await InstantlyApi(client, s.token).daily(start, end, addresses)
        out: list[MailboxDay] = []
        for row in rows:
            try:
                day = date.fromisoformat(str(row.get("date") or ""))
            except ValueError:
                continue
            human = int(row.get("unique_replies") or 0) - int(
                row.get("unique_replies_automatic") or 0
            )
            out.append(
                MailboxDay(
                    address=str(row.get("email_account") or "").lower(),
                    day=day,
                    sent=int(row.get("sent") or 0),
                    replies=max(human, 0),
                )
            )
        return out

    async def _counts(self, api: InstantlyApi) -> dict[str, Mapping[str, Any]]:
        return {str(c.get("campaign_id")): c for c in await api.campaign_counts()}

    async def campaigns(self, client: httpx.AsyncClient, s: Session) -> list[Campaign]:
        api = InstantlyApi(client, s.token)
        found = await api.campaigns()
        counts = await self._counts(api)
        return [campaign_of(c, counts.get(str(c.get("id")))) for c in found]

    async def campaign(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str
    ) -> Campaign:
        api = InstantlyApi(client, s.token)
        found = await api.campaign(campaign_id)
        counts = await self._counts(api)
        return campaign_of(found, counts.get(campaign_id), whole=True)

    async def create_campaign(
        self, client: httpx.AsyncClient, s: Session, new: NewCampaign
    ) -> Campaign:
        made = await InstantlyApi(client, s.token).create_campaign(
            {
                "name": new.name,
                "campaign_schedule": schedule_of(new.window),
                "sequences": sequence_of(new.steps),
                "email_list": list(new.mailboxes),
                **STOP_ON_REPLY,
                "link_tracking": new.track_clicks,
            }
        )
        if not made.get("id"):
            raise OutreachRefused(502, "Instantly did not make the campaign.")
        return campaign_of(made, whole=True)

    async def set_steps(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        steps: Sequence[Step],
    ) -> None:
        await InstantlyApi(client, s.token).change_campaign(
            campaign_id, {"sequences": sequence_of(steps)}
        )

    async def set_mailboxes(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        addresses: Sequence[str],
    ) -> None:
        await InstantlyApi(client, s.token).change_campaign(
            campaign_id, {"email_list": list(addresses)}
        )

    async def set_window(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        window: Window,
    ) -> None:
        await InstantlyApi(client, s.token).change_campaign(
            campaign_id, {"campaign_schedule": schedule_of(window)}
        )

    async def start(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str
    ) -> None:
        api = InstantlyApi(client, s.token)
        await api.change_campaign(campaign_id, dict(STOP_ON_REPLY))
        await api.activate(campaign_id)

    async def pause(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str
    ) -> None:
        await InstantlyApi(client, s.token).pause(campaign_id)

    async def add_leads(
        self,
        client: httpx.AsyncClient,
        s: Session,
        campaign_id: str,
        leads: Sequence[EmailLead],
        *,
        once_ever: bool = False,
        skip_if_in_campaign: bool = True,
    ) -> set[str]:
        api = InstantlyApi(client, s.token)
        taken: set[str] = set()
        # Instantly takes at most 1000 leads a request.
        for start in range(0, len(leads), 1000):
            batch = list(leads[start : start + 1000])
            result = await api.add_leads(
                campaign_id,
                [lead_of(lead) for lead in batch],
                skip_if_in_campaign=skip_if_in_campaign,
                skip_if_in_workspace=once_ever,
            )
            taken |= _taken(result, batch)
        return taken

    async def remove_lead(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str, email: str
    ) -> None:
        api = InstantlyApi(client, s.token)
        for lead in await api.leads(campaign_id, email):
            # Its own answer is checked: a filter it ignored must not take
            # out somebody else.
            if str(lead.get("email") or "").lower() == email.lower():
                await api.remove_lead(str(lead["id"]))

    async def clicks(
        self, client: httpx.AsyncClient, s: Session, campaign_id: str
    ) -> list[Click]:
        out: list[Click] = []
        for lead in await InstantlyApi(client, s.token).leads(campaign_id):
            count = int(lead.get("email_click_count") or 0)
            at = lead.get("timestamp_last_click")
            if count and at:
                out.append(Click(str(lead.get("email") or "").lower(), count, str(at)))
        return out

    async def emails(
        self,
        client: httpx.AsyncClient,
        s: Session,
        since: datetime,
        after: str | None,
        most: int,
    ) -> EmailPage:
        stamp = since.astimezone(UTC).isoformat().replace("+00:00", "Z")
        page = await InstantlyApi(client, s.token).emails(stamp, after, most)
        items = [i for i in page.get("items") or [] if i.get("id")]
        more = page.get("next_starting_after")
        return EmailPage(
            tuple(email_of(i) for i in items),
            str(more) if more and items else None,
        )

    async def email(
        self, client: httpx.AsyncClient, s: Session, email_id: str
    ) -> Email | None:
        found = await InstantlyApi(client, s.token).email(email_id)
        return email_of(found) if found else None

    async def reply(
        self,
        client: httpx.AsyncClient,
        s: Session,
        email_id: str,
        *,
        mailbox: str,
        subject: str,
        text: str,
        html: str = "",
        cc: Sequence[str] = (),
    ) -> Email:
        body: dict[str, Any] = {
            "reply_to_uuid": email_id,
            "eaccount": mailbox,
            "subject": subject,
            # Instantly keeps a line break only in HTML.
            "body": {
                "text": text,
                "html": html or "<br/>".join(escape(text).splitlines()),
            },
        }
        if cc:
            body["cc_address_email_list"] = ",".join(cc)
        sent = email_of(await InstantlyApi(client, s.token).reply(body))
        # Instantly may leave out who sent it, and that it was sent.
        return replace(sent, sent=True, sender=sent.sender or mailbox.lower())
