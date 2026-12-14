"""The mistralai provider, called directly through livekit-plugins-mistralai.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="mistralai",
    package="livekit-plugins-mistralai",
    module="mistralai",
    stages=("stt", "llm", "tts"),
    credentials=("MISTRAL_API_KEY",),
    speech=(("voice", "voice"),),
)
