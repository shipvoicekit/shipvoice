"""The phonic provider, called directly through livekit-plugins-phonic.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="phonic",
    package="livekit-plugins-phonic",
    module="phonic",
    stages=("realtime",),
    credentials=("PHONIC_API_KEY",),
    model_keys=(("realtime", "phonic_model"),),
)
