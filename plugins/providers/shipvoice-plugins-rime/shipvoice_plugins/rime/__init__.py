"""The rime provider, called directly through livekit-plugins-rime.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="rime",
    package="livekit-plugins-rime",
    module="rime",
    stages=("tts",),
    credentials=("RIME_API_KEY",),
    speech=(("voice", "speaker"), ("language", "lang")),
)
