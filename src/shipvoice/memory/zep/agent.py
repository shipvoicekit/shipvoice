"""ZepAgent: a LiveKit `Agent` that keeps each call as a Zep thread and brings
back Zep's context about the caller before every reply.

It follows Zep's own LiveKit guide on the plain zep-cloud v4 client: each caller
turn goes to the call's thread with `return_context=True`, and the agent's own
replies are added as they are spoken. One thread per call, on the caller's own
Zep user.
"""

from __future__ import annotations

import asyncio
from typing import Any

from shipvoice.memory.agent import MemoryAgent
from shipvoice.memory.zep import MESSAGE_CHARS, plugin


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

    async def _add(self, user: str, role: str, text: str, context: bool) -> Any:
        from zep_cloud import AddMessage

        async with self._writing:
            thread = await self._thread_for(user)
            extra = {"return_context": True} if context else {}
            return await self.store.client.thread.add_messages(
                thread,
                messages=[AddMessage(role=role, content=text[:MESSAGE_CHARS])],
                **extra,
            )

    async def _turn(self, user: str, text: str) -> str | None:
        result = await self._add(user, "user", text, context=True)
        return getattr(result, "context", None) or None

    async def _reply(self, user: str, text: str) -> None:
        await self._add(user, "assistant", text, context=False)
