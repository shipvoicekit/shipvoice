"""The routes Instantly's own console page calls. Each needs only the
workspace's API key, so the page works in ShipVoice Pro and on its own
(shipvoice.sdk.integrations.serve). Mailboxes are named by their address."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from shipvoice.integrations.instantly.outreach import InstantlyOutreach
from shipvoice.sdk.integrations import (
    Campaign,
    EmailLead,
    NewCampaign,
    OutreachRefused,
    OutreachUnreachable,
    Route,
    RouteRefused,
    Step,
    Variant,
    Window,
)
from shipvoice.sdk.integrations.contract import Context, RouteRequest

OUTREACH = InstantlyOutreach()
# The most leads one request adds.
MOST_LEADS = 1000


class Refused(RouteRefused):
    """What the page sent cannot be used: a 422 with the reason."""

    def __init__(self, message: str) -> None:
        super().__init__(422, message)


Handler = Callable[[Context, RouteRequest], Awaitable[Any]]


def _answering(handle: Handler) -> Handler:
    """Instantly's refusals in its own words, with a status the page can show."""

    async def run(ctx: Context, request: RouteRequest) -> Any:
        try:
            return await handle(ctx, request)
        except OutreachUnreachable as error:
            raise RouteRefused(502, "Could not reach Instantly. Try again.") from error
        except OutreachRefused as error:
            status = error.status if 400 <= error.status < 500 else 502
            raise RouteRefused(
                status, error.message or "Instantly refused that."
            ) from error

    return run


def _body(request: RouteRequest) -> Mapping[str, Any]:
    if not isinstance(request.body, Mapping):
        raise Refused("Send a JSON object.")
    return request.body


def _text(body: Mapping[str, Any], name: str) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not value.strip():
        raise Refused(f"'{name}' is needed.")
    return value.strip()


def _addresses(body: Mapping[str, Any]) -> tuple[str, ...]:
    value = body.get("mailboxes")
    if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
        raise Refused("'mailboxes' is a list of addresses.")
    return tuple(a.strip().lower() for a in value if a.strip())


def _steps(body: Mapping[str, Any]) -> tuple[Step, ...]:
    value = body.get("steps")
    if not isinstance(value, list) or not value:
        raise Refused("'steps' needs at least one step.")
    steps = []
    for step in value:
        variants = step.get("variants") if isinstance(step, Mapping) else None
        if not isinstance(variants, list) or not variants:
            raise Refused("Each step needs at least one email.")
        steps.append(
            Step(
                wait_days=max(int(step.get("wait_days") or 0), 0),
                variants=tuple(
                    Variant(
                        subject=str(v.get("subject") or ""),
                        body=str(v.get("body") or ""),
                    )
                    for v in variants
                ),
            )
        )
    return tuple(steps)


def _row(c: Campaign) -> dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "status": c.status,
        "leads": c.leads,
        "sent": c.sent,
        "replies": c.replies,
    }


def _whole(c: Campaign) -> dict[str, Any]:
    window = c.window or Window()
    return {
        **_row(c),
        "mailbox_ids": list(c.mailboxes),
        "days": list(window.days),
        "from": window.start,
        "to": window.end,
        "steps": [
            {
                "wait_days": s.wait_days,
                "variants": [
                    {"subject": v.subject, "body": v.body} for v in s.variants
                ],
            }
            for s in c.steps
        ],
    }


async def mailboxes(ctx: Context, request: RouteRequest) -> Any:
    """Each sending mailbox, with today's sends and the last week's replies."""
    s = await OUTREACH.open(ctx.http, ctx.values)
    boxes = await OUTREACH.mailboxes(ctx.http, s)
    campaigns = await OUTREACH.campaigns(ctx.http, s)
    today = datetime.now(UTC).date()
    days = await OUTREACH.days(
        ctx.http, s, today - timedelta(days=6), today, [b.address for b in boxes]
    )
    out = []
    for box in boxes:
        mine = [d for d in days if d.address == box.address.lower()]
        out.append(
            {
                "id": box.address,
                "address": box.address,
                "warmup": box.state,
                "warmup_score": box.warmup_score,
                "daily_limit": box.daily_limit,
                "sent_today": sum(d.sent for d in mine if d.day == today),
                "replies_7d": sum(d.replies for d in mine),
                "campaigns": sum(
                    1
                    for c in campaigns
                    if c.status == "active" and box.address.lower() in c.mailboxes
                ),
                "problem": box.problem,
            }
        )
    return out


async def campaigns(ctx: Context, request: RouteRequest) -> Any:
    s = await OUTREACH.open(ctx.http, ctx.values)
    return [_row(c) for c in await OUTREACH.campaigns(ctx.http, s)]


async def campaign(ctx: Context, request: RouteRequest) -> Any:
    campaign_id = request.query.get("id", "").strip()
    if not campaign_id:
        raise Refused("'id' is needed.")
    s = await OUTREACH.open(ctx.http, ctx.values)
    return _whole(await OUTREACH.campaign(ctx.http, s, campaign_id))


async def create(ctx: Context, request: RouteRequest) -> Any:
    """A new campaign, saved in Instantly as a draft. It sends nothing."""
    body = _body(request)
    days = body.get("days")
    window = Window(
        days=tuple(int(d) for d in days)
        if isinstance(days, list) and days
        else Window().days,
        start=str(body.get("from") or "09:00"),
        end=str(body.get("to") or "17:00"),
        time_zone=str(body["time_zone"]) if body.get("time_zone") else None,
    )
    s = await OUTREACH.open(ctx.http, ctx.values)
    made = await OUTREACH.create_campaign(
        ctx.http,
        s,
        NewCampaign(
            name=_text(body, "name"),
            mailboxes=_addresses(body),
            window=window,
            steps=_steps(body),
        ),
    )
    return _row(made)


async def _changed(ctx: Context, campaign_id: str) -> Any:
    s = await OUTREACH.open(ctx.http, ctx.values)
    return _whole(await OUTREACH.campaign(ctx.http, s, campaign_id))


async def steps(ctx: Context, request: RouteRequest) -> Any:
    """Replace a campaign's steps. It starts nothing."""
    body = _body(request)
    campaign_id = _text(body, "id")
    s = await OUTREACH.open(ctx.http, ctx.values)
    await OUTREACH.set_steps(ctx.http, s, campaign_id, _steps(body))
    return await _changed(ctx, campaign_id)


async def pick_mailboxes(ctx: Context, request: RouteRequest) -> Any:
    """Which mailboxes a campaign sends from. It starts nothing."""
    body = _body(request)
    campaign_id = _text(body, "id")
    s = await OUTREACH.open(ctx.http, ctx.values)
    await OUTREACH.set_mailboxes(ctx.http, s, campaign_id, _addresses(body))
    return await _changed(ctx, campaign_id)


async def start(ctx: Context, request: RouteRequest) -> Any:
    campaign_id = _text(_body(request), "id")
    s = await OUTREACH.open(ctx.http, ctx.values)
    await OUTREACH.start(ctx.http, s, campaign_id)
    return _row(await OUTREACH.campaign(ctx.http, s, campaign_id))


async def pause(ctx: Context, request: RouteRequest) -> Any:
    campaign_id = _text(_body(request), "id")
    s = await OUTREACH.open(ctx.http, ctx.values)
    await OUTREACH.pause(ctx.http, s, campaign_id)
    return _row(await OUTREACH.campaign(ctx.http, s, campaign_id))


async def add_leads(ctx: Context, request: RouteRequest) -> Any:
    """People added to a campaign by email. Someone already in it is left out."""
    body = _body(request)
    campaign_id = _text(body, "id")
    raw = body.get("leads")
    if not isinstance(raw, list) or not raw:
        raise Refused("'leads' needs at least one person.")
    if len(raw) > MOST_LEADS:
        raise Refused(f"Add at most {MOST_LEADS} people at a time.")
    leads = []
    for lead in raw:
        email = (
            str(lead.get("email") or "").strip() if isinstance(lead, Mapping) else ""
        )
        if "@" not in email:
            raise Refused("Each person needs an email.")
        leads.append(
            EmailLead(
                email=email,
                first_name=str(lead.get("first_name") or ""),
                last_name=str(lead.get("last_name") or ""),
                company=str(lead.get("company") or ""),
            )
        )
    s = await OUTREACH.open(ctx.http, ctx.values)
    taken = await OUTREACH.add_leads(ctx.http, s, campaign_id, leads)
    return {
        "added": len(taken),
        "skipped": [
            {
                "contact_id": lead.email,
                "name": lead.email,
                "reason": "Already in Instantly.",
            }
            for lead in leads
            if lead.email.lower() not in {t.lower() for t in taken}
        ],
    }


ROUTES = (
    Route("GET", "/mailboxes", _answering(mailboxes)),
    Route("GET", "/campaigns", _answering(campaigns)),
    Route("GET", "/campaign", _answering(campaign)),
    Route("POST", "/campaigns", _answering(create), access="write"),
    Route("POST", "/campaign/steps", _answering(steps), access="write"),
    Route("POST", "/campaign/mailboxes", _answering(pick_mailboxes), access="write"),
    Route("POST", "/campaign/start", _answering(start), access="write"),
    Route("POST", "/campaign/pause", _answering(pause), access="write"),
    Route("POST", "/campaign/leads", _answering(add_leads), access="write"),
)
