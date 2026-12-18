"""The anthropic provider, called directly through livekit-plugins-anthropic.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="anthropic",
    package="livekit-plugins-anthropic",
    module="anthropic",
    stages=("llm",),
    credentials=("ANTHROPIC_API_KEY",),
)
