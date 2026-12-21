"""The gnani provider, called directly through livekit-plugins-gnani.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice.sdk.providers import DirectProvider

plugin = DirectProvider(
    id="gnani",
    package="livekit-plugins-gnani",
    module="gnani",
    stages=("tts",),
    credentials=("GNANI_API_KEY",),
    speech=(("voice", "voice"), ("language", "language"), ("speed", "speed")),
)
