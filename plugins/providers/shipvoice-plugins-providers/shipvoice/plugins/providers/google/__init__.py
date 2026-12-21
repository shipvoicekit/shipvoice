"""The google provider, called directly through livekit-plugins-google.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice.sdk.providers import DirectProvider

plugin = DirectProvider(
    id="google",
    package="livekit-plugins-google",
    module="google",
    stages=("llm", "tts", "realtime"),
    credentials=("GOOGLE_API_KEY",),
    speech=(("voice", "voice_name"),),
    classes=(("tts", "beta.GeminiTTS"),),
)
