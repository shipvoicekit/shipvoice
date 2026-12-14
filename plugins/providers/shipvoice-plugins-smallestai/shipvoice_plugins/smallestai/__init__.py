"""The smallestai provider, called directly through livekit-plugins-smallestai.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="smallestai",
    package="livekit-plugins-smallestai",
    module="smallestai",
    stages=("stt", "tts"),
    credentials=("SMALLEST_API_KEY",),
    speech=(("voice", "voice_id"), ("language", "language"), ("speed", "speed")),
)
