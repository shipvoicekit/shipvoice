"""The openai provider, called directly through livekit-plugins-openai."""

from dataclasses import dataclass
from typing import Any

from shipvoice.plugins.providers._duplex import DuplexProvider


@dataclass(frozen=True)
class OpenAIProvider(DuplexProvider):
    """OpenAI's LLM on the Responses API, which LiveKit recommends for OpenAI
    itself (phase 122). An endpoint of the agency's own, named by a base URL,
    speaks Chat Completions, as every OpenAI-compatible provider does."""

    def build(self, stage: str, model: str, **extra: Any) -> Any:
        if stage == "llm" and "base_url" in extra:
            from livekit.plugins import openai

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
