"""Mem0Agent: a LiveKit `Agent` that keeps each caller's turns in Mem0 and
brings back what it knows about them before every reply.

It follows Mem0's own LiveKit guide (https://docs.mem0.ai/integrations/livekit):
each caller turn is searched against and added to Mem0. Here the user id is the
caller's own number, the add runs in the background, and only the search holds
up the reply.
"""

from __future__ import annotations

from shipvoice.memory.agent import MemoryAgent
from shipvoice.memory.mem0 import plugin

# How many memories come back before a reply.
RECALLED = 5


class Mem0Agent(MemoryAgent):
    """A drop-in for LiveKit's `Agent`, with caller memory in Mem0.

    Takes every `Agent` argument. The key is `SHIPVOICE_MEM0_KEY` (or
    `memory_key=`); `SHIPVOICE_MEM0_URL` points at a self-hosted Mem0 and
    `SHIPVOICE_MEM0_SCOPE` keeps two businesses on one account apart.
    """

    plugin = plugin
    service = "Mem0"

    async def _turn(self, user: str, text: str) -> str | None:
        self._later(self.store.add(user, text))
        hits = await self.store.search(user, text, limit=RECALLED)
        lines = [f"- {hit.text}" for hit in hits if hit.text]
        return "\n".join(lines) or None
