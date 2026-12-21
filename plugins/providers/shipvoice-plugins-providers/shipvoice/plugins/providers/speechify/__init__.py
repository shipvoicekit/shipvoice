"""The speechify provider, called directly through livekit-plugins-speechify.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice.sdk.providers import DirectProvider

plugin = DirectProvider(
    id="speechify",
    package="livekit-plugins-speechify",
    module="speechify",
    stages=("tts",),
    credentials=("SPEECHIFY_API_KEY",),
    speech=(("voice", "voice_id"), ("language", "language")),
)
