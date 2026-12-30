"""A call queue for LiveKit agents, decided by your backend.

    pip install "shipvoice[queue]"

In your backend (FastAPI), where the records live:

    queue = Queue("front-desk", seats=8, db="postgresql://...")
    app.include_router(queue.router(), prefix="/queue-api")   # your lifespan stays yours

or on its own: ``shipvoice-sdk queue serve front-desk --seats 8 --db postgresql://...``.

In your agent, which keeps nothing and asks SHIPVOICE_QUEUE_API every two seconds:

    class FrontDesk(Agent):
        async def on_enter(self):
            if await QueueTask("front-desk"):
                await self.session.generate_reply(instructions="Greet the caller.")

The first eight callers go straight through. The ninth hears hold music and "You are
number 1 in line" until a seat frees up. After ``offer_callback_after`` seconds they
can press 1 for a callback that keeps their place, when the backend has an outbound
trunk to ring them on (SHIPVOICE_QUEUE_SIP_TRUNK); without one there is no offer. A
held caller uses no speech to text and no LLM. A call whose process dies loses its
seat ten seconds later.

A held call has been answered: your phone company bills it, and LiveKit Cloud may
count it toward your plan's agent sessions. Leave room for the line above 'seats',
and cap it with 'max_waiting'.
"""

import shipvoice.queue._extra  # noqa: F401  (first: names the extra)

from ._client import QueueAPI, QueueAPIError
from ._dialer import Dialer, livekit_dialer
from ._queue import Outcome, Queue, position_in_line
from ._store import (
    LEASE_S,
    Answer,
    Booked,
    Call,
    Entry,
    Person,
    PostgresStore,
    Rules,
    SQLiteStore,
    Store,
)
from ._task import QueueTask
from ._webhooks import signature

__all__ = [
    "LEASE_S",
    "Answer",
    "Booked",
    "Call",
    "Dialer",
    "Entry",
    "Outcome",
    "Person",
    "PostgresStore",
    "Queue",
    "QueueAPI",
    "QueueAPIError",
    "QueueTask",
    "Rules",
    "SQLiteStore",
    "Store",
    "livekit_dialer",
    "position_in_line",
    "signature",
]
