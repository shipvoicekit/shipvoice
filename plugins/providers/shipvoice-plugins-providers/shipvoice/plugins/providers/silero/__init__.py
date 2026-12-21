"""The silero voice detector, called directly through livekit-plugins-silero.

Every call needs a voice detector, so ShipVoice Pro installs this extra by
default. It needs no key.
"""

from shipvoice.sdk.providers import DirectProvider

plugin = DirectProvider(
    id="silero",
    package="livekit-plugins-silero",
    module="silero",
    stages=("vad",),
    credentials=(),
)
