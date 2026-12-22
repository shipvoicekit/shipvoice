# pgvector: `shipvoice[pgvector]`

The worker's own knowledge store in Postgres with pgvector.

Install it on a source build with `uv run shipvoice plugins add pgvector`. The ready-made image carries it already.

Entry points: `knowledge.pgvector`. Depends on `shipvoice-sdk` and `asyncpg==0.31.0`, `pgvector==0.5.0`, `openai==3.57.0`, pinned exactly.
