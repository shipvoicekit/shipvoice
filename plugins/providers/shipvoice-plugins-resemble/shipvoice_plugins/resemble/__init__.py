"""The resemble provider, called directly through livekit-plugins-resemble.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="resemble",
    package="livekit-plugins-resemble",
    module="resemble",
    stages=("tts",),
    credentials=("RESEMBLE_API_KEY",),
    speech=(("voice", "voice_uuid"),),
)
