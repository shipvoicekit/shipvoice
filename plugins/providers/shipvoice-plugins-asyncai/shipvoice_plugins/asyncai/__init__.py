"""The asyncai provider, called directly through livekit-plugins-asyncai.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="asyncai",
    package="livekit-plugins-asyncai",
    module="asyncai",
    stages=("tts",),
    credentials=("ASYNCAI_API_KEY",),
    speech=(("voice", "voice"), ("language", "language")),
)
