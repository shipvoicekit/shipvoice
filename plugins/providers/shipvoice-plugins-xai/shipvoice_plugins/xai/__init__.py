"""The xai provider, called directly through livekit-plugins-xai.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="xai",
    package="livekit-plugins-xai",
    module="xai",
    stages=("llm", "realtime"),
    credentials=("XAI_API_KEY",),
    classes=(("llm", "responses.LLM"),),
)
