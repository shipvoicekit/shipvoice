"""The cartesia provider, called directly through livekit-plugins-cartesia."""

from shipvoice_plugins.providers.cartesia.voices import list_voices
from shipvoice_sdk.providers import DirectProvider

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
    voices=list_voices,
)
