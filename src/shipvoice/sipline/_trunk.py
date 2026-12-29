"""Keep one LiveKit inbound trunk's allowed addresses in step with our public address (optional).

On a host whose public IP changes on every deploy (Railway without static IPs, for example), a
LiveKit trunk limited to one address stops accepting calls after a redeploy. TrunkAllowList adds
our current public address to the trunk and, once an address we added ourselves has not been seen
for stale_after seconds, takes it off again. It never touches an address it did not add, and never
leaves the list empty (an empty list opens the trunk to anyone).

What we added is kept in the trunk's metadata as JSON under "sipline_added", so the next container
knows which addresses it may drop. If the trunk's metadata is not JSON (your own text), it is left
alone and only this process's memory is used: then stale addresses are not dropped across deploys.

Needs the livekit-api package and LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Protocol

KEY = "sipline_added"


class Trunks(Protocol):
    async def get(
        self, trunk_id: str
    ) -> tuple[list[str], str]: ...  # (allowed_addresses, metadata)

    async def set(
        self, trunk_id: str, addresses: list[str], metadata: str | None
    ) -> None: ...


class LiveKitTrunks:
    """Trunks backed by the official livekit-api package. Opens a client per call (rare: about once
    per registration renewal), so no session outlives the event loop."""

    def __init__(self, url: str = "", key: str = "", secret: str = "") -> None:
        self.url = url or os.environ.get("LIVEKIT_URL", "")
        self.key = key or os.environ.get("LIVEKIT_API_KEY", "")
        self.secret = secret or os.environ.get("LIVEKIT_API_SECRET", "")

    def _client(self) -> tuple[Any, Any]:
        if not (self.url and self.key and self.secret):
            raise RuntimeError(
                "LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET must be set to update the trunk"
            )
        try:
            from livekit import api
        except ImportError as e:
            raise RuntimeError("install livekit-api to update the LiveKit trunk") from e
        return api, api.LiveKitAPI(self.url, self.key, self.secret)

    async def get(self, trunk_id: str) -> tuple[list[str], str]:
        api, lk = self._client()
        try:
            r = await lk.sip.list_inbound_trunk(
                api.ListSIPInboundTrunkRequest(trunk_ids=[trunk_id])
            )
        finally:
            await lk.aclose()
        items = [t for t in r.items if t.sip_trunk_id == trunk_id]
        if not items:
            raise LookupError(f"LiveKit inbound trunk {trunk_id} not found")
        return list(items[0].allowed_addresses), items[0].metadata

    async def set(
        self, trunk_id: str, addresses: list[str], metadata: str | None
    ) -> None:
        _, lk = self._client()
        try:
            await lk.sip.update_inbound_trunk_fields(
                trunk_id, allowed_addresses=addresses, metadata=metadata
            )
        finally:
            await lk.aclose()


class TrunkAllowList:
    def __init__(
        self, trunk_id: str, trunks: Trunks, stale_after: float = 1800.0
    ) -> None:
        if not trunk_id:
            raise ValueError("trunk_id is required")
        self.trunk_id = trunk_id
        self.trunks = trunks
        self.stale_after = stale_after
        self._memory: dict[
            str, float
        ] = {}  # used when the metadata is not ours to write

    async def sync(self, ip: str) -> dict[str, Any]:
        """Make sure ip/32 is allowed; drop our own stale entries. Returns what it did."""
        cidr = f"{ip}/32"
        now = time.time()
        current, metadata = await self.trunks.get(self.trunk_id)
        meta, writable = _parse(metadata)
        ours: dict[str, float] = (
            dict(meta.get(KEY, {})) if writable else dict(self._memory)
        )
        was_empty = not current
        before_ours = dict(ours)
        ours[cidr] = now
        addresses = list(current)
        if cidr not in addresses:
            addresses.append(cidr)
        dropped = []
        for c, seen in sorted(ours.items()):
            if c != cidr and now - seen > self.stale_after:
                del ours[c]
                if (
                    c in addresses and len(addresses) > 1
                ):  # never empty (cidr is always there anyway)
                    addresses.remove(c)
                    dropped.append(c)
        # Write when the list changed, or our own timestamp is getting old (others judge staleness by it).
        refresh = now - before_ours.get(cidr, 0) > self.stale_after / 3
        changed = addresses != current or (
            writable and (refresh or set(before_ours) != set(ours))
        )
        if changed:
            assert addresses, "never write an empty allow-list"
            new_meta = None
            if writable:
                meta[KEY] = {c: round(t) for c, t in ours.items()}
                new_meta = json.dumps(meta, separators=(",", ":"))
            await self.trunks.set(self.trunk_id, addresses, new_meta)
        if not writable:
            self._memory = ours
        return {
            "allowed": addresses,
            "added": cidr if cidr not in current else None,
            "dropped": dropped,
            "was_open": was_empty,
            "updated": changed,
            "metadata_ours": writable,
        }


def _parse(metadata: str) -> tuple[dict[str, Any], bool]:
    if not metadata:
        return {}, True
    try:
        m = json.loads(metadata)
    except ValueError:
        return {}, False
    return (m, True) if isinstance(m, dict) else ({}, False)
