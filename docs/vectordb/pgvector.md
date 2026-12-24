# pgvector: `shipvoice.vectordb.pgvector`

Your agent's own vector database in Postgres with the pgvector extension, as a `VectorDB` that `Knowledge` keeps your pages in.

```bash
pip install "shipvoice[pgvector]"
```

Make the table once, before first use:

```bash
python -m shipvoice.vectordb.pgvector.migration
```

```python
from shipvoice.vectordb.pgvector import PgVector

db = PgVector()  # SHIPVOICE_VECTOR_DATABASE_URL
```

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function. The migration sizes the column from `SHIPVOICE_EMBEDDING_DIM`, 1536 by default.

Entry point: `knowledge.pgvector`. Depends on `asyncpg==0.31.0` and `openai==3.57.0`, pinned exactly. Vectors are sent as text, so the `pgvector` Python package isn't needed.
