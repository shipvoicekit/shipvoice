# Azure AI Search: `shipvoice.vectordb.azure_search`

An index in your own Azure AI Search service, as a `VectorDB` that `Knowledge` keeps your pages in. You bring the service's endpoint and an admin key, and nothing runs on our side.

```bash
pip install "shipvoice[azure-search]"
```

```python
from shipvoice.vectordb.azure_search import AzureSearch

db = AzureSearch()  # SHIPVOICE_AZURE_SEARCH_ENDPOINT, SHIPVOICE_AZURE_SEARCH_API_KEY
```

One index, `shipvoice-knowledge` (pass `index=` for another), holds every ShipVoice collection. Each document carries its ShipVoice collection in a filterable `tenant` field, and every read, search and delete is limited to one tenant, so one client's documents never mix with another's. `await db.drop("client")` removes a client's documents. The first write makes the index, which is why the key must be an admin key: an HNSW vector field sized to the embedding and compared by cosine, a searchable `text` field, and a filterable field for `source`, `item` and `parent` (add more with `filters=`). A `where` on any other metadata key is applied after the vector search. A write becomes searchable within about a second.

`await db.check()` tells you whether the endpoint and key work, and it writes nothing.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.azure_search`. Depends on `azure-search-documents==12.1.0`, `aiohttp==3.14.5` and `openai==3.57.0`, pinned exactly.
