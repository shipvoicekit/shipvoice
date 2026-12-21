"""Changes made in Attio reach ShipVoice as they happen, by Attio's webhook.

Moved from ShipVoice Pro's backend/services/attio/two_way.py (clean-Core
step 5). On connect the plugin asks Attio for one webhook on list entries and
people, at an address carrying a random id. A delivery is read only when its
address names this connection's webhook and its body carries Attio's
signature, the hex SHA-256 HMAC with the webhook's secret; anything else is
refused the same way, so a stranger learns nothing. A good delivery asks the
host for a round at once; the round reads what changed.

The secret lives in the connection's state, which only this plugin reads.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any

import httpx
from shipvoice.integrations.attio.crm import AttioCrm, AttioRefused
from shipvoice.sdk.integrations import Context, HookRequest, HookResponse

KEY = "webhook"
PATH = "/api/v1/hooks/attio/"
PREFIX = "att_"
EVENTS = (
    "list-entry.created",
    "list-entry.updated",
    "list-entry.deleted",
    "record.created",
    "record.updated",
)
# A delivery is a few events; a larger body is not Attio's.
MOST_BYTES = 256_000
NOT_OURS = HookResponse(status=404, body={"detail": "Not found."})

CRM = AttioCrm()


def signed(secret: str, body: bytes, header: str | None) -> bool:
    if not header or not secret:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.strip().lower())


async def subscribe(ctx: Context) -> str:
    """Ask Attio for the webhook. One sentence for the person who connected."""
    await unsubscribe(ctx)
    if not ctx.public_url:
        return (
            "This install has no public address (PUBLIC_API_URL), so changes made"
            " in Attio come back on the next round only."
        )
    hook_id = PREFIX + secrets.token_urlsafe(24)
    opened = await CRM.open(ctx.http, ctx.values)
    try:
        made = await CRM._call(
            ctx.http,
            opened,
            "POST",
            "/webhooks",
            body={
                "data": {
                    "target_url": f"{ctx.public_url.rstrip('/')}{PATH}{hook_id}",
                    "subscriptions": [
                        {"event_type": e, "filter": None} for e in EVENTS
                    ],
                }
            },
        )
    except AttioRefused as refused:
        return f"Attio did not make the webhook: {refused}"
    except httpx.HTTPError:
        return "Attio did not answer, so changes there come back on the next round."
    data = made.get("data") or {}
    webhook_id = str((data.get("id") or {}).get("webhook_id") or "")
    secret = str(data.get("secret") or "")
    if not webhook_id or not secret:
        return "Attio made no webhook, so changes there come back on the next round."
    await ctx.state.put(
        KEY,
        {"hook_id": hook_id, "webhook_id": webhook_id, "secret": secret},
        lookup={"hook_id": hook_id},
    )
    return ""


async def unsubscribe(ctx: Context) -> None:
    kept = await ctx.state.get(KEY)
    if kept is None:
        return
    await ctx.state.delete(KEY)
    webhook_id = kept.value.get("webhook_id")
    if not webhook_id:
        return
    try:
        opened = await CRM.open(ctx.http, ctx.values)
        await CRM._call(ctx.http, opened, "DELETE", f"/webhooks/{webhook_id}")
    except (AttioRefused, httpx.HTTPError) as error:
        ctx.log.info("attio: webhook %s not dropped: %s", webhook_id, error)


async def ensure(ctx: Context) -> None:
    """On a timer: a connection with no webhook gets one, as after a move
    from ShipVoice Pro's own Attio sync, whose webhook is dropped first."""
    kept = await ctx.state.get(KEY)
    value: dict[str, Any] = dict(kept.value) if kept else {}
    if value.get("hook_id"):
        return
    old = value.get("old_webhook_id")
    if old:
        try:
            opened = await CRM.open(ctx.http, ctx.values)
            await CRM._call(ctx.http, opened, "DELETE", f"/webhooks/{old}")
        except AttioRefused as refused:
            if refused.status != 404:
                return
        except httpx.HTTPError:
            return
        await ctx.state.delete(KEY)
    if ctx.public_url:
        problem = await subscribe(ctx)
        if problem:
            ctx.log.info("attio: %s", problem)


def placed(request: HookRequest) -> tuple[str, str] | None:
    hook_id = request.path.strip("/")
    if not hook_id.startswith(PREFIX) or len(hook_id) > 64:
        return None
    return ("hook_id", hook_id)


async def receive(ctx: Context, request: HookRequest) -> HookResponse:
    if len(request.body) > MOST_BYTES:
        return NOT_OURS
    kept = await ctx.state.get(KEY)
    row: dict[str, Any] = dict(kept.value) if kept else {}
    if row.get("hook_id") != request.path.strip("/"):
        return NOT_OURS
    header = next(
        (v for k, v in request.headers.items() if k.lower() == "attio-signature"),
        None,
    )
    if not signed(str(row.get("secret") or ""), request.body, header):
        return NOT_OURS
    try:
        await ctx.host.changed()
    except Exception:
        # The next round reads it.
        ctx.log.info("attio: a change was not read now")
    return HookResponse(status=204)
