"""Mem0Agent: a LiveKit `Agent` that keeps each caller's turns in Mem0 and
brings back what it knows about them before every reply.

Each caller turn is added to Mem0 in the background, as Mem0's own LiveKit
guide (https://docs.mem0.ai/integrations/livekit) does. What Mem0 knows about
the caller is read once when the call starts (their profile, open issues and
commitments, and their latest memories), so replies do not wait on it; with
`memory_per_turn=True` each turn is also searched, as in Mem0's guide. The user
id is the caller's own number.
"""

from __future__ import annotations

import asyncio

from shipvoice.memory import MemoryRecord
from shipvoice.memory.agent import MemoryAgent
from shipvoice.memory.mem0 import plugin

#: What the call-start search asks for, before the caller has said anything.
START_QUERY = "caller profile, preferences, open issues and commitments"
#: How many memories the call starts with, from each of the two lookups.
LOADED = 10
# How many memories a per-turn search brings back.
RECALLED = 5


def _lines(records: list[MemoryRecord]) -> str | None:
    seen: dict[str, str] = {}
    for record in records:
        if record.text:
            seen.setdefault(record.id or record.text, f"- {record.text}")
    return "\n".join(seen.values()) or None


class Mem0Agent(MemoryAgent):
    """A drop-in for LiveKit's `Agent`, with caller memory in Mem0.

    Takes every `Agent` argument. The key is `SHIPVOICE_MEM0_KEY` (or
    `memory_key=`); `SHIPVOICE_MEM0_URL` points at a self-hosted Mem0 and
    `SHIPVOICE_MEM0_SCOPE` keeps two businesses on one account apart.
    """

    plugin = plugin
    service = "Mem0"

    async def _load(self, user: str) -> str | None:
        matching, latest = await asyncio.gather(
            self.store.search(user, START_QUERY, limit=LOADED),
            self.store.get_all(user, limit=LOADED),
        )
        # Two groups, so the latest memories keep their place in the notes.
        shown = {r.id or r.text for r in matching}
        rest = [r for r in latest if (r.id or r.text) not in shown]
        return "\n\n".join(filter(None, [_lines(matching), _lines(rest)])) or None

    async def _save(self, user: str, text: str) -> None:
        await self.store.add(user, text)

    async def _search(self, user: str, text: str) -> str | None:
        return _lines(await self.store.search(user, text, limit=RECALLED))
