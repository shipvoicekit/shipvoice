"""KnowledgeAgent: a LiveKit `Agent` that searches your knowledge before every
reply, with no tool call.

    from shipvoice.knowledge.agent import KnowledgeAgent

    agent = KnowledgeAgent(instructions="You help callers.", knowledge=knowledge)

Why not the search tool? On a call the model often answers without calling it:
in our test, with gpt-4.1-mini, it skipped the tool on 30 of 42 questions. And
why not `on_user_turn_completed`, where LiveKit's own retrieval example adds
it? LiveKit starts drafting the reply before the caller has finished (its early
"preemptive" reply, on by default), and keeps that draft only if the chat is
unchanged when the turn completes. Adding passages there changes it, so the
draft is thrown away on every turn. This agent searches inside `llm_node`
instead: the search runs as part of drafting, the draft is kept, and the
passages reach only the model, never the saved chat. In that test (one model,
14 documents, typed questions, Moss) it was right on 42 of 42 questions, with
a median reply of 1.34 s against 1.74 s for the turn hook.

When the agent takes the call it starts getting each database ready (Moss
downloads its index), so the first search doesn't pay for it. The search uses
the caller's last words. It waits at most `knowledge_wait` seconds; a slower
or failing database means that reply goes without knowledge, and the call
carries on. A second pass of the model on the same turn, after a tool call,
reuses the first search instead of searching again. Logs name a failure's
type, never what the caller said.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import AsyncIterable, Sequence
from typing import Any

from livekit.agents import Agent, ModelSettings, llm

from shipvoice.knowledge import Knowledge, Passage

log = logging.getLogger("shipvoice.knowledge")

#: How long a reply waits for the search, in seconds.
WAIT = 1.5
#: How long the first reply waits for a load started when the call began. Past
#: it the reply goes on without passages and the load carries on.
LOAD_WAIT = 2.5
#: What the model is told when a search fails or is too slow, so it does not
#: answer from nothing.
SEARCH_FAILED = (
    "The knowledge search failed or was too slow for this question. Do not "
    "guess an answer from memory: say you can't check that right now, and offer "
    "to have a person follow up."
)
#: The most characters of the caller's words a search uses.
QUERY_CHARS = 500


def _last_user(chat_ctx: llm.ChatContext) -> tuple[int, str] | None:
    """The position and text of the caller's last message, if any."""
    for i in range(len(chat_ctx.items) - 1, -1, -1):
        item = chat_ctx.items[i]
        if isinstance(item, llm.ChatMessage) and item.role == "user":
            return i, (item.text_content or "").strip()
    return None


class KnowledgeAgent(Agent):
    """A LiveKit `Agent` that brings matching passages into every reply."""

    def __init__(
        self,
        *,
        instructions: Any,
        knowledge: Knowledge | Sequence[Knowledge],
        knowledge_wait: float = WAIT,
        knowledge_tool: bool = False,
        tools: list[Any] | None = None,
        **kwargs: Any,
    ) -> None:
        """`knowledge_tool` also gives the model the search tool, for a second
        look in other words."""
        self.knowledge = (
            [knowledge] if isinstance(knowledge, Knowledge) else list(knowledge)
        )
        if not self.knowledge:
            raise ValueError("KnowledgeAgent needs at least one Knowledge")
        self._wait = knowledge_wait
        extra = [t for k in self.knowledge for t in k.tools()] if knowledge_tool else []
        super().__init__(
            instructions=instructions, tools=[*(tools or []), *extra], **kwargs
        )
        # The last search: the caller's words and what came back.
        self._last: tuple[str, str | None] | None = None
        # Each knowledge's load, started when the agent takes the call.
        self._loading: dict[int, asyncio.Task[None]] = {}

    async def on_enter(self) -> None:
        """Start getting every database ready, without holding up the
        greeting: Moss downloads its index here."""
        self._loading = {id(k): asyncio.create_task(k.load()) for k in self.knowledge}
        await super().on_enter()

    async def reference(self, text: str) -> str | None:
        """What every knowledge finds for these words, as the model reads it;
        SEARCH_FAILED when nothing was found because a search failed or was too
        slow; or None when nothing matches."""
        text = text[:QUERY_CHARS]
        if self._last is not None and self._last[0] == text:
            return self._last[1]
        found = await asyncio.gather(*(self._search(k, text) for k in self.knowledge))
        parts = [
            k.reference(p) for k, p in zip(self.knowledge, found, strict=True) if p
        ]
        if not parts and any(p is None for p in found):
            return SEARCH_FAILED  # not kept: the next try may work
        notes = "\n\n".join(parts) or None
        self._last = (text, notes)
        return notes

    async def _loaded(self, knowledge: Knowledge) -> bool:
        """Wait for the load started in on_enter, at most LOAD_WAIT; it doesn't
        count against `knowledge_wait`. False when it is still running: the
        reply goes on without this knowledge and the load carries on. A load
        that failed lets the search go on and load by itself."""
        loading = self._loading.get(id(knowledge))
        if loading is None:
            return True
        try:
            await asyncio.wait_for(asyncio.shield(loading), LOAD_WAIT)
        except TimeoutError:
            log.warning(
                "%s knowledge is still loading after %ss; replying without it",
                knowledge.source.name,
                LOAD_WAIT,
            )
            return False
        except Exception as error:
            log.warning(
                "%s knowledge did not load ahead (%s)",
                knowledge.source.name,
                type(error).__name__,
            )
        self._loading.pop(id(knowledge), None)
        return True

    async def _search(self, knowledge: Knowledge, text: str) -> list[Passage] | None:
        """The passages for these words, or None when the search failed or
        was too slow."""
        try:
            if not await self._loaded(knowledge):
                return None
            return await asyncio.wait_for(knowledge.search(text), self._wait)
        except TimeoutError:
            log.warning(
                "%s knowledge took over %ss; replying without it",
                knowledge.source.name,
                self._wait,
            )
        except Exception as error:  # never break the call
            log.warning(
                "%s knowledge search failed (%s); replying without it",
                knowledge.source.name,
                type(error).__name__,
            )
        return None

    async def _with_reference(self, chat_ctx: llm.ChatContext) -> llm.ChatContext:
        """A copy of the chat with the passages right after the caller's last
        message, or the chat itself when there is nothing to add."""
        last = _last_user(chat_ctx)
        if last is None or not last[1]:
            return chat_ctx
        notes = await self.reference(last[1])
        if not notes:
            return chat_ctx
        ctx = chat_ctx.copy()
        ctx.items.insert(
            last[0] + 1, llm.ChatMessage(role="assistant", content=[notes])
        )
        return ctx

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> AsyncIterable[Any]:
        chat_ctx = await self._with_reference(chat_ctx)
        out: Any = super().llm_node(chat_ctx, tools, model_settings)
        if inspect.isawaitable(out):
            out = await out
        if isinstance(out, AsyncIterable):
            async for chunk in out:
                yield chunk
        elif out is not None:
            yield out


__all__ = ["KnowledgeAgent"]
