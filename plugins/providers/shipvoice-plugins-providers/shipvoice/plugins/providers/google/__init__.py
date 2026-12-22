"""The google provider, called directly through livekit-plugins-google.

Not installed by default: add the package and the plugin name to a preset.
"""

from shipvoice.plugins.providers._duplex import DuplexProvider

plugin = DuplexProvider(
    id="google",
    package="livekit-plugins-google",
    module="google",
    stages=("llm", "tts", "realtime", "duplex"),
    credentials=("GOOGLE_API_KEY",),
    speech=(("voice", "voice_name"),),
    # Gemini Live Duplex takes function tools itself, so it never delegates.
    classes=(("tts", "beta.GeminiTTS"), ("duplex", "realtime.GeminiLiveDuplexModel")),
)
