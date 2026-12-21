"""The murf provider, called directly through livekit-plugins-murf.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice.sdk.providers import DirectProvider

plugin = DirectProvider(
    id="murf",
    package="livekit-plugins-murf",
    module="murf",
    stages=("tts",),
    credentials=("MURF_API_KEY",),
    speech=(("voice", "voice"), ("speed", "speed")),
)
