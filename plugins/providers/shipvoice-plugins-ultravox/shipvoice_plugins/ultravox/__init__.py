"""The ultravox provider, called directly through livekit-plugins-ultravox.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="ultravox",
    package="livekit-plugins-ultravox",
    module="ultravox",
    stages=("realtime",),
    credentials=("ULTRAVOX_API_KEY",),
)
