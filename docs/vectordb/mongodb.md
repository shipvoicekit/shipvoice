# MongoDB Atlas: `shipvoice.vectordb.mongodb`

A collection in your own MongoDB Atlas cluster, searched with Atlas Vector Search, as a `VectorDB` that `Knowledge` keeps your pages in. You bring the connection string, and nothing runs on our side.

```bash
pip install "shipvoice[mongodb]"
```

```python
from shipvoice.vectordb.mongodb import MongoDB

db = MongoDB()  # SHIPVOICE_MONGODB_URI
```

One MongoDB collection, `knowledge` in the `shipvoice` database (pass `database=` and `collection=` for others), holds every ShipVoice collection. Each document carries its ShipVoice collection in a `tenant` field, and every read, search and delete is limited to one tenant, so one client's documents never mix with another's. `await db.drop("client")` removes a client's documents in one call.

The first write makes a Vector Search index, `shipvoice_vector`, sized to the embedding and compared by cosine. Atlas takes about a minute to build it, and searches find nothing until it's ready (`await db.ready()` tells you when). The index pre-filters on `source`, `item` and `parent`, the keys Knowledge filters on. Pass `filters=` for more, and a `where` on any other key is applied after the search. Self-managed MongoDB 8.2 or later with mongot works the same way.

`await db.check()` tells you whether the connection string works, and it writes nothing.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.mongodb`. Depends on `pymongo==4.20.3` and `openai==3.57.0`, pinned exactly.
