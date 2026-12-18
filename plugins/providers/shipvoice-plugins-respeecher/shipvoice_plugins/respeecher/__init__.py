"""The respeecher provider, called directly through livekit-plugins-respeecher.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="respeecher",
    package="livekit-plugins-respeecher",
    module="respeecher",
    stages=("tts",),
    credentials=("RESPEECHER_API_KEY",),
    speech=(("voice", "voice_id"),),
)
