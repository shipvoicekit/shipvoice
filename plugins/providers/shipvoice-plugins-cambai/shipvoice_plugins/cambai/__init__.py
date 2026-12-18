"""The cambai provider, called directly through livekit-plugins-cambai.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="cambai",
    package="livekit-plugins-cambai",
    module="cambai",
    stages=("tts",),
    credentials=("CAMB_API_KEY",),
    speech=(
        ("voice", "voice_id"),
        ("language", "language"),
        ("speed", "speaking_rate"),
    ),
)
