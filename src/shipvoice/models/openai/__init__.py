"""The openai provider, called directly through livekit-plugins-openai."""

from dataclasses import dataclass
from typing import Any

from shipvoice.models._duplex import DuplexProvider

# Sent as the key to an endpoint set with a base URL and no key of its own, so the
# OpenAI plugin does not fall back to OPENAI_API_KEY. Self-hosted servers ignore it.
NO_KEY = "no-key"


@dataclass(frozen=True)
class OpenAIProvider(DuplexProvider):
    """OpenAI's LLM on the Responses API, which LiveKit recommends for OpenAI
    itself (phase 122). An endpoint of the agency's own, named by a base URL,
    speaks Chat Completions, as every OpenAI-compatible provider does."""

    def build(self, stage: str, model: str, **extra: Any) -> Any:
        if stage == "llm" and "base_url" in extra:
            from livekit.plugins import openai

            # An endpoint of the agency's own never gets OPENAI_API_KEY from the
            # environment: it takes the key set next to it, or none at all.
            extra = {**extra, "api_key": extra.get("api_key") or NO_KEY}
            return openai.LLM(**({"model": model} if model else {}), **extra)
        if stage == "duplex":
            # Client delegation: GPT-Live hands its work to the agent, which
            # runs the tools on its own language model.
            extra = {"delegation": "client", **extra}
        return super().build(stage, model, **extra)

    def delegates(self, stage: str, model: str) -> bool:
        """Whether this model hands its work to the agent instead of calling tools."""
        return stage == "duplex"

    def answer_delegation(self, session: Any, delegation_id: str, text: str) -> None:
        """Answer one delegation: GPT-Live says it once, in its own words."""
        session.append_commentary(text, delegation_id=delegation_id)


plugin = OpenAIProvider(
    id="openai",
    package="livekit-plugins-openai",
    module="openai",
    stages=("llm", "stt", "tts", "realtime", "duplex"),
    credentials=("OPENAI_API_KEY",),
    speech=(("voice", "voice"), ("speed", "speed")),
    classes=(("llm", "responses.LLM"), ("duplex", "realtime.GPTLiveModel")),
)
