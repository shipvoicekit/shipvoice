# Pinecone: `shipvoice.vectordb.pinecone`

An index in your own Pinecone project, as a `VectorDB` that `Knowledge` keeps your pages in. You bring the API key; nothing runs on our side.

```bash
pip install "shipvoice[pinecone]"
```

```python
from shipvoice.vectordb.pinecone import Pinecone

db = Pinecone()  # SHIPVOICE_PINECONE_API_KEY, SHIPVOICE_PINECONE_INDEX
```

One index holds every collection, each in its own namespace, so one client's documents never mix with another's. If the index does not exist, the first write makes it: a managed index on AWS `us-east-1` (pass `cloud=` and `region=` for another), with a dense `vector` field sized to the embedding (cosine) and a full-text `text` field. An index you made yourself works too, if it was made with a schema and has one dense vector field.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.pinecone`. Depends on `pinecone==11.1.0` and `openai==3.57.0`, pinned exactly.
