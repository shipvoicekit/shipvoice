# qdrant: `shipvoice[qdrant]`

The worker's own knowledge store in Qdrant.

Install it on a source build with `uv run shipvoice plugins add qdrant`. The ready-made image carries it already.

Entry points: `knowledge.qdrant`. Depends on `shipvoice-sdk` and `qdrant-client==1.19.0`, `openai==3.57.0`, pinned exactly.
