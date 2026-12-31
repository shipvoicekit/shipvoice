# Moss: `shipvoice.vectordb.moss`

Indexes in your own [Moss](https://moss.dev) project, as a `VectorDB` that `Knowledge` keeps your pages in. You bring the project id and key; nothing runs on our side.

```bash
pip install "shipvoice[moss]"
```

```python
from shipvoice.vectordb.moss import Moss

db = Moss()  # SHIPVOICE_MOSS_PROJECT_ID, SHIPVOICE_MOSS_PROJECT_KEY
```

Each collection is one Moss index, made on first write. Moss embeds the text itself, with the index's model (`moss-minilm` unless you pass `model=`), so it needs no OpenAI key and takes no `embed=`.

The first search of a collection downloads its index into the worker's memory. After that a search runs on the worker with no network call, in a few milliseconds. A loaded index checks Moss for a newer version every 5 minutes (`refresh=`), and a write from the same worker is picked up before its next search. Pass `cache_path=` to keep indexes on disk, so a restarted worker skips the download while nothing changed. Call `await db.close()` when the worker stops, to send Moss its final usage report.

Loading an index took about 1.4 s in our test on a real account. Call `await db.load(collection)` (or `await knowledge.load()`) when the worker starts so no caller waits for it; `KnowledgeAgent` does this for you when a call starts. `await db.drop(collection)` deletes a whole index from your project.

Every write rebuilds the index on Moss's side, about 3 s each in our test, so `Knowledge.sync()` stores every changed page in one write. If that write fails, it tries each page alone, so one bad page fails by itself.

Pair it with [`KnowledgeAgent`](../knowledge/agent.md), which searches before every reply, to make the most of the fast search.

Entry point: `knowledge.moss`. Depends on `moss==1.30.0`, pinned exactly. The `moss` SDK is under the PolyForm Shield License 1.0.0, not an open source licence: you may use it for anything except a product that competes with Moss. For that reason `shipvoice[plugins]` and `shipvoice[all]` leave it out: install `shipvoice[moss]` by name.
