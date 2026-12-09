"""The inworld provider, called directly through livekit-plugins-inworld."""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="inworld",
    package="livekit-plugins-inworld",
    module="inworld",
    stages=("stt", "tts"),
    credentials=("INWORLD_API_KEY",),
    speech=(("voice", "voice"), ("language", "language"), ("speed", "speaking_rate")),
)
