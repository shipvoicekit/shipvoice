"""Stand-ins for the models a call would use; everything else is LiveKit's own code."""

from __future__ import annotations

import asyncio
from typing import Any

from livekit.agents import llm
from livekit.agents.llm import ChatChunk, ChoiceDelta
from livekit.agents.llm.decisions import (
    DecisionCapabilities,
    DecisionModel,
    DecisionResponse,
    ProbabilityResult,
)


class ScriptedLLM(llm.LLM):
    """Replies with the next scripted reply, split into the given chunks, and keeps
    every conversation it was sent."""

    def __init__(self, *replies: list[str]) -> None:
        super().__init__()
        self.replies = list(replies)
        self.seen: list[llm.ChatContext] = []

    @property
    def model(self) -> str:
        return "scripted"

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: Any = None,
        conn_options: Any = None,
        **_: Any,
    ) -> llm.LLMStream:
        from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS

        self.seen.append(chat_ctx.copy())
        parts = self.replies.pop(0) if self.replies else ["Okay."]
        return _Stream(
            self,
            parts,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options or DEFAULT_API_CONNECT_OPTIONS,
        )


class _Stream(llm.LLMStream):
    def __init__(self, owner: ScriptedLLM, parts: list[str], **kwargs: Any) -> None:
        super().__init__(owner, **kwargs)
        self._parts = parts

    async def _run(self) -> None:
        for part in self._parts:
            self._event_ch.send_nowait(
                ChatChunk(id="1", delta=ChoiceDelta(role="assistant", content=part))
            )


class Recorded(DecisionModel):
    """Answers each question with the probability it was recorded with."""

    def __init__(
        self, results: dict[str, float], *, wait: float = 0.0, fail: bool = False
    ) -> None:
        super().__init__(
            capabilities=DecisionCapabilities(decision_kinds=["probability"])
        )
        self.results = results
        self.wait = wait
        self.fail = fail
        self.asked: list[tuple[str, list[str]]] = []

    async def _evaluate_impl(
        self, *, input: Any, decisions: Any, conn_options: Any, **_: Any
    ) -> DecisionResponse:
        self.asked.append((input, sorted(decisions)))
        if self.wait:
            await asyncio.sleep(self.wait)
        if self.fail:
            raise RuntimeError("no decision model here")
        return DecisionResponse(
            results={
                k: ProbabilityResult(value=v)
                for k, v in self.results.items()
                if k in decisions
            },
            model="recorded",
            provider="test",
        )
