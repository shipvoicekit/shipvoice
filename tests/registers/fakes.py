"""Stand-ins for the models a call would use; everything else is LiveKit's own code."""

from __future__ import annotations

import asyncio
from typing import Any

from livekit.agents import llm
from livekit.agents.llm import ChatChunk, ChoiceDelta, FunctionToolCall
from livekit.agents.llm.decisions import (
    DecisionCapabilities,
    DecisionModel,
    DecisionResponse,
    ProbabilityResult,
)

Part = str | FunctionToolCall


class ScriptedLLM(llm.LLM):
    """Replies with the next scripted reply, split into the given chunks (text, or a
    tool call), and keeps every conversation and option it was sent."""

    def __init__(self, *replies: list[Part]) -> None:
        super().__init__()
        self.replies = list(replies)
        self.seen: list[llm.ChatContext] = []
        self.sent: list[dict[str, Any]] = []
        self.prewarmed = 0
        self.closed = 0

    @property
    def model(self) -> str:
        return "scripted"

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: Any = None,
        conn_options: Any = None,
        **options: Any,
    ) -> llm.LLMStream:
        from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS

        self.seen.append(chat_ctx.copy())
        self.sent.append({"tools": tools, "conn_options": conn_options, **options})
        parts = self.replies.pop(0) if self.replies else ["Okay."]
        return _Stream(
            self,
            parts,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options or DEFAULT_API_CONNECT_OPTIONS,
        )

    def prewarm(self, *, loop: Any = None) -> None:
        self.prewarmed += 1

    async def aclose(self) -> None:
        self.closed += 1


class _Stream(llm.LLMStream):
    def __init__(self, owner: ScriptedLLM, parts: list[Part], **kwargs: Any) -> None:
        super().__init__(owner, **kwargs)
        self._parts = parts

    async def _run(self) -> None:
        for part in self._parts:
            if isinstance(part, FunctionToolCall):
                delta = ChoiceDelta(role="assistant", tool_calls=[part])
            else:
                delta = ChoiceDelta(role="assistant", content=part)
            self._event_ch.send_nowait(ChatChunk(id="1", delta=delta))


class FailingLLM(llm.LLM):
    """Fails every try with a retryable connection error, and counts the tries."""

    def __init__(self) -> None:
        super().__init__()
        self.tries = 0

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: Any = None,
        conn_options: Any = None,
        **_: Any,
    ) -> llm.LLMStream:
        return _Failing(
            self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options
        )


class _Failing(llm.LLMStream):
    async def _run(self) -> None:
        from livekit.agents import APIConnectionError

        assert isinstance(self._llm, FailingLLM)
        self._llm.tries += 1
        raise APIConnectionError("no model here")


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
