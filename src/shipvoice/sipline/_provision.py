"""Everything LiveKit needs for the line, found or made at start.

With LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET set, the app keeps three LiveKit objects
for its line, each marked as its own in its metadata ({"sipline": {"line": <key>, ...}}):

- an inbound trunk for the line's user, open only to the app's public address (only with an agent
  name; never created before that address is known, so it is never open to everyone),
- a dispatch rule from that trunk to the agent,
- an outbound trunk that dials the app itself (only when the app has an address LiveKit can reach).

Safe to repeat. Every start lists what exists and reuses what is marked as ours, updates it when the
settings changed, and creates only what is missing. Two copies starting together may both create
one; both then keep the oldest and the newer one is deleted (only ever one of ours). Anything not
marked as ours is never changed or deleted. If another trunk already has the line's number, nothing
is created and the conflict is reported.

The login between LiveKit and the app is derived from the API secret and the line, so it stays the
same across restarts and copies, and nobody has to invent, store or print it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

log = logging.getLogger("shipvoice.sipline.setup")

MARK = "sipline"
LEFTOVER_AFTER = (
    300.0  # seconds; a duplicate of ours older than this is a crash leftover
)


def derived_login(api_secret: str, line_key: str) -> tuple[str, str]:
    """(username, password) for LiveKit's outbound trunk to the app. Never logged."""
    d = hmac.new(
        api_secret.encode(), f"sipline-out|{line_key}".encode(), hashlib.sha256
    ).hexdigest()
    return "sl" + d[:10], d[10:42]


def reachable_address(env: dict[str, str] | None = None) -> tuple[str, str, str]:
    """(host:port, transport, where it came from) LiveKit dials for outgoing calls, or ("", "", why)."""
    e = os.environ if env is None else env
    if e.get("SIPLINE_OUT_ADDRESS"):
        return (
            e["SIPLINE_OUT_ADDRESS"],
            e.get("SIPLINE_OUT_TRANSPORT", "tcp").lower(),
            "SIPLINE_OUT_ADDRESS",
        )
    if e.get("RAILWAY_TCP_PROXY_DOMAIN") and e.get("RAILWAY_TCP_PROXY_PORT"):
        return (
            f"{e['RAILWAY_TCP_PROXY_DOMAIN']}:{e['RAILWAY_TCP_PROXY_PORT']}",
            "tcp",
            "Railway TCP proxy",
        )
    return (
        "",
        "",
        (
            "no address LiveKit can reach this app at: set SIPLINE_OUT_ADDRESS (host:port), or on "
            "Railway add a TCP proxy to SIPLINE_LOCAL_PORT"
        ),
    )


# -- the LiveKit side, as plain dicts so a fake can stand in ---------------------------------


class Sip(Protocol):
    async def list(
        self, kind: str
    ) -> list[dict[str, Any]]: ...  # kind: inbound|outbound|rule
    async def create(self, kind: str, obj: dict[str, Any]) -> dict[str, Any]: ...
    async def update(
        self, kind: str, obj_id: str, obj: dict[str, Any]
    ) -> dict[str, Any]: ...
    async def delete(self, kind: str, obj_id: str) -> None: ...


class LiveKitSip:
    """Sip backed by livekit-api. A client per call: this runs once per start."""

    def __init__(self, url: str = "", key: str = "", secret: str = "") -> None:
        self.url = url or os.environ.get("LIVEKIT_URL", "")
        self.key = key or os.environ.get("LIVEKIT_API_KEY", "")
        self.secret = secret or os.environ.get("LIVEKIT_API_SECRET", "")

    def _client(self) -> tuple[Any, Any]:
        from livekit import api

        return api, api.LiveKitAPI(self.url, self.key, self.secret)

    async def list(self, kind: str) -> list[dict[str, Any]]:
        api, lk = self._client()
        try:
            if kind == "inbound":
                items = (
                    await lk.sip.list_inbound_trunk(api.ListSIPInboundTrunkRequest())
                ).items
                return [
                    {
                        "id": t.sip_trunk_id,
                        "name": t.name,
                        "metadata": t.metadata,
                        "numbers": list(t.numbers),
                        "allowed_addresses": list(t.allowed_addresses),
                        "created": t.created_at.seconds,
                    }
                    for t in items
                ]
            if kind == "outbound":
                items = (
                    await lk.sip.list_outbound_trunk(api.ListSIPOutboundTrunkRequest())
                ).items
                return [
                    {
                        "id": t.sip_trunk_id,
                        "name": t.name,
                        "metadata": t.metadata,
                        "address": t.address,
                        "numbers": list(t.numbers),
                        "created": t.created_at.seconds,
                    }
                    for t in items
                ]
            items = (
                await lk.sip.list_dispatch_rule(api.ListSIPDispatchRuleRequest())
            ).items
            return [
                {
                    "id": r.sip_dispatch_rule_id,
                    "name": r.name,
                    "metadata": r.metadata,
                    "trunk_ids": list(r.trunk_ids),
                    "agent": r.room_config.agents[0].agent_name
                    if r.room_config.agents
                    else "",
                    "created": r.created_at.seconds,
                }
                for r in items
            ]
        finally:
            await lk.aclose()

    def _info(self, api: Any, kind: str, o: dict[str, Any]) -> Any:
        if kind == "inbound":
            return api.SIPInboundTrunkInfo(
                name=o["name"],
                metadata=o["metadata"],
                numbers=o["numbers"],
                allowed_addresses=o["allowed_addresses"],
                include_headers=api.SIPHeaderOptions.SIP_ALL_HEADERS,
            )
        if kind == "outbound":
            return api.SIPOutboundTrunkInfo(
                name=o["name"],
                metadata=o["metadata"],
                address=o["address"],
                transport=api.SIPTransport.SIP_TRANSPORT_TCP
                if o["transport"] == "tcp"
                else api.SIPTransport.SIP_TRANSPORT_UDP,
                numbers=o["numbers"],
                auth_username=o["auth_username"],
                auth_password=o["auth_password"],
            )
        return api.SIPDispatchRuleInfo(
            name=o["name"],
            metadata=o["metadata"],
            trunk_ids=o["trunk_ids"],
            rule=api.SIPDispatchRule(
                dispatch_rule_individual=api.SIPDispatchRuleIndividual(
                    room_prefix="call-"
                )
            ),
            room_config=api.RoomConfiguration(
                agents=[api.RoomAgentDispatch(agent_name=o["agent"])]
            ),
        )

    async def create(self, kind: str, obj: dict[str, Any]) -> dict[str, Any]:
        api, lk = self._client()
        try:
            info = self._info(api, kind, obj)
            if kind == "inbound":
                t = await lk.sip.create_inbound_trunk(
                    api.CreateSIPInboundTrunkRequest(trunk=info)
                )
                return {**obj, "id": t.sip_trunk_id}
            if kind == "outbound":
                t = await lk.sip.create_outbound_trunk(
                    api.CreateSIPOutboundTrunkRequest(trunk=info)
                )
                return {**obj, "id": t.sip_trunk_id}
            r = await lk.sip.create_dispatch_rule(
                api.CreateSIPDispatchRuleRequest(dispatch_rule=info)
            )
            return {**obj, "id": r.sip_dispatch_rule_id}
        finally:
            await lk.aclose()

    async def update(
        self, kind: str, obj_id: str, obj: dict[str, Any]
    ) -> dict[str, Any]:
        api, lk = self._client()
        try:
            if kind == "inbound":
                await lk.sip.update_inbound_trunk_fields(
                    obj_id,
                    numbers=obj["numbers"],
                    name=obj["name"],
                    metadata=obj["metadata"],
                )
            elif kind == "outbound":
                await lk.sip.update_outbound_trunk_fields(
                    obj_id,
                    address=obj["address"],
                    numbers=obj["numbers"],
                    name=obj["name"],
                    metadata=obj["metadata"],
                    auth_username=obj["auth_username"],
                    auth_password=obj["auth_password"],
                    transport=api.SIPTransport.SIP_TRANSPORT_TCP
                    if obj["transport"] == "tcp"
                    else api.SIPTransport.SIP_TRANSPORT_UDP,
                )
            else:
                info = self._info(api, kind, obj)
                info.sip_dispatch_rule_id = obj_id
                await lk.sip.update_dispatch_rule(obj_id, info)
            return {**obj, "id": obj_id}
        finally:
            await lk.aclose()

    async def delete(self, kind: str, obj_id: str) -> None:
        api, lk = self._client()
        try:
            if kind == "rule":
                await lk.sip.delete_dispatch_rule(
                    api.DeleteSIPDispatchRuleRequest(sip_dispatch_rule_id=obj_id)
                )
            else:
                await lk.sip.delete_trunk(
                    api.DeleteSIPTrunkRequest(sip_trunk_id=obj_id)
                )
        finally:
            await lk.aclose()


# -- what we want, and getting there ---------------------------------------------------------


@dataclass
class Want:
    line_key: str  # user@domain: names what is ours
    user: str  # the line's user (the inbound trunk's number)
    agent: str = ""  # SIPLINE_AGENT: inbound trunk and rule only with an agent
    out_address: str = ""  # host:port LiveKit dials; outbound trunk only with one
    out_transport: str = "tcp"
    out_username: str = ""
    out_password: str = field(default="", repr=False)


def _meta(o: dict[str, Any]) -> dict[str, Any]:
    try:
        m = json.loads(o.get("metadata") or "")
    except ValueError:
        return {}
    return m if isinstance(m, dict) else {}


def _ours(o: dict[str, Any], line_key: str) -> bool:
    mk = _meta(o).get(MARK)
    return isinstance(mk, dict) and mk.get("line") == line_key


def _mark(
    line_key: str, settings: dict[str, Any], keep: dict[str, Any] | None = None
) -> str:
    """Our metadata: the marker plus a fingerprint of the settings (password only as a hash)."""
    fp = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:16]
    m = dict(keep or {})
    m[MARK] = {"line": line_key, "fp": fp}
    return json.dumps(m, separators=(",", ":"))


class Provisioner:
    def __init__(self, sip: Sip, want: Want) -> None:
        self.sip = sip
        self.w = want
        self.state: dict[str, Any] = {}

    async def ensure(self, public_ip: str) -> dict[str, Any]:
        """Make LiveKit match. Returns ids, what it did, and problems (never raises on conflicts)."""
        w = self.w
        out: dict[str, Any] = {"ok": True, "actions": [], "problems": []}
        inbound_id = ""
        if w.agent:
            inbound_id = await self._inbound(public_ip, out)
            if inbound_id:
                out["rule_id"] = await self._one(
                    "rule",
                    {
                        "name": f"sipline {w.line_key}",
                        "trunk_ids": [inbound_id],
                        "agent": w.agent,
                    },
                    out,
                )
        else:
            out["actions"].append("incoming setup skipped: SIPLINE_AGENT is not set")
        out["inbound_trunk_id"] = inbound_id
        if w.out_address and w.out_username:
            out["outbound_trunk_id"] = await self._one(
                "outbound",
                {
                    "name": f"sipline {w.line_key}",
                    "address": w.out_address,
                    "transport": w.out_transport,
                    "numbers": [w.user],
                    "auth_username": w.out_username,
                    "auth_password": w.out_password,
                },
                out,
                secret_fields=("auth_password",),
            )
        out["ok"] = not out["problems"]
        self.state = out
        return out

    async def _inbound(self, public_ip: str, out: dict[str, Any]) -> str:
        w = self.w
        trunks = await self.sip.list("inbound")
        foreign = [
            t
            for t in trunks
            if w.user in t.get("numbers", []) and not _ours(t, w.line_key)
        ]
        if foreign:
            out["problems"].append(
                f"another inbound trunk ({foreign[0]['id']}, {foreign[0]['name']!r}) already has number "
                f"{w.user}; left it alone and created none. Remove it, or set SIPLINE_LIVEKIT_TRUNK to it"
            )
            return ""
        if not public_ip:
            out["problems"].append(
                "public address not known yet: inbound trunk not created"
            )
            return ""
        return await self._one(
            "inbound",
            {"name": f"sipline {w.line_key}", "numbers": [w.user]},
            out,
            create_extra={
                "allowed_addresses": [f"{public_ip}/32"]
            },  # the allow-list keeps it after
            listed=trunks,
        )

    async def _one(
        self,
        kind: str,
        want: dict[str, Any],
        out: dict[str, Any],
        *,
        secret_fields: tuple[str, ...] = (),
        create_extra: dict[str, Any] | None = None,
        listed: list[dict[str, Any]] | None = None,
    ) -> str:
        key = self.w.line_key
        fp_src = {
            k: (
                hashlib.sha256(str(v).encode()).hexdigest() if k in secret_fields else v
            )
            for k, v in want.items()
        }
        items = listed if listed is not None else await self.sip.list(kind)
        mine = sorted(
            (o for o in items if _ours(o, key)),
            key=lambda o: (o.get("created", 0), o["id"]),
        )
        if not mine:
            obj = {**want, **(create_extra or {}), "metadata": _mark(key, fp_src)}
            made = await self.sip.create(kind, obj)
            out["actions"].append(f"created {kind} {made['id']}")
            # Another copy may have created one at the same moment: keep the oldest, drop ours.
            mine = sorted(
                (o for o in await self.sip.list(kind) if _ours(o, key)),
                key=lambda o: (o.get("created", 0), o["id"]),
            )
            for extra in mine[1:]:
                if extra["id"] == made["id"]:
                    await self.sip.delete(kind, extra["id"])
                    out["actions"].append(
                        f"deleted duplicate {kind} {extra['id']} (another copy made one first)"
                    )
            return str(mine[0]["id"] if mine else made["id"])
        keep = mine[0]
        # Left over by a copy that crashed between creating and checking: ours by marker, and old
        # enough that no copy starting now can still be deciding about it.
        for extra in mine[1:]:
            if time.time() - float(extra.get("created") or 0) > LEFTOVER_AFTER:
                await self.sip.delete(kind, extra["id"])
                out["actions"].append(f"deleted leftover {kind} {extra['id']}")
        old = _meta(keep)
        new_meta = _mark(key, fp_src, keep={k: v for k, v in old.items() if k != MARK})
        if old.get(MARK, {}).get("fp") != json.loads(new_meta)[MARK]["fp"]:
            await self.sip.update(kind, keep["id"], {**want, "metadata": new_meta})
            out["actions"].append(f"updated {kind} {keep['id']}")
        else:
            out["actions"].append(f"reused {kind} {keep['id']}")
        return str(keep["id"])


async def outbound_trunk(line: str = "", lk: Sip | None = None) -> str:
    """For the agent: the outbound trunk the app made for its line (by marker, not by copying an ID).

    line: the line's user@domain; may be left out when the project has one sipline line.
    """
    sip = lk or LiveKitSip()
    mine = [
        t
        for t in await sip.list("outbound")
        if MARK in _meta(t) and (not line or _meta(t)[MARK].get("line") == line)
    ]
    if len(mine) != 1:
        raise LookupError(
            "no sipline outbound trunk found"
            if not mine
            else "more than one sipline line: pass line='user@domain'"
        )
    return str(mine[0]["id"])
