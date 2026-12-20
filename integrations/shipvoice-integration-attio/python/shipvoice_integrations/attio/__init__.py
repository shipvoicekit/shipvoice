"""Attio for ShipVoice: keep every call as a note on the caller's person,
and one list's stages in step with a board, people and tags both ways.

ShipVoice reaches Attio through the capabilities on 'crm' (Crm,
CrmPipelines, ContactSync); this package names no part of ShipVoice.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from shipvoice_integrations.attio import hooks
from shipvoice_integrations.attio.crm import PIPELINE, AttioCrm
from shipvoice_integrations.attio.version import __version__
from shipvoice_sdk.integrations import (
    CALL_NOTES,
    Context,
    CrmRefused,
    Every,
    Field,
    Hook,
    Integration,
    Outcome,
    Route,
    RouteRequest,
)

CRM = AttioCrm()


async def test(client: httpx.AsyncClient, values: Mapping[str, str]) -> Outcome:
    """One read: the workspace the token belongs to."""
    try:
        opened = await CRM.open(client, values)
        workspace = await CRM.workspace(client, opened)
    except CrmRefused as refused:
        return Outcome(False, str(refused))
    except httpx.HTTPError as error:
        return Outcome(
            False,
            f"Could not reach Attio ({type(error).__name__}). Check that this"
            " server can reach the internet, then test again.",
        )
    return Outcome(True, f"Attio knows this token: {workspace}.", detail=workspace)


async def settings(ctx: Context, request: RouteRequest) -> Mapping[str, Any]:
    """The page's settings: the lists with stages, and the one picked."""
    opened = await CRM.open(ctx.http, ctx.values)
    lists = await CRM.every_pipeline(ctx.http, opened)
    return {
        "pipeline": ctx.values.get(PIPELINE) or None,
        "call_notes": ctx.values.get(CALL_NOTES, "") != "off",
        "lists": [
            {"id": p.external_id, "name": p.name, "stages": list(p.subs[0][1])}
            for p in lists
        ],
    }


async def save(ctx: Context, request: RouteRequest) -> Mapping[str, Any]:
    """Pick a list (null or "" for none), or switch call notes. The settings after."""
    body = request.body if isinstance(request.body, dict) else {}
    changed: dict[str, str] = {}
    if PIPELINE in body:
        picked = str(body[PIPELINE] or "")
        if picked:
            opened = await CRM.open(ctx.http, ctx.values)
            ids = {p.external_id for p in await CRM.every_pipeline(ctx.http, opened)}
            if picked not in ids:
                raise CrmRefused(
                    "That list is not one of this workspace's lists with stages."
                )
        changed[PIPELINE] = picked
    if "call_notes" in body:
        changed[CALL_NOTES] = "" if body["call_notes"] else "off"
    if changed:
        await ctx.host.save_values(changed)
        await ctx.host.changed()
    return await settings(ctx, request)


plugin = Integration(
    id="attio",
    name="Attio",
    category="CRM",
    source="Attio, under Workspace settings, Developers",
    sign_in="Access token",
    does="Keep every call as a note on the caller's person, and one list's stages in"
    " step with a board, people and tags both ways.",
    fields=(
        Field(
            "token",
            "Access token",
            secret=True,
            hint="Read and write on records, lists, list entries, notes, object"
            " configuration and webhooks.",
        ),
        # The page's settings, off the connect form.
        Field(PIPELINE, "List", required=False, shown=False),
        Field(CALL_NOTES, "Call notes", required=False, shown=False),
    ),
    test=test,
    on_connect=hooks.subscribe,
    on_disconnect=hooks.unsubscribe,
    hooks=(Hook("webhook", hooks.placed, hooks.receive),),
    every=(Every("ensure_webhook", 300, hooks.ensure),),
    routes=(
        Route("GET", "/settings", settings),
        Route("POST", "/settings", save, access="write"),
    ),
    crm=CRM,
)

__all__ = ["CRM", "AttioCrm", "__version__", "plugin"]
