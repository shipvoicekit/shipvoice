"""Where new workers come from: Modal or Cloudflare Containers; another host is another
``Provider``."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class Provider(Protocol):
    """Starts one worker. The worker reads ``SHIPVOICE_AUTOSCALE_ID`` as its id, reports
    itself as booting until it registers with LiveKit, and stops itself when asked, so a
    provider only ever starts workers."""

    name: str

    async def spawn(self, worker_id: str) -> None: ...


class NoProvider:
    """Reports and the seat rule only: nothing is started (a fixed fleet, or local runs)."""

    name = "none"

    async def spawn(self, worker_id: str) -> None:
        return None
