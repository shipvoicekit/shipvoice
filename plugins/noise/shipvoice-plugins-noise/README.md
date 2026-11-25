# shipvoice-plugins-noise

Noise cancellation on LiveKit Cloud, Krisp or ai-coustics.

Install it on a source build with `uv run shipvoice plugins add noise`. The ready-made image carries it already.

Entry points: `enhancer.managed`. Depends on `shipvoice-agent` and `livekit-plugins-noise-cancellation==0.3.0`, `livekit-plugins-ai-coustics==0.3.1`, pinned exactly.
