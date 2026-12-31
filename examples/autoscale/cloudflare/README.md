# Autoscale on Cloudflare Containers

A template for running a LiveKit agent on [Cloudflare Containers](https://developers.cloudflare.com/containers/) with `shipvoice.autoscale`. You deploy it with Wrangler. Everything runs on Cloudflare: one Worker, one small always-on container for the backend, and one container per LiveKit worker.

- `agent.py`: your agent, stock LiveKit Agents plus `autoscale.enable(server, seats=...)`.
- `backend.py`: the autoscale router in a FastAPI app. It decides every second how many workers to keep.
- `worker/`: the Worker, with a Durable Object per container. It starts a worker when the backend asks, routes reports to the backend, and wakes the backend every minute with a cron trigger.
- `Dockerfile`: one image for both. Workers run `python -m shipvoice.autoscale.cloudflare agent.py`, which answers the health check, keeps the container awake while calls run, passes SIGTERM on so the worker drains, and reports how it exited.

## Deploy

You need the Workers Paid plan, Docker running, and Node.js.

```bash
cd worker && npm install && npx wrangler login
npx wrangler deploy
for k in LIVEKIT_URL LIVEKIT_API_KEY LIVEKIT_API_SECRET SHIPVOICE_AUTOSCALE_TOKEN; do npx wrangler secret put "$k"; done
curl -X POST -H "Authorization: Bearer $SHIPVOICE_AUTOSCALE_TOKEN" https://<your-worker>.workers.dev/fleet/up
```

The fleet's policy (seats, empty workers, start-up time, the most workers, worker size) is in `vars` in `worker/wrangler.jsonc`. `POST /fleet/down` stops the backend, then every worker finishes its calls and exits. `GET /autoscale/fleet` shows the workers and recent exits.

A full, tested example with a load test and results is [serverless-livekit-cloudflare](https://github.com/shipvoicekit/serverless-livekit-cloudflare).
