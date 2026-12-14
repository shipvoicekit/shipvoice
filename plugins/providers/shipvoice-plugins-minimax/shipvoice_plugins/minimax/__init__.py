"""The minimax provider, called directly through livekit-plugins-minimax-ai.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="minimax",
    package="livekit-plugins-minimax-ai",
    module="minimax",
    stages=("tts",),
    credentials=("MINIMAX_API_KEY",),
    speech=(("voice", "voice"), ("speed", "speed")),
)
