"""The assemblyai provider, called directly through livekit-plugins-assemblyai.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="assemblyai",
    package="livekit-plugins-assemblyai",
    module="assemblyai",
    stages=("stt",),
    credentials=("ASSEMBLYAI_API_KEY",),
)
