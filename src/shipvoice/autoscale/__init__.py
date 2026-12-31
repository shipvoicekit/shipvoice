"""Seat-based load and a warm-spare scaler for LiveKit agent workers.

On the worker, one line on your ``AgentServer``:

    from shipvoice import autoscale

    autoscale.enable(server, seats=4)

Each worker then takes ``seats`` calls and says no to the next, which LiveKit offers to
another worker; a job ends when its caller hangs up, so the seat is free at once. With
``SHIPVOICE_AUTOSCALE_API`` the worker also sends its seats to your backend every second.

In your backend, one line, like the call queue:

    app.include_router(autoscale.Autoscale("front-desk").router(), prefix="/autoscale")

The backend keeps enough empty seats ready that no caller waits for a cold start:

- free seats >= calls per second x boot time, and
- at least ``min_spare`` empty workers (2 by default),

starting workers through a provider (``shipvoice.autoscale.modal`` for Modal,
``shipvoice.autoscale.cloudflare`` for Cloudflare Containers) and stopping
only workers with no call. SQLite for one backend, Postgres for several. Install with the
``autoscale`` extra.
"""

from . import _extra  # noqa: F401  (names the extra if it is missing)
from ._fleet import Plan, Policy, Worker, arrival_rate, decide, need_seats
from ._provider import NoProvider, Provider
from ._server import Autoscale
from ._worker import FreeAtHangup, SeatLoad, enable, policy_from_env, threshold

__all__ = [
    "Autoscale",
    "FreeAtHangup",
    "NoProvider",
    "Plan",
    "Policy",
    "Provider",
    "SeatLoad",
    "Worker",
    "arrival_rate",
    "decide",
    "enable",
    "need_seats",
    "policy_from_env",
    "threshold",
]
