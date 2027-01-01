"""The queue in a FastAPI app of yours, beside your own routes and lifespan.

    pip install "shipvoice[queue]"
    export SHIPVOICE_QUEUE_TOKEN=... SHIPVOICE_QUEUE_DB=postgresql://...
    uvicorn backend:app --port 8000 --workers 2

Agents then ask SHIPVOICE_QUEUE_API=http://<this host>:8000/queue-api. For callbacks, set
SHIPVOICE_QUEUE_SIP_TRUNK (a LiveKit outbound trunk) and SHIPVOICE_QUEUE_AGENT (the agent's
agent_name) with LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET. Without them, no
caller is offered one.
"""

import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI

from shipvoice.queue import Queue


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield  # your own startup and shutdown: the queue's router runs its own


queue = Queue("front-desk", seats=8, max_waiting=20, offer_callback_after=180)
app = FastAPI(lifespan=lifespan)
app.include_router(queue.router(), prefix="/queue-api")
