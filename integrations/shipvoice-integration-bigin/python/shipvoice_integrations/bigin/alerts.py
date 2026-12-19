"""A new lead in Bigin starts follow-up calls, and any change to a contact or
deal in Bigin reaches ShipVoice as it happens. Moved from ShipVoice Pro's
backend/services/bigin_hooks.py (phase 136) with its behaviour unchanged.

When a client saves Bigin and names a campaign for new leads, ShipVoice asks
Bigin to alert it about each change. Bigin keeps such a channel for a day at
most, so it is renewed once it has under twelve hours left. Each alert
carries a token made here, kept only as a SHA-256; one that does not match,
or names an address that is not ours, is refused the same way, so a stranger
learns nothing. A matching alert adds each new contact with a number to the
named campaign. A number already there, or on do-not-call, is left out.

The channel lives in the connection's state under 'alert', found by its
'hook_id' when Bigin calls back.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from shipvoice_integrations.bigin.crm import BiginCrm
from shipvoice_sdk.integrations import (
    Context,
    CrmRefused,
    HookRequest,
    HookResponse,
    Lead,
    update,
)

KEY = "alert"
PATH = "/api/v1/hooks/bigin/"
# Bigin ends a channel a day after it starts at most.
LIFE = timedelta(hours=23)
RENEW_WITHIN = timedelta(hours=12)
# The most new contacts read from one alert.
MOST_IDS = 25
# The latest alerts, newest first, for the page's Activity.
ACTIVITY = "activity"
MOST_ACTIVITY = 20

CRM = BiginCrm()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _number(contact: dict[str, Any]) -> str:
    return str(contact.get("Mobile") or contact.get("Phone") or "").strip()


def _name(contact: dict[str, Any]) -> str | None:
    named = " ".join(
        str(contact.get(k) or "").strip() for k in ("First_Name", "Last_Name")
    ).strip()
    return named or None


async def _watch(
    ctx: Context,
    hook_id: str,
    channel_id: str,
    token: str,
    until: datetime,
    *,
    renew: bool,
) -> None:
    opened = await CRM.open(ctx.http, ctx.values)
    await CRM.watch(
        ctx.http,
        opened,
        channel_id=channel_id,
        notify_url=f"{ctx.public_url.rstrip('/')}{PATH}{hook_id}",
        token=token,
        until=until,
        renew=renew,
    )


async def _keep(
    ctx: Context,
    hook_id: str,
    channel_id: str,
    *,
    problem: str | None = None,
    token_hash: str | None = None,
    until: datetime | None = None,
) -> str:
    await ctx.state.put(
        KEY,
        {
            "hook_id": hook_id,
            "channel_id": channel_id,
            "token_hash": token_hash,
            "state": "refused" if problem else "active",
            "problem": problem,
            "expires_at": until.isoformat() if until else None,
        },
        lookup={"hook_id": hook_id},
    )
    return problem or ""


async def subscribe(ctx: Context) -> str:
    """Ask Bigin to alert on changes, when the client named a campaign for new
    leads. One sentence for the person who saved Bigin."""
    await unsubscribe(ctx)
    wanted = ctx.values.get("lead_campaign", "").strip()
    if not wanted:
        return ""
    hook_id = "big_" + secrets.token_urlsafe(24)
    channel_id = str(10**11 + secrets.randbelow(9 * 10**11))
    if not await ctx.host.has_campaign(wanted):
        return await _keep(
            ctx,
            hook_id,
            channel_id,
            problem=f"No campaign is called {wanted}. Make it, then save Bigin again.",
        )
    if not ctx.public_url:
        return await _keep(
            ctx,
            hook_id,
            channel_id,
            problem="This install has no public address (PUBLIC_API_URL), so "
            "Bigin cannot send it new leads. Set it, then save Bigin again.",
        )
    token = secrets.token_urlsafe(30)
    until = datetime.now(UTC) + LIFE
    try:
        await _watch(ctx, hook_id, channel_id, token, until, renew=False)
    except CrmRefused as refused:
        return await _keep(ctx, hook_id, channel_id, problem=str(refused))
    except httpx.HTTPError:
        return await _keep(
            ctx, hook_id, channel_id, problem="Bigin did not answer. Save it again."
        )
    return await _keep(
        ctx, hook_id, channel_id, token_hash=_hash(token), until=until
    ) or (f"New Bigin contacts join {wanted}.")


async def unsubscribe(ctx: Context) -> None:
    """Stop the channel at Bigin, when there is one, and here."""
    kept = await ctx.state.get(KEY)
    if kept is None:
        return
    channel, active = kept.value.get("channel_id"), kept.value.get("state") == "active"
    await ctx.state.delete(KEY)
    if not active or not channel:
        return
    try:
        await CRM.unwatch(ctx.http, await CRM.open(ctx.http, ctx.values), channel)
    except (CrmRefused, httpx.HTTPError):
        # Bigin ends it within a day on its own.
        ctx.log.info("bigin: the old alert channel stays until Bigin ends it")


async def renew(ctx: Context) -> None:
    """Stretch an active channel that ends within twelve hours. The token
    changes with it, so the hash kept here always matches."""
    kept = await ctx.state.get(KEY)
    if kept is None or kept.value.get("state") != "active":
        return
    ends = kept.value.get("expires_at")
    if ends and datetime.fromisoformat(ends) >= datetime.now(UTC) + RENEW_WITHIN:
        return
    hook_id, channel_id = kept.value["hook_id"], kept.value["channel_id"]
    token = secrets.token_urlsafe(30)
    until = datetime.now(UTC) + LIFE
    problem: str | None = None
    try:
        await _watch(ctx, hook_id, channel_id, token, until, renew=True)
    except CrmRefused as refused:
        problem = str(refused)
    except httpx.HTTPError:
        # Tried again on the next round, before the channel ends.
        return

    def renewed(value: Any) -> Any:
        if not value or value.get("hook_id") != hook_id:
            return value
        if problem:
            return {**value, "state": "refused", "problem": problem}
        return {**value, "token_hash": _hash(token), "expires_at": until.isoformat()}

    await update(ctx.state, KEY, renewed)


def placed(request: HookRequest) -> tuple[str, str] | None:
    """Which connection an alert is for: its address names the channel."""
    hook_id = request.path.strip("/")
    if not hook_id.startswith("big_") or len(hook_id) > 64:
        return None
    return ("hook_id", hook_id)


NOT_OURS = HookResponse(status=404, body={"detail": "Not found."})
# An alert names at most a few ids; a larger body is not Bigin's.
MOST_BYTES = 64_000


async def receive(ctx: Context, request: HookRequest) -> HookResponse:
    """One alert from Bigin. Refused, the same way, when it is not ours or its
    token does not match; nothing is read from it then."""
    if len(request.body) > MOST_BYTES:
        return NOT_OURS
    try:
        alert = json.loads(request.body)
    except ValueError:
        return NOT_OURS
    if not isinstance(alert, dict):
        return NOT_OURS
    kept = await ctx.state.get(KEY)
    row = kept.value if kept else {}
    if (
        row.get("hook_id") != request.path.strip("/")
        or row.get("state") != "active"
        or not row.get("token_hash")
    ):
        return NOT_OURS
    if not hmac.compare_digest(_hash(str(alert.get("token") or "")), row["token_hash"]):
        return NOT_OURS
    if alert.get("module") in ("Contacts", "Pipelines"):
        try:
            await ctx.host.changed()
        except Exception:
            # The sweep reads it again within five minutes.
            ctx.log.info("bigin: a change was not read now")
    added = 0
    if alert.get("module") == "Contacts" and alert.get("operation") == "insert":
        ids = [str(i) for i in alert.get("ids") or []][:MOST_IDS]
        added = await add_new_leads(ctx, ids)
    await _record(ctx, alert, added)
    return HookResponse(status=204)


async def _record(ctx: Context, alert: dict[str, Any], added: int) -> None:
    event = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "module": str(alert.get("module") or ""),
        "operation": str(alert.get("operation") or ""),
        "records": len(alert.get("ids") or []),
        "leads_added": added,
    }
    await update(
        ctx.state,
        ACTIVITY,
        lambda kept: [event, *(kept or [])][:MOST_ACTIVITY],
    )


async def add_new_leads(ctx: Context, ids: list[str]) -> int:
    """Read each new contact from Bigin and add those with a number to the
    client's campaign for new leads. How many were added."""
    wanted = ctx.values.get("lead_campaign", "").strip()
    if not wanted or not ids:
        return 0
    leads: list[Lead] = []
    try:
        opened = await CRM.open(ctx.http, ctx.values)
        for contact_id in ids:
            found = await CRM.contact(ctx.http, opened, contact_id)
            if found and _number(found):
                leads.append(
                    Lead(
                        phone=_number(found),
                        name=_name(found),
                        fields={"bigin_contact": contact_id},
                    )
                )
    except (CrmRefused, httpx.HTTPError) as error:
        ctx.log.info("bigin: new leads could not be read: %s", error)
    if not leads:
        return 0
    return await ctx.host.add_leads(wanted, leads)


async def status(ctx: Context) -> dict[str, Any] | None:
    """The alert channel's state, for the integration's page."""
    kept = await ctx.state.get(KEY)
    if kept is None:
        return None
    return {"state": kept.value.get("state"), "problem": kept.value.get("problem")}
