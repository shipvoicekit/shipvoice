"""The lmnt provider, called directly through livekit-plugins-lmnt.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="lmnt",
    package="livekit-plugins-lmnt",
    module="lmnt",
    stages=("tts",),
    credentials=("LMNT_API_KEY",),
    speech=(("voice", "voice"), ("language", "language")),
)
