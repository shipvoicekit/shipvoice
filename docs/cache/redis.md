# Redis or Valkey: `shipvoice.cache.redis`

Your own Redis or Valkey as a `Cache`: an answer kept for a while and shared by every worker.

```bash
pip install "shipvoice[cache]"
```

```python
from shipvoice.cache.redis import RedisCache

cache = RedisCache()  # SHIPVOICE_CACHE_URL, such as redis://localhost:6379
await cache.set("hours", b"9 to 5", seconds=60)
await cache.get("hours")  # b"9 to 5", then None after a minute
```

Values are bytes. Every key starts with `shipvoice:cache:` (pass `prefix=` for another), so the cache can share a server with other work. `await cache.check()` raises if the server doesn't answer, and `await cache.info()` gives what it says about itself.

To bring another cache, write a `shipvoice.cache.Cache`: `get`, `set`, `delete` and `check`.

Depends on `redis>=5.3.1,<9`, a range, so it installs beside a job queue that holds redis-py back. It can't be the same environment as a pin outside that range.
