"""MemantoAgent: a LiveKit `Agent` with caller memory in Memanto, used the way
Memanto's own voice integration uses it.

- At the start of the call it loads what Memanto keeps about the caller (their
  newest memories and the ones that match a profile query, together), once,
  in the background while the agent greets them. Every reply gets those notes
  with no further wait, so memory adds no time to a turn once they are in.
- With `memory_per_turn=True` it also searches by what the caller just said,
  for agents whose callers keep a lot of memory.
- When the call ends, Memanto reads the call and keeps what is worth keeping
  as typed memories (preferences, open issues, commitments), told what the
  caller already has so it does not keep it twice. Turns are not saved one by
  one, and a call where the caller said next to nothing keeps nothing.
"""

from __future__ import annotations

import asyncio
import collections
import uuid
from typing import Any

from livekit.agents import llm

from shipvoice.memory import MemoryRecord
from shipvoice.memory.agent import MemoryAgent
from shipvoice.memory.memanto import plugin

#: What the call-start search asks for, before the caller has said anything.
START_QUERY = "caller profile, preferences, open issues and commitments"
#: How many memories the call starts with, from each of the two lookups.
RECALLED = 10
#: How many characters of notes the call starts with, at most.
NOTES_CHARS = 2000
#: How many memories a per-turn search adds.
PER_TURN = 5
# The most turns, and characters per turn, sent to Memanto to read at the end:
# the last ones, as the end of a call holds what was agreed.
TURNS = 60
TURN_CHARS = 2000
# A call where the caller said fewer characters than this keeps nothing.
MIN_CALLER_CHARS = 20


def _line(record: MemoryRecord) -> str:
    kind = (record.metadata or {}).get("type") or "memory"
    date = str((record.metadata or {}).get("created_at") or "")[:10]
    return f"- [{kind}] {record.text}" + (f" ({date})" if date else "")


class MemantoAgent(MemoryAgent):
    """A drop-in for LiveKit's `Agent`, with caller memory in Memanto.

    Takes every `Agent` argument. The key is `SHIPVOICE_MEMANTO_KEY` (or
    `memory_key=`) and `SHIPVOICE_MEMANTO_SALT` is the secret that turns phone
    numbers into tags. `SHIPVOICE_MEMANTO_AGENT` names the Memanto agent this
    business's callers share (default `shipvoice`), `SHIPVOICE_MEMANTO_URL`
    points elsewhere than Memanto Cloud, and `SHIPVOICE_MEMANTO_SCOPE` keeps two
    businesses on one agent apart. `memory_per_turn=True` also searches by
    each thing the caller says.
    """

    plugin = plugin
    service = "Memanto"

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._said: collections.deque[dict[str, str]] = collections.deque(maxlen=TURNS)
        self._known: list[MemoryRecord] = []
        self._learned = False
        self.call_id = uuid.uuid4().hex[:16]

    def _heard(self, role: str, text: str) -> None:
        self._said.append({"role": role, "content": text[:TURN_CHARS]})

    async def _load(self, user: str) -> str | None:
        """The caller's notes for the whole call, loaded once."""
        newest, matching = await asyncio.gather(
            self.store.recent(user, RECALLED),
            self.store.search(user, START_QUERY, RECALLED),
        )
        seen: dict[str, MemoryRecord] = {}
        for record in [*newest, *matching]:
            seen.setdefault(record.id, record)
        self._known = sorted(
            seen.values(),
            key=lambda r: str((r.metadata or {}).get("created_at") or ""),
            reverse=True,
        )
        # Two groups, profile matches first, so neither crowds out the other.
        shown = {r.id for r in matching}
        groups = [list(matching), [r for r in newest if r.id not in shown]]
        blocks: list[str] = []
        room = NOTES_CHARS
        for group in groups:
            lines: list[str] = []
            for record in group:
                line = _line(record)
                if len(line) + 1 > room:
                    break
                lines.append(line)
                room -= len(line) + 1
            if lines:
                blocks.append("\n".join(lines))
        return "\n\n".join(blocks) or None

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        # Turns are not saved one by one: Memanto reads the call at the end.
        if new_message.text_content:
            self._heard("user", new_message.text_content)
        await super().on_user_turn_completed(turn_ctx, new_message)

    async def _search(self, user: str, text: str) -> str | None:
        known = {r.id for r in self._known}
        hits = await self.store.search(user, text, PER_TURN)
        return "\n".join(_line(h) for h in hits if h.text and h.id not in known)

    async def _reply(self, user: str, text: str) -> None:
        self._heard("assistant", text)

    async def learn(self) -> int:
        """Have Memanto read this call and keep what it finds as the caller's
        memories. Runs once; returns how many were kept."""
        user = self.memory_user()
        if self._learned or user is None:
            return 0
        said = sum(len(m["content"]) for m in self._said if m["role"] == "user")
        if said < MIN_CALLER_CHARS:
            return 0
        self._learned = True
        if self._start is not None:
            await asyncio.wait({self._start})  # so `already` is complete
        already = [r.text for r in self._known if r.text]
        found = await self.store.extract(list(self._said), already=already)
        return int(await self.store.remember_many(user, found, call=self.call_id))

    async def on_exit(self) -> None:
        self._later(self.learn())
        await super().on_exit()
