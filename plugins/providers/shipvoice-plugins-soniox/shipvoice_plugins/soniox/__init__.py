"""The soniox provider, called directly through livekit-plugins-soniox.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="soniox",
    package="livekit-plugins-soniox",
    module="soniox",
    stages=("stt", "tts"),
    credentials=("SONIOX_API_KEY",),
    speech=(("voice", "voice"), ("language", "language"), ("speed", "speed")),
)
