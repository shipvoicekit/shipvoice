"""The backend: shipvoice's autoscale router, run in one small container behind the Worker.

SHIPVOICE_AUTOSCALE_PROVIDER=cloudflare and SHIPVOICE_AUTOSCALE_CLOUDFLARE_URL come from the
Worker, so the router starts workers through it.
"""

import os

from fastapi import FastAPI

from shipvoice.autoscale import Autoscale

app = FastAPI()
app.include_router(Autoscale(os.environ["AGENT_NAME"]).router(), prefix="/autoscale")


@app.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}
