"""The meta provider, called directly through livekit-plugins-meta.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice.sdk.providers import DirectProvider

plugin = DirectProvider(
    id="meta",
    package="livekit-plugins-meta",
    module="meta",
    stages=("stt", "realtime"),
    credentials=("META_API_KEY",),
)
