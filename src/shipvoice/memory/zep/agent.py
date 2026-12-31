"""ZepAgent: a LiveKit `Agent` that keeps each call as a Zep thread and brings
back the facts Zep knows about the caller in every reply.

Each caller turn and each of the agent's replies goes to the call's thread in
the background, as Zep's own LiveKit guide does (one thread per call, on the
caller's own Zep user). What Zep knows about the caller is read once when the
call starts, as facts from their graph, so replies do not wait on it. With
`memory_per_turn=True` each reply also searches the caller's graph by what they
just said. That search only reads: a turn is written to the thread once it is
confirmed, never from an early draft of the reply.
"""

from __future__ import annotations

import asyncio
from typing import Any

from shipvoice.memory.agent import MemoryAgent
from shipvoice.memory.zep import MESSAGE_CHARS, plugin

#: What the call-start search asks Zep's graph, before the caller says anything.
START_QUERY = "caller profile, preferences, open issues and commitments"
#: How many facts the call starts with.
LOADED = 10
#: How many facts a per-turn search brings back, and its longest query.
RECALLED = 5
QUERY_CHARS = 400


class ZepAgent(MemoryAgent):
    """A drop-in for LiveKit's `Agent`, with caller memory in Zep.

    Takes every `Agent` argument. The key is `SHIPVOICE_ZEP_KEY` (or
    `memory_key=`); `SHIPVOICE_ZEP_URL` points at a self-hosted Zep and
    `SHIPVOICE_ZEP_SCOPE` keeps two businesses on one account apart. A builder
    who keeps Zep's user UUIDs passes `user_uuid=` to skip Zep's lookup.
    """

    plugin = plugin
    service = "Zep"

    def __init__(self, *, user_uuid: str | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._user_uuid = user_uuid
        self._thread: str | None = None
        # Messages go to the thread one at a time, in the order they were said.
        self._writing = asyncio.Lock()

    async def _thread_for(self, user: str) -> str:
        if self._thread is None:
            person = await self.store.person(user, user_uuid=self._user_uuid)
            thread = await self.store.client.thread.create(user_uuid=person.user_uuid)
            self._thread = str(thread.uuid_)
        return self._thread

    async def _add(self, user: str, role: str, text: str) -> Any:
        from zep_cloud import AddMessage

        async with self._writing:
            thread = await self._thread_for(user)
            return await self.store.client.thread.add_messages(
                thread,
                messages=[AddMessage(role=role, content=text[:MESSAGE_CHARS])],
            )

    async def _load(self, user: str) -> str | None:
        person = await self.store.person(user, user_uuid=self._user_uuid)
        page = await self.store.client.graph.search_edges(
            person.graph_uuid, query=START_QUERY, page_size=LOADED
        )
        facts = [self.store._to_record(e) for e in (page.items or [])]
        lines = [f"- {fact.text}" for fact in facts if fact.text]
        return "\n".join(lines) or None

    async def _save(self, user: str, text: str) -> None:
        await self._add(user, "user", text)

    async def _search(self, user: str, text: str) -> str | None:
        person = await self.store.person(user, user_uuid=self._user_uuid)
        page = await self.store.client.graph.search_edges(
            person.graph_uuid, query=text[:QUERY_CHARS], page_size=RECALLED
        )
        facts = [self.store._to_record(e) for e in (page.items or [])]
        return "\n".join(f"- {fact.text}" for fact in facts if fact.text) or None

    async def _reply(self, user: str, text: str) -> None:
        await self._add(user, "assistant", text)
