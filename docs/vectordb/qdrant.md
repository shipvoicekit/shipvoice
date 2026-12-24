# Qdrant: `shipvoice.vectordb.qdrant`

Qdrant Cloud or your own Qdrant server, as a `VectorDB` that `Knowledge` keeps your pages in.

```bash
pip install "shipvoice[qdrant]"
```

```python
from shipvoice.vectordb.qdrant import Qdrant

db = Qdrant()  # SHIPVOICE_QDRANT_URL, and SHIPVOICE_QDRANT_API_KEY for Qdrant Cloud
```

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function. A collection is made on first write, sized to the embedding.

Entry point: `knowledge.qdrant`. Depends on `qdrant-client==1.19.0` and `openai==3.57.0`, pinned exactly.
