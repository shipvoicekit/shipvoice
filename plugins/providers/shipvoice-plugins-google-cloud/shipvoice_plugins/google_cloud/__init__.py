"""The google-cloud provider, called directly through livekit-plugins-google.

Not installed by default: add the package and the plugin name to a preset.
"""

from plugins.providers.direct import DirectProvider

plugin = DirectProvider(
    id="google-cloud",
    package="livekit-plugins-google",
    module="google",
    stages=("stt", "tts"),
    credentials=("GOOGLE_APPLICATION_CREDENTIALS",),
    speech=(
        ("voice", "voice_name"),
        ("language", "language"),
        ("speed", "speaking_rate"),
    ),
    model_keys=(("tts", "model_name"),),
)
