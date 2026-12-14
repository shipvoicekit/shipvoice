"""The openai provider, called directly through livekit-plugins-openai."""

from dataclasses import dataclass
from typing import Any

from plugins.providers.direct import DirectProvider


@dataclass(frozen=True)
class OpenAIProvider(DirectProvider):
    """OpenAI's LLM on the Responses API, which LiveKit recommends for OpenAI
    itself (phase 122). An endpoint of the agency's own, named by a base URL,
    speaks Chat Completions, as every OpenAI-compatible provider does."""

    def build(self, stage: str, model: str, **extra: Any) -> Any:
        if stage == "llm" and "base_url" in extra:
            from livekit.plugins import openai

            return openai.LLM(**({"model": model} if model else {}), **extra)
        return super().build(stage, model, **extra)


plugin = OpenAIProvider(
    id="openai",
    package="livekit-plugins-openai",
    module="openai",
    stages=("llm", "stt", "tts", "realtime"),
    credentials=("OPENAI_API_KEY",),
    speech=(("voice", "voice"), ("speed", "speed")),
    classes=(("llm", "responses.LLM"),),
)
