# Redis Cloud: `shipvoice.vectordb.redis`

A search index in your own Redis Cloud database, as a `VectorDB` that `Knowledge` keeps your pages in. You bring the database's connection URL, and nothing runs on our side.

```bash
pip install "shipvoice[redis]"
```

```python
from shipvoice.vectordb.redis import Redis

db = Redis()  # SHIPVOICE_REDIS_URL, such as rediss://default:password@host:port
```

One index, `shipvoice-knowledge` (pass `index=` for another), holds every ShipVoice collection. Each document is a hash under `shipvoice:knowledge:` that carries its ShipVoice collection in a `tenant` tag, and every read, search and delete is limited to one tenant, so one client's documents never mix with another's. `await db.drop("client")` removes a client's documents. The first write makes the index: an HNSW vector field sized to the embedding and compared by cosine, a `text` field, and a tag for `source`, `item` and `parent` (add more with `filters=`). A `where` on any other metadata key is applied after the vector search. Redis Cloud, Redis 8 and Redis Stack work the same way.

`await db.check()` tells you whether the URL and password work, and it writes nothing.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.redis`. Depends on `redis==8.2.1` and `openai==3.57.0`, pinned exactly.
