"""The sarvam provider, called directly through livekit-plugins-sarvam.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="sarvam",
    package="livekit-plugins-sarvam",
    module="sarvam",
    stages=("stt", "llm", "tts"),
    credentials=("SARVAM_API_KEY",),
    speech=(
        ("voice", "speaker"),
        ("language", "target_language_code"),
        ("speed", "pace"),
    ),
)
