"""MemantoAgent: a LiveKit `Agent` that brings back what Memanto knows about the
caller before every reply, and when the call ends lets Memanto read the call
and keep what is worth keeping, as typed memories (facts, preferences,
commitments and the like), not the whole transcript.

It follows Memanto's own voice integration: recall during the call, extraction
at the end. Turns are not saved one by one, so nothing is written while the
caller talks, and a call that ends before anything was said keeps nothing.
"""

from __future__ import annotations

from typing import Any

from shipvoice.memory.agent import MemoryAgent
from shipvoice.memory.memanto import plugin

# How many memories come back before a reply.
RECALLED = 5
# The most turns, and characters per turn, sent to Memanto to read at the end.
TURNS = 60
TURN_CHARS = 2000


class MemantoAgent(MemoryAgent):
    """A drop-in for LiveKit's `Agent`, with caller memory in Memanto.

    Takes every `Agent` argument. The key is `SHIPVOICE_MEMANTO_KEY` (or
    `memory_key=`); `SHIPVOICE_MEMANTO_AGENT` names the Memanto agent this
    business's callers share (default `shipvoice`), `SHIPVOICE_MEMANTO_URL`
    points elsewhere than Memanto Cloud, and `SHIPVOICE_MEMANTO_SCOPE` keeps two
    businesses on one agent apart.
    """

    plugin = plugin
    service = "Memanto"

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._said: list[dict[str, str]] = []
        self._learned = False

    def _heard(self, role: str, text: str) -> None:
        if len(self._said) < TURNS:
            self._said.append({"role": role, "content": text[:TURN_CHARS]})

    async def _turn(self, user: str, text: str) -> str | None:
        self._heard("user", text)
        hits = await self.store.search(user, text, limit=RECALLED)
        lines = [f"- {hit.text}" for hit in hits if hit.text]
        return "\n".join(lines) or None

    async def _reply(self, user: str, text: str) -> None:
        self._heard("assistant", text)

    async def learn(self) -> int:
        """Have Memanto read this call and keep what it finds as the caller's
        memories. Runs once; returns how many were kept."""
        user = self.memory_user()
        if self._learned or user is None:
            return 0
        if not any(m["role"] == "user" for m in self._said):
            return 0
        self._learned = True
        found = await self.store.extract(list(self._said))
        return int(await self.store.remember_many(user, found))

    async def on_exit(self) -> None:
        self._later(self.learn())
        await super().on_exit()
