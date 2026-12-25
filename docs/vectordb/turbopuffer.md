# Turbopuffer: `shipvoice.vectordb.turbopuffer`

Namespaces in your own turbopuffer organization, as a `VectorDB` that `Knowledge` keeps your pages in. You bring the API key and your region, and nothing runs on our side.

```bash
pip install "shipvoice[turbopuffer]"
```

```python
from shipvoice.vectordb.turbopuffer import Turbopuffer

db = Turbopuffer()  # SHIPVOICE_TURBOPUFFER_API_KEY, SHIPVOICE_TURBOPUFFER_REGION
```

Each collection is its own namespace, named `shipvoice-` followed by the collection's name (pass `prefix=` for another start), so one client's documents never mix with another's. `await db.drop("client")` removes a client's namespace in one call. A namespace is made by its first write, with vectors compared by cosine distance and a `text` attribute indexed for keyword search. The region is the one your organization uses, such as `gcp-us-central1` or `aws-us-east-1`.

`await db.check()` tells you whether the key works, and it writes nothing.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.turbopuffer`. Depends on `turbopuffer==3.5.1` and `openai==3.57.0`, pinned exactly.
