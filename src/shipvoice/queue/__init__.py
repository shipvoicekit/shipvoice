"""A call queue for LiveKit agents: callers past your limit hold, then get their turn.

    pip install "shipvoice[queue]"

    queue = Queue("front-desk", seats=8)

    class FrontDesk(Agent):
        async def on_enter(self):
            if await QueueTask(queue):
                await self.session.generate_reply(instructions="Greet the caller.")

The first eight callers go straight through. The ninth hears hold music and
"You are number 1 in line" until a seat frees up. A held caller uses no speech to
text and no LLM. A seat frees itself when the call ends or its process dies.

Calls on one machine share the queue through a file. Set SHIPVOICE_QUEUE_URL to a
redis:// address when several servers answer the same line, or give ``Queue`` a
``store`` of your own.

A held call has been answered: your phone company bills it, and LiveKit Cloud may
count it toward your plan's agent sessions. Leave room for the line above 'seats',
and cap it with 'max_waiting'.
"""

import shipvoice.queue._extra  # noqa: F401  (first: names the extra)

from ._queue import Outcome, Queue, position_in_line
from ._store import LEASE_S, Call, Entry, Person, Place, Store
from ._task import QueueTask
from ._webhooks import signature

__all__ = [
    "LEASE_S",
    "Call",
    "Entry",
    "Outcome",
    "Person",
    "Place",
    "Queue",
    "QueueTask",
    "Store",
    "position_in_line",
    "signature",
]
