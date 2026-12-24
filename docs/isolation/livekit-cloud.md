# livekit-cloud: `shipvoice[livekit-cloud]`

LiveKit Cloud's own noise cancellation, Krisp or ai-coustics, picked per agent. It runs on LiveKit Cloud and only there. On Any SFU, pass a frame-processor filter instead.

```bash
pip install "shipvoice[livekit-cloud]"
```

Entry points: `enhancer.managed`. Depends on `livekit-plugins-noise-cancellation==0.3.0`, `livekit-plugins-ai-coustics==0.3.1`, pinned exactly.
