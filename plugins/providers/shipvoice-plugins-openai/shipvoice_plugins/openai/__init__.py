"""The openai provider, called directly through livekit-plugins-openai."""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="openai",
    package="livekit-plugins-openai",
    module="openai",
    stages=("llm", "stt", "tts", "realtime"),
    credentials=("OPENAI_API_KEY",),
    speech=(("voice", "voice"), ("speed", "speed")),
)
