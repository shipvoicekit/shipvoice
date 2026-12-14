"""The soniox provider, called directly through livekit-plugins-soniox.

Not installed by default: add the package and the plugin name to a preset.
"""

from dataclasses import dataclass
from typing import Any

from plugins.providers.direct import DirectProvider


@dataclass(frozen=True)
class SonioxProvider(DirectProvider):
    """Soniox's speech to text takes its model inside STTOptions."""

    def build(self, stage: str, model: str, **extra: Any) -> Any:
        if stage == "stt" and model:
            from livekit.plugins.soniox import STTOptions

            return self.target(stage)(params=STTOptions(model=model), **extra)
        return super().build(stage, model, **extra)


plugin = SonioxProvider(
    id="soniox",
    package="livekit-plugins-soniox",
    module="soniox",
    stages=("stt", "tts"),
    credentials=("SONIOX_API_KEY",),
    speech=(("voice", "voice"), ("language", "language"), ("speed", "speed")),
    model_keys=(("stt", "params"),),
)
