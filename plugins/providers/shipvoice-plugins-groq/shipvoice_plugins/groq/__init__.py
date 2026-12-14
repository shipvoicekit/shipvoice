"""The groq provider, called directly through livekit-plugins-groq.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="groq",
    package="livekit-plugins-groq",
    module="groq",
    stages=("stt", "llm", "tts"),
    credentials=("GROQ_API_KEY",),
    speech=(("voice", "voice"),),
)
