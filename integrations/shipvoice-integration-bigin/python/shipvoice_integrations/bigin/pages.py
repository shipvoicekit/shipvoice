"""What Bigin's console page reads: its pipelines, live, and recent alerts."""

from __future__ import annotations

from typing import Any

import httpx
from shipvoice_integrations.bigin import alerts
from shipvoice_sdk.integrations import Context, CrmRefused, RouteRequest

CRM = alerts.CRM


async def pipelines(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """Each team pipeline in Bigin, with its sub-pipelines and their stages.
    When Bigin cannot be read, the page says why instead of an empty list."""
    try:
        opened = await CRM.open(ctx.http, ctx.values)
        found = await CRM.pipelines(ctx.http, opened)
    except CrmRefused as refused:
        return {"pipelines": [], "problem": str(refused)}
    except httpx.HTTPError as error:
        return {
            "pipelines": [],
            "problem": f"Could not reach {CRM.name} ({type(error).__name__}).",
        }
    return {
        "pipelines": [
            {
                "id": p.external_id,
                "name": p.name,
                "subs": [
                    {"name": name, "stages": list(stages)} for name, stages in p.subs
                ],
            }
            for p in found
        ],
        "problem": None,
    }


async def activity(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """The latest alerts Bigin sent, newest first."""
    kept = await ctx.state.get(alerts.ACTIVITY)
    return {"events": list(kept.value) if kept else []}


async def overview(ctx: Context, request: RouteRequest) -> dict[str, Any]:
    """The alert channel's state and the campaign new contacts join."""
    shown = await alerts.status(ctx)
    return {
        "alerts": shown,
        "campaign": ctx.values.get("lead_campaign", "").strip() or None,
    }
