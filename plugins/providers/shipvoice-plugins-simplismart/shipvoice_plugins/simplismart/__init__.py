"""The simplismart provider, called directly through livekit-plugins-simplismart.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="simplismart",
    package="livekit-plugins-simplismart",
    module="simplismart",
    stages=("stt", "tts"),
    credentials=("SIMPLISMART_API_KEY",),
    speech=(("voice", "voice"), ("language", "language")),
)
