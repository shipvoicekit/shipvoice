# Cloudflare Vectorize: `shipvoice.vectordb.vectorize`

Vectorize indexes in your own Cloudflare account, as a `VectorDB` that `Knowledge` keeps your pages in. You bring the account ID and an API token, and nothing runs on our side.

```bash
pip install "shipvoice[vectorize]"
```

```python
from shipvoice.vectordb.vectorize import Vectorize

db = Vectorize()  # SHIPVOICE_VECTORIZE_ACCOUNT_ID, SHIPVOICE_VECTORIZE_API_TOKEN
```

Each ShipVoice collection gets its own index, `shipvoice-<collection>`, so one client's documents never mix with another's. A long or unusual collection name gets a short name made from a hash, and the index's description says which collection it holds. `await db.drop("client")` deletes that client's index. The first write makes the index, which is why the token needs the account's Vectorize Edit permission: vectors sized to the embedding and compared by cosine, with metadata indexes on `source`, `item` and `parent`. A `where` on any other metadata key is applied after the vector search.

Vectorize keeps at most 10 KiB of text and metadata per vector, so a longer chunk is refused with a clear error. A write is applied within a few seconds. A Workers Paid account holds 50,000 indexes and a free one 100.

`await db.check()` tells you whether the account ID and token work, and it writes nothing.

The text is embedded with OpenAI's `text-embedding-3-small` (`OPENAI_API_KEY`), or with your own `embed=` function.

Entry point: `knowledge.vectorize`. Depends on `cloudflare==5.11.0` and `openai==3.57.0`, pinned exactly.
