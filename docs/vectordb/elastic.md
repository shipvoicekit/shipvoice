# Elastic Cloud: `shipvoice.vectordb.elastic`

An index in your own Elastic Cloud deployment, as a `VectorDB` that `Knowledge` keeps your pages in. You bring the Elasticsearch endpoint and an API key, and nothing runs on our side.

```bash
pip install "shipvoice[elastic]"
```

```python
from shipvoice.vectordb.elastic import Elastic

db = Elastic()  # SHIPVOICE_ELASTIC_URL, SHIPVOICE_ELASTIC_API_KEY
```

One index, `shipvoice-knowledge` (pass `index=` for another), holds every ShipVoice collection. Each document carries its ShipVoice collection in a `tenant` keyword, and every read, search and delete is limited to one tenant, so one client's documents never mix with another's. `await db.drop("client")` removes a client's documents in one call. The first write makes the index: a `dense_vector` sized to the embedding and compared by cosine, a `text` field for keyword search, and the metadata's plain values as keywords. Elastic Cloud Hosted, Serverless and any Elasticsearch 8.12 or later work the same way.

`await db.check()` tells you whether the endpoint and key work, and it writes nothing.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.elastic`. Depends on `elasticsearch[async]==9.6.2` and `openai==3.57.0`, pinned exactly.
