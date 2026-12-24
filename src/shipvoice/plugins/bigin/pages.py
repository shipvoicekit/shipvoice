"""Bigin's console page: four settings, and a line when something is wrong.

The settings live in the connection's own values, so the CRM and the alerts
read them where they already read the rest:

- 'lead_campaign': the campaign each new contact with a number joins; empty
  calls no new leads.
- 'pipeline': the one team pipeline whose deals become a board; empty keeps
  every pipeline in step.
- 'new_deal': where the host starts a deal for each new contact, a stage of
  one sub-pipeline (NEW_DEAL in the SDK); empty starts none.
- 'call_notes': 'off' writes no call to Bigin (CALL_NOTES in the SDK).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from shipvoice.plugins.bigin import alerts
from shipvoice.sdk.plugins import (
    CALL_NOTES,
    NEW_DEAL,
    Context,
    CrmRefused,
    Deal,
    NewDeal,
    Pipeline,
    RouteRequest,
)

CRM = alerts.CRM
CAMPAIGN, PIPELINE = "lead_campaign", "pipeline"


class Refused(ValueError):
    """A change the page cannot make, in words for the person who asked."""


async def _pipelines(ctx: Context) -> tuple[list[Pipeline], str | None]:
    """Every team pipeline, live, or why Bigin could not be read."""
    try:
        opened = await CRM.open(ctx.http, ctx.values)
        found = await CRM.every_pipeline(ctx.http, opened)
    except CrmRefused as refused:
        return [], str(refused)
    except httpx.HTTPError as error:
        return [], f"Could not reach {CRM.name} ({type(error).__name__})."
    return found, None


def _listed(pipeline: Pipeline) -> dict[str, Any]:
    return {
        "id": pipeline.external_id,
        "name": pipeline.name,
        "subs": [{"name": sub, "stages": list(s)} for sub, s in pipeline.subs],
    }


def _has(pipelines: list[Pipeline], deal: NewDeal) -> bool:
    return any(
        p.external_id == deal.pipeline and sub == deal.sub and deal.stage in stages
        for p in pipelines
        for sub, stages in p.subs
    )


async def _problem(
    ctx: Context, pipelines: list[Pipeline], unread: str | None
) -> dict[str, str] | None:
    """What needs attention, in plain words."""
    alert = await alerts.status(ctx)
    deal = NewDeal.read(ctx.values)
    if alert and alert.get("state") == "refused":
        return {
            "title": "New Bigin leads are not being called",
            "detail": str(alert.get("problem") or ""),
        }
    if unread:
        return {"title": "Bigin could not be read", "detail": unread}
    if deal and not _has(pipelines, deal):
        return {
            "title": "New contacts start no deal",
            "detail": f"Bigin no longer has the stage {deal.stage}. Pick another.",
        }
    return None


def _zone(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        return UTC


async def overview(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """The deals of the last 'days' (7, 14 or 30), read live: how many are new
    each day, in the reader's own 'zone', and how many are new or updated in
    each pipeline kept in step, with its last change. Only the deals that changed in that time are
    read, so an account of any size opens as fast."""
    asked = request.query.get("days", "")
    days = int(asked) if asked in {"14", "30"} else 7
    zone = _zone(request.query.get("zone", ""))
    today = datetime.now(zone).date()
    first = today - timedelta(days=days - 1)
    since = datetime.combine(first, time.min, zone)

    pipelines, unread = await _pipelines(ctx)
    kept = ctx.values.get(PIPELINE, "").strip()
    deals: list[Deal] = []
    if unread is None:
        try:
            opened = await CRM.open(ctx.http, ctx.values)
            deals = await CRM.deals(ctx.http, opened, since)
        except (CrmRefused, httpx.HTTPError) as error:
            unread = str(error) or f"{CRM.name} did not answer."
    problem = await _problem(ctx, pipelines, unread)
    if unread:
        return {
            "problem": problem,
            "read_at": None,
            "new": 0,
            "days": [],
            "pipelines": [],
        }

    per_day: Counter[date] = Counter()
    new: Counter[tuple[str | None, str | None]] = Counter()
    updated: Counter[tuple[str | None, str | None]] = Counter()
    changed: dict[tuple[str | None, str | None], datetime] = {}
    for deal in deals:
        fresh = deal.created_at is not None and deal.created_at >= since
        if deal.created_at and fresh:
            per_day[deal.created_at.astimezone(zone).date()] += 1
        for sub in {None, deal.sub_pipeline}:
            where = (deal.pipeline, sub)
            (new if fresh else updated)[where] += 1
            if deal.modified_at:
                changed[where] = max(changed.get(where, since), deal.modified_at)

    def row(pipeline: Pipeline, sub: str | None) -> dict[str, Any]:
        where = (pipeline.external_id, sub)
        return {
            "id": f"{pipeline.external_id}/{sub or ''}",
            "name": pipeline.name,
            "sub": sub,
            "new": new[where],
            "updated": updated[where],
            "changed_at": changed[where].isoformat() if where in changed else None,
        }

    return {
        "problem": problem,
        "read_at": datetime.now(UTC).isoformat(),
        "new": per_day.total(),
        "days": [
            {"day": day.isoformat(), "deals": per_day[day]}
            for day in (first + timedelta(days=n) for n in range(days))
        ],
        "pipelines": [
            row(p, sub)
            for p in pipelines
            if not kept or p.external_id == kept
            # A pipeline split into several is a row for each part.
            for sub in ([s for s, _ in p.subs] if len(p.subs) > 1 else [None])
        ],
    }


async def _shown(ctx: Context) -> dict[str, Any]:
    pipelines, _unread = await _pipelines(ctx)
    deal = NewDeal.read(ctx.values)
    return {
        "campaign": ctx.values.get(CAMPAIGN, "").strip() or None,
        "campaigns": list(await ctx.host.campaigns()),
        "pipeline": ctx.values.get(PIPELINE, "").strip() or None,
        "pipelines": [_listed(p) for p in pipelines],
        "deal": {"pipeline": deal.pipeline, "sub": deal.sub, "stage": deal.stage}
        if deal
        else None,
        "call_notes": ctx.values.get(CALL_NOTES, "").strip() != "off",
        "refused": None,
    }


async def settings(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """The settings as they stand."""
    return await _shown(ctx)


async def _new_deal(ctx: Context, asked: Any) -> str:
    """The deal setting as it is kept. Contacts are new from when it is
    switched on, and another stage does not start that over."""
    if not isinstance(asked, Mapping):
        return ""
    held = NewDeal.read(ctx.values)
    deal = NewDeal(
        pipeline=str(asked.get("pipeline") or ""),
        sub=str(asked.get("sub") or ""),
        stage=str(asked.get("stage") or ""),
        since=held.since if held else datetime.now(UTC).isoformat(),
    )
    known, unread = await _pipelines(ctx)
    if unread:
        raise Refused(unread)
    if not _has(known, deal):
        raise Refused(f"{CRM.name} has no such stage.")
    kept = ctx.values.get(PIPELINE, "").strip()
    if kept and kept != deal.pipeline:
        raise Refused("That pipeline is not kept in step.")
    return deal.kept()


async def _changes(ctx: Context, body: Mapping[str, Any]) -> dict[str, str]:
    changes: dict[str, str] = {}
    if "campaign" in body:
        campaign = str(body["campaign"] or "").strip()
        if campaign and not await ctx.host.has_campaign(campaign):
            raise Refused(f"No campaign is called {campaign}.")
        changes[CAMPAIGN] = campaign
    if "pipeline" in body:
        pipeline = str(body["pipeline"] or "").strip()
        if pipeline:
            known, unread = await _pipelines(ctx)
            if unread:
                raise Refused(unread)
            if pipeline not in {p.external_id for p in known}:
                raise Refused(f"{CRM.name} has no such pipeline.")
        changes[PIPELINE] = pipeline
        # A deal starts on a board, so only in a pipeline kept in step.
        held = NewDeal.read(ctx.values)
        if held and pipeline and held.pipeline != pipeline:
            changes[NEW_DEAL] = ""
    if "deal" in body:
        changes[NEW_DEAL] = await _new_deal(ctx, body["deal"])
    if "call_notes" in body:
        changes[CALL_NOTES] = "" if body["call_notes"] else "off"
    return changes


async def save(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """Change one or more settings: 'campaign' (a name, or null for no calls),
    'pipeline' (an id, or null for every pipeline), 'deal' (the pipeline, sub
    and stage each new contact's deal starts at, or null for none) and
    'call_notes' (true or false). A changed campaign starts or stops Bigin's alerts; a changed
    pipeline is read again at once. A change that cannot be made is said in
    'refused', and nothing is saved."""
    body = request.body if isinstance(request.body, Mapping) else {}
    try:
        changes = await _changes(ctx, body)
    except Refused as refused:
        return {**await _shown(ctx), "refused": str(refused)}
    if changes:
        await ctx.host.save_values(changes)
    if CAMPAIGN in changes:
        await alerts.subscribe(ctx)
    if PIPELINE in changes:
        try:
            await ctx.host.changed()
        except Exception:
            # The next sweep reads it within five minutes.
            ctx.log.info("bigin: the new pipeline was not read now")
    return await _shown(ctx)
