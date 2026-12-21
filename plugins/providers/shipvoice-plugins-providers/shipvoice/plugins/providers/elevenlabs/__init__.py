"""The elevenlabs provider, called directly through livekit-plugins-elevenlabs.

Not installed by default: add the package and the plugin name to a preset.
"""

from dataclasses import dataclass
from typing import Any

from shipvoice.plugins.providers.elevenlabs.voices import list_voices
from shipvoice.sdk.providers import DirectProvider

# ElevenLabs' own defaults, for the half of VoiceSettings an agent leaves unset.
_STABILITY = 0.5
_SIMILARITY = 0.75


@dataclass(frozen=True)
class ElevenLabsProvider(DirectProvider):
    """Speed and stability travel together in ElevenLabs' VoiceSettings."""

    def speech_kwargs(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        speed = kwargs.pop("speed", None)
        stability = kwargs.pop("stability", None)
        out = super().speech_kwargs(kwargs)
        if speed is not None or stability is not None:
            from livekit.plugins.elevenlabs import VoiceSettings

            out["voice_settings"] = VoiceSettings(
                stability=_STABILITY if stability is None else stability,
                similarity_boost=_SIMILARITY,
                **({"speed": speed} if speed is not None else {}),
            )
        return out


plugin = ElevenLabsProvider(
    id="elevenlabs",
    package="livekit-plugins-elevenlabs",
    module="elevenlabs",
    stages=("stt", "tts"),
    credentials=("ELEVEN_API_KEY",),
    speech=(("voice", "voice_id"), ("language", "language")),
    voices=list_voices,
)
