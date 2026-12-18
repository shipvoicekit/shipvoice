"""The gladia provider, called directly through livekit-plugins-gladia.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice_sdk.providers import DirectProvider

plugin = DirectProvider(
    id="gladia",
    package="livekit-plugins-gladia",
    module="gladia",
    stages=("stt",),
    credentials=("GLADIA_API_KEY",),
)
