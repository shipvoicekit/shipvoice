"""The perplexity provider, called directly through livekit-plugins-perplexity.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice_sdk.providers import DirectProvider

plugin = DirectProvider(
    id="perplexity",
    package="livekit-plugins-perplexity",
    module="perplexity",
    stages=("llm",),
    credentials=("PERPLEXITY_API_KEY",),
)
