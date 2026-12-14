"""The baseten provider, called directly through livekit-plugins-baseten.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="baseten",
    package="livekit-plugins-baseten",
    module="baseten",
    stages=("stt", "llm", "tts"),
    credentials=("BASETEN_API_KEY",),
    speech=(("voice", "voice"), ("language", "language")),
)
