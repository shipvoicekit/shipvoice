# Zilliz Cloud: `shipvoice.vectordb.zilliz`

A collection in your own Zilliz Cloud cluster (managed Milvus), as a `VectorDB` that `Knowledge` keeps your pages in. You bring the cluster's public endpoint and API key, and nothing runs on our side.

```bash
pip install "shipvoice[zilliz]"
```

```python
from shipvoice.vectordb.zilliz import Zilliz

db = Zilliz()  # SHIPVOICE_ZILLIZ_URI, SHIPVOICE_ZILLIZ_TOKEN
```

One Milvus collection, `shipvoice_knowledge` (pass `collection=` for another), holds every ShipVoice collection. Each row carries its ShipVoice collection in a `tenant` field that is the partition key, and every read and delete is limited to one tenant, so one client's documents never mix with another's. `await db.drop("client")` removes a client's rows in one call. The first write makes the collection: a cosine `AUTOINDEX` sized to the embedding, with dynamic fields for the metadata. A document's text can be up to 64 KB.

`await db.check()` tells you whether the endpoint and key work, and it writes nothing.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.zilliz`. Depends on `pymilvus==3.0.7` and `openai==3.57.0`, pinned exactly.
