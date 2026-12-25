# Weaviate: `shipvoice.vectordb.weaviate`

Your own Weaviate Cloud cluster as a `VectorDB` that `Knowledge` keeps your pages in. You bring the cluster URL and API key, and nothing runs on our side.

```bash
pip install "shipvoice[weaviate]"
```

```python
from shipvoice.vectordb.weaviate import Weaviate

db = Weaviate()  # SHIPVOICE_WEAVIATE_URL, SHIPVOICE_WEAVIATE_API_KEY
```

One Weaviate collection, `ShipvoiceKnowledge` (pass `collection=` for another), holds every ShipVoice collection. Each ShipVoice collection is its own tenant, so one client's documents are stored apart from another's, and `await db.drop("client")` removes a client's tenant in one call. The first write makes the collection: multi-tenant, with vectors you bring and a `text` property for keyword search. A collection you made yourself also works, as long as multi-tenancy is on.

`await db.check()` tells you whether the URL and key work, and it writes nothing.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.weaviate`. Depends on `weaviate-client==4.25.1` and `openai==3.57.0`, pinned exactly.
