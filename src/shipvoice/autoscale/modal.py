"""Run autoscaled LiveKit workers on Modal.

Three pieces for your Modal app:

- ``serve("agent.py", worker_id)`` inside the worker function: runs your agent as
  ``python agent.py start`` with the id it was started with, and returns when the worker
  stops itself. The container is not reused, so every worker boots clean.
- ``ModalProvider``: how the scaler starts a worker, by spawning that function by name.
- ``watchdog()`` on a schedule: when no worker holds the scaler lease (none is up, say after
  a deploy or a crash), it starts the minimum. While workers are up it does nothing.

Modal's own autoscaling is not used for workers: it counts function inputs, not calls, and
would stop a container with a live call.
"""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from typing import Any

from ._fleet import Plan, Policy, arrival_rate, decide
from ._store import Store


class ModalProvider:
    """Starts a worker by spawning a deployed Modal function with the worker's id."""

    name = "modal"

    def __init__(
        self, app: str, function: str, *, environment: str | None = None
    ) -> None:
        self.app = app
        self.function = function
        self.environment = environment

    @classmethod
    def from_env(cls, environ: Any = None) -> ModalProvider:
        """``SHIPVOICE_AUTOSCALE_MODAL_APP`` and ``SHIPVOICE_AUTOSCALE_MODAL_FUNCTION``."""
        env = os.environ if environ is None else environ
        return cls(
            env["SHIPVOICE_AUTOSCALE_MODAL_APP"],
            env.get("SHIPVOICE_AUTOSCALE_MODAL_FUNCTION", "worker"),
            environment=env.get("MODAL_ENVIRONMENT") or None,
        )

    async def spawn(self, worker_id: str) -> None:
        import modal

        fn = modal.Function.from_name(
            self.app, self.function, environment_name=self.environment
        )
        await fn.spawn.aio(worker_id)


def serve(
    script: str,
    worker_id: str,
    *,
    args: Sequence[str] = ("start",),
    env: dict[str, str] | None = None,
    reuse_container: bool = False,
) -> int:
    """Run one worker to its end inside a Modal function; returns its exit code.

    A SIGTERM to the container (a deploy, ``modal app stop``) is passed on, so the worker
    drains: it takes no new call and waits for the live ones."""
    child_env = dict(os.environ, **(env or {}))
    child_env["SHIPVOICE_AUTOSCALE_ID"] = worker_id
    child_env.setdefault("PYTHONUNBUFFERED", "1")
    proc = subprocess.Popen([sys.executable, script, *args], env=child_env)

    def forward(signum: int, _frame: Any) -> None:
        proc.send_signal(signum)

    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, forward)
    code = proc.wait()
    if not reuse_container:
        try:
            import modal.experimental

            modal.experimental.stop_fetching_inputs()  # type: ignore[no-untyped-call]
        except Exception:
            pass
    return code


async def watchdog(
    *,
    fleet: str,
    policy: Policy,
    provider: ModalProvider | None = None,
    url: str | None = None,
) -> Plan | None:
    """Start the minimum when nobody is scaling; returns what it did, or None."""
    import uuid

    store = Store(url or os.environ["SHIPVOICE_AUTOSCALE_URL"], fleet)
    prov = provider or ModalProvider.from_env()
    try:
        if await store.r.exists(store.p + "lease"):
            return None
        now = time.time()
        workers = await store.fleet(policy.seats, max(4 * policy.boot_s, 120.0), now)
        rate = arrival_rate(
            await store.arrivals(policy.rate_window_s, now), now, policy.rate_window_s
        )
        plan = decide(workers, policy, rate, now)
        for _ in range(plan.spawn):
            wid = f"w-{uuid.uuid4().hex[:8]}"
            await store.booting(wid, now)
            await prov.spawn(wid)
        return plan
    finally:
        await store.close()


def run_watchdog(fleet: str, policy: Policy | None = None) -> Plan | None:
    """``watchdog`` for a plain (not async) Modal function."""
    from ._worker import policy_from_env

    return asyncio.run(watchdog(fleet=fleet, policy=policy or policy_from_env()))
