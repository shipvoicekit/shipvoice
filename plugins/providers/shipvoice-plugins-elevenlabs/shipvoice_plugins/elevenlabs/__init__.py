"""The elevenlabs provider, called directly through livekit-plugins-elevenlabs.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="elevenlabs",
    package="livekit-plugins-elevenlabs",
    module="elevenlabs",
    stages=("tts",),
    credentials=("ELEVEN_API_KEY",),
)
