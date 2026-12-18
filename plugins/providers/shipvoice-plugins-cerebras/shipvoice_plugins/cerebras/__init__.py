"""The cerebras provider, called directly through livekit-plugins-cerebras.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice_sdk.providers import DirectProvider

plugin = DirectProvider(
    id="cerebras",
    package="livekit-plugins-cerebras",
    module="cerebras",
    stages=("llm",),
    credentials=("CEREBRAS_API_KEY",),
)
