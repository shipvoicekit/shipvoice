"""The deepgram provider, called directly through livekit-plugins-deepgram."""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="deepgram",
    package="livekit-plugins-deepgram",
    module="deepgram",
    stages=("stt", "tts"),
    credentials=("DEEPGRAM_API_KEY",),
    speech=(("speed", "speed"),),
)
