"""The together provider, called directly through livekit-plugins-openai.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="together",
    package="livekit-plugins-openai",
    module="openai",
    stages=("llm",),
    credentials=("TOGETHER_API_KEY",),
    classes=(("llm", "openai:LLM.with_together"),),
)
