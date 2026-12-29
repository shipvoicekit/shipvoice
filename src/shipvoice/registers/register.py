"""``Register``: a LiveKit LLM that speaks in your register.

    session = AgentSession(stt=..., llm=Register("openai/gpt-4.1-mini"), tts=...)

It wraps another LLM, the way LiveKit's ``llm.FallbackAdapter`` does, and changes
only what that LLM is sent and what it says: each request gets the rules and this
reply's moment note, and each reply loses its topic marker. The conversation the
session keeps is never changed.

Works with an STT, LLM and TTS pipeline. A speech-to-speech model has no reply to
read or clean: put ``written_rules(...)`` in its agent's instructions instead.
"""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import AsyncIterable, Iterable, Mapping
from typing import Any, ClassVar

from livekit.agents import llm
from livekit.agents.types import (
    DEFAULT_API_CONNECT_OPTIONS,
    NOT_GIVEN,
    APIConnectOptions,
    NotGivenOr,
)
from livekit.agents.utils import is_given

from .call import OnMoment, RegisterCall, Reply
from .settings import Moment, Rules, Topic

_REALTIME = (
    "Registers need an STT, LLM and TTS pipeline: {name} is a speech-to-speech"
    " model, whose replies cannot be read or cleaned. Put the written rules in the"
    " agent's instructions instead: instructions=... + written_rules(...)."
)


def written_rules(
    *,
    channel: str | None = None,
    caller: str | None = None,
    channels: Mapping[str, str] | None = None,
    callers: Mapping[str, str] | None = None,
    topics: Mapping[str, Topic] | Iterable[Topic] | None = None,
    moments: Mapping[str, str | Moment] | Iterable[Moment] | None = None,
) -> str:
    """The rules as plain instructions, for a speech-to-speech model: no topic
    marker, no per-reply moments and no record, only the written rules."""
    rules = Rules.build(
        channel=channel,
        caller=caller,
        channels=channels,
        callers=callers,
        topics=topics,
        moments=moments,
    )
    return RegisterCall(rules).instructions(marker=False)


class Register(llm.LLM[Any]):
    """An LLM that speaks to this caller, about this topic, in this moment.

    ``model``: a LiveKit Inference model string, such as "openai/gpt-4.1-mini",
    or any ``llm.LLM``. With no other argument it uses a small starter set of
    rules. ``caller`` and ``channel`` name this call's entries in ``callers`` and
    ``channels``; ``topics`` and ``moments`` replace the starter ones.

    ``decision_model``: an optional LiveKit ``llm.DecisionModel``, recommended,
    since the English phrases miss most upset callers. A reply waits for it at
    most 0.2 seconds. ``tone``: read voice profiles that ``hear`` gets from the
    speech-to-text.

    One ``Register`` is one call. An agent with its own ``llm=`` needs that one
    wrapped too. ``attach(session)`` records each reply the caller hears in
    ``replies``.
    """

    def __init__(
        self,
        model: str | llm.LLM[Any],
        *,
        channel: str | None = None,
        caller: str | None = None,
        channels: Mapping[str, str] | None = None,
        callers: Mapping[str, str] | None = None,
        topics: Mapping[str, Topic] | Iterable[Topic] | None = None,
        moments: Mapping[str, str | Moment] | Iterable[Moment] | None = None,
        decision_model: llm.DecisionModel | None = None,
        tone: bool = False,
    ) -> None:
        if isinstance(model, llm.RealtimeModel):
            raise TypeError(_REALTIME.format(name=type(model).__name__))
        if isinstance(model, str):
            from livekit.agents import inference

            model = inference.LLM(model)
        if not isinstance(model, llm.LLM):
            raise TypeError("Register wraps a model string or a LiveKit llm.LLM")
        super().__init__()
        self._llm = model
        self.call = RegisterCall(
            Rules.build(
                channel=channel,
                caller=caller,
                channels=channels,
                callers=callers,
                topics=topics,
                moments=moments,
            ),
            decision_model=decision_model,
            tone=tone,
        )
        self._llm.on("metrics_collected", self._forward_metrics)

    @property
    def wrapped(self) -> llm.LLM[Any]:
        """The wrapped LLM."""
        return self._llm

    @property
    def model(self) -> str:
        return self._llm.model

    @property
    def provider(self) -> str:
        return self._llm.provider

    @property
    def replies(self) -> list[Reply]:
        """Each reply the caller heard, once ``attach`` is called."""
        return self.call.replies

    def attach(self, session: Any) -> None:
        """Records each reply the caller hears, from the session's events, and lets
        ``on_moment`` run."""
        self.call.attach(session)

    def on_moment(self, name: str, callback: OnMoment) -> None:
        """Calls ``callback`` with the ``Turn`` when a caller message shows this
        moment, once per message. Needs ``attach(session)``.

            register.on_moment("wants_person", lambda turn: session.update_agent(...))

        See ``RegisterCall.on_moment`` for running an ``AgentTask`` from it."""
        self.call.on_moment(name, callback)

    def hear(self, event: Any) -> None:
        """Reads a final transcript's voice profile, when ``tone`` is on. Call it
        from the agent's ``stt_node``."""
        self.call.hear(event)

    def quiet(self) -> str:
        """Instructions for checking in on a caller who has gone quiet."""
        return self.call.quiet()

    def instructions(self) -> str:
        """The rules block each request gets."""
        return self.call.instructions()

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool] | None = None,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        parallel_tool_calls: NotGivenOr[bool] = NOT_GIVEN,
        tool_choice: NotGivenOr[llm.ToolChoice] = NOT_GIVEN,
        extra_kwargs: NotGivenOr[dict[str, Any]] = NOT_GIVEN,
        response_format: NotGivenOr[Any] = NOT_GIVEN,
    ) -> llm.LLMStream:
        return _RegisterStream(
            self,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options,
            parallel_tool_calls=parallel_tool_calls,
            tool_choice=tool_choice,
            extra_kwargs=extra_kwargs,
            response_format=response_format,
        )

    def prewarm(self, *, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._llm.prewarm(loop=loop)

    async def aclose(self) -> None:
        self._llm.off("metrics_collected", self._forward_metrics)
        await self._llm.aclose()

    def _forward_metrics(self, *args: Any, **kwargs: Any) -> None:
        self.emit("metrics_collected", *args, **kwargs)


class _RegisterStream(llm.LLMStream):
    # The wrapped model's own request spans and metrics stand for this request.
    _llm_request_span_name: ClassVar[str] = "llm_register"
    _llm_attempt_span_name: ClassVar[str | None] = None
    _genai_operation_name: ClassVar[str | None] = None

    def __init__(
        self,
        owner: Register,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        conn_options: APIConnectOptions,
        parallel_tool_calls: NotGivenOr[bool],
        tool_choice: NotGivenOr[llm.ToolChoice],
        extra_kwargs: NotGivenOr[dict[str, Any]],
        response_format: NotGivenOr[Any],
    ) -> None:
        # The wrapped model retries; this stream does not retry again.
        super().__init__(
            owner,
            chat_ctx=chat_ctx,
            tools=tools,
            conn_options=dataclasses.replace(conn_options, max_retry=0),
        )
        self._owner = owner
        self._inner_options = conn_options
        self._parallel_tool_calls = parallel_tool_calls
        self._tool_choice = tool_choice
        self._extra_kwargs = extra_kwargs
        self._response_format = response_format

    async def _run(self) -> None:
        call = self._owner.call
        chat_ctx, turn = await call.prepare(self._chat_ctx)
        extra: dict[str, Any] = {}
        if is_given(self._response_format):
            extra["response_format"] = self._response_format
        async with self._owner.wrapped.chat(
            chat_ctx=chat_ctx,
            tools=self._tools,
            conn_options=self._inner_options,
            parallel_tool_calls=self._parallel_tool_calls,
            tool_choice=self._tool_choice,
            extra_kwargs=self._extra_kwargs,
            **extra,
        ) as stream:
            async for chunk in call.clean(stream, turn):
                self._event_ch.send_nowait(chunk)

    async def _metrics_monitor_task(
        self, event_aiter: AsyncIterable[llm.ChatChunk]
    ) -> None:
        async for _ in event_aiter:
            pass
