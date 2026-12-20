"""Bigin's console page: three settings, and a line when something is wrong.

The settings live in the connection's own values, so the CRM and the alerts
read them where they already read the rest:

- 'lead_campaign': the campaign each new contact with a number joins; empty
  calls no new leads.
- 'pipeline': the one team pipeline whose deals become a board; empty keeps
  every pipeline in step.
- 'call_notes': 'off' writes no call to Bigin (CALL_NOTES in the SDK).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from shipvoice_integrations.bigin import alerts
from shipvoice_sdk.integrations import CALL_NOTES, Context, CrmRefused, RouteRequest

CRM = alerts.CRM
CAMPAIGN, PIPELINE = "lead_campaign", "pipeline"


class Refused(ValueError):
    """A change the page cannot make, in words for the person who asked."""


async def _pipelines(ctx: Context) -> tuple[list[dict[str, str]], str | None]:
    """Every team pipeline, live, or why Bigin could not be read."""
    try:
        opened = await CRM.open(ctx.http, ctx.values)
        found = await CRM.every_pipeline(ctx.http, opened)
    except CrmRefused as refused:
        return [], str(refused)
    except httpx.HTTPError as error:
        return [], f"Could not reach {CRM.name} ({type(error).__name__})."
    return [{"id": p.external_id, "name": p.name} for p in found], None


async def _shown(ctx: Context) -> dict[str, Any]:
    pipelines, unread = await _pipelines(ctx)
    alert = await alerts.status(ctx)
    problem: dict[str, str] | None = None
    if alert and alert.get("state") == "refused":
        problem = {
            "title": "New Bigin leads are not being called",
            "detail": str(alert.get("problem") or ""),
        }
    elif unread:
        problem = {"title": "Bigin could not be read", "detail": unread}
    return {
        "problem": problem,
        "campaign": ctx.values.get(CAMPAIGN, "").strip() or None,
        "campaigns": list(await ctx.host.campaigns()),
        "pipeline": ctx.values.get(PIPELINE, "").strip() or None,
        "pipelines": pipelines,
        "call_notes": ctx.values.get(CALL_NOTES, "").strip() != "off",
        "refused": None,
    }


async def settings(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """The page as it stands."""
    return await _shown(ctx)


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
            if pipeline not in {p["id"] for p in known}:
                raise Refused(f"{CRM.name} has no such pipeline.")
        changes[PIPELINE] = pipeline
    if "call_notes" in body:
        changes[CALL_NOTES] = "" if body["call_notes"] else "off"
    return changes


async def save(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """Change one or more settings: 'campaign' (a name, or null for no calls),
    'pipeline' (an id, or null for every pipeline) and 'call_notes' (true or
    false). A changed campaign starts or stops Bigin's alerts; a changed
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
