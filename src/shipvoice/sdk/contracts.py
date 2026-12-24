"""The plugin slots, as Protocols.

A plugin fits by shape and never inherits a class of ours. Its 'slot' and
'id' are its key in the registry and its entry point name ('provider.openai').

Four slots shape a call: agent, tool, provider and channel. Four more are the
vendors behind a feature of ShipVoice Core: memory, knowledge, enhancer and
mcp. A memory vendor fills shipvoice.memory.Memory, a knowledge vendor
shipvoice.vectordb.VectorDB; the enhancer and mcp contracts are in
'shipvoice.sdk.features'.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

SLOTS = (
    "agent",
    "tool",
    "provider",
    "channel",
    "memory",
    "knowledge",
    "enhancer",
    "mcp",
)

# The slots whose plugins are one vendor behind a core feature.
FEATURE_SLOTS = ("memory", "knowledge", "enhancer", "mcp")

# The stages a provider can fill. 'realtime' stands in for stt, llm and tts.
STAGES = ("stt", "llm", "tts", "vad", "realtime")

# How a provider reaches its model. 'byo' is planned.
ROUTES = ("direct", "inference", "byo")


@runtime_checkable
class ProviderPlugin(Protocol):
    """One vendor: which stages it fills and what it needs in the environment."""

    slot: str
    id: str
    package: str
    stages: tuple[str, ...]
    credentials: tuple[str, ...]
    route: str

    def load(self) -> None:
        """Import the vendor's SDK. Core calls this on the main thread only."""
        ...

    def build(self, stage: str, model: str, **extra: Any) -> Any:
        """One STT, LLM, TTS, VAD or realtime instance for one stage."""
        ...


@runtime_checkable
class AgentPlugin(Protocol):
    """A conversation the worker can run."""

    slot: str
    id: str

    @property
    def agent_class(self) -> type:
        """The LiveKit Agent subclass. Loaded on first use, not at listing."""
        ...


@dataclass
class ToolSet:
    """What a tool plugin hands one call: the tools, and how to close them."""

    tools: list[Any] = field(default_factory=list)
    aclose: Callable[[], Coroutine[Any, Any, None]] | None = None


@runtime_checkable
class ToolPlugin(Protocol):
    """Tools the agent can call during one call."""

    slot: str
    id: str

    def build(self, settings: Any, room: Any, participant: Any) -> ToolSet: ...


@dataclass(frozen=True)
class Caller:
    """Who is on the line and how they reached us."""

    channel: str
    address: str | None
    # How sure the carrier was that the caller owns 'address' (phase 70):
    # "A", "B", "C" or "failed". None when the carrier said nothing.
    attestation: str | None = None


@runtime_checkable
class ChannelPlugin(Protocol):
    """Recognises the caller on one channel, or says the call is not its own."""

    slot: str
    id: str

    def identify(self, participant: Any) -> Caller | None: ...


@runtime_checkable
class FeaturePlugin(Protocol):
    """One vendor behind a core feature: memory, knowledge, noise cancellation or MCP."""

    slot: str
    id: str
    credentials: tuple[str, ...]

    def build(self, settings: Any) -> Any:
        """The vendor's implementation of the feature's contract."""
        ...


PROTOCOLS: dict[str, type] = {
    "agent": AgentPlugin,
    "tool": ToolPlugin,
    "provider": ProviderPlugin,
    "channel": ChannelPlugin,
    **{slot: FeaturePlugin for slot in FEATURE_SLOTS},
}
