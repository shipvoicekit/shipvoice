"""The fishaudio provider, called directly through livekit-plugins-fishaudio.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice.sdk.providers import DirectProvider

plugin = DirectProvider(
    id="fishaudio",
    package="livekit-plugins-fishaudio",
    module="fishaudio",
    stages=("stt", "tts", "realtime"),
    credentials=("FISH_API_KEY",),
    speech=(("voice", "voice_id"), ("speed", "speed"), ("volume", "volume")),
)
