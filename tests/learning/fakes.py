"""A stand-in model that replies with what it was told to, and keeps what it was sent."""

from __future__ import annotations

from typing import Any

from livekit.agents import llm
from livekit.agents.llm import ChatChunk, ChoiceDelta


class Replies(llm.LLM):
    def __init__(self, *replies: str) -> None:
        super().__init__()
        self.replies = list(replies)
        self.seen: list[str] = []

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: Any = None,
        conn_options: Any = None,
        **_: Any,
    ) -> llm.LLMStream:
        from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS

        self.seen.append("\n".join(m.text_content or "" for m in chat_ctx.messages()))
        reply = self.replies.pop(0) if self.replies else "{}"
        return _Stream(
            self,
            reply,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options or DEFAULT_API_CONNECT_OPTIONS,
        )


class _Stream(llm.LLMStream):
    def __init__(self, owner: Replies, reply: str, **kwargs: Any) -> None:
        super().__init__(owner, **kwargs)
        self._reply = reply

    async def _run(self) -> None:
        # In two pieces, as a real model streams it.
        half = len(self._reply) // 2
        for part in (self._reply[:half], self._reply[half:]):
            self._event_ch.send_nowait(
                ChatChunk(id="1", delta=ChoiceDelta(role="assistant", content=part))
            )
