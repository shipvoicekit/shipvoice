"""The cartesia provider, called directly through livekit-plugins-cartesia."""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="cartesia",
    package="livekit-plugins-cartesia",
    module="cartesia",
    stages=("tts", "stt"),
    credentials=("CARTESIA_API_KEY",),
    speech=(
        ("voice", "voice"),
        ("language", "language"),
        ("speed", "speed"),
        ("volume", "volume"),
    ),
)
