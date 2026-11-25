"""The inworld provider, called directly through livekit-plugins-inworld."""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="inworld",
    package="livekit-plugins-inworld",
    module="inworld",
    stages=("tts",),
    credentials=("INWORLD_API_KEY",),
)
