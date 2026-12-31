"""Run autoscaled LiveKit workers on Modal.

Three pieces for your Modal app:

- ``serve("agent.py", worker_id)`` inside the worker function: runs your agent as
  ``python agent.py start`` (or ``python -m <module> start`` for a module) with the id it
  was started with, and returns when the worker stops itself. The container is not reused,
  so every worker boots clean.
- ``worker_options()``: extra ``@app.function`` arguments for the worker, so far whether
  Modal may preempt it.
- ``ModalProvider``: how the scaler starts a worker, by spawning that function by name.
- ``run_fallback()``, optional, on a schedule: one decision straight against the database,
  so the minimum comes back even while the backend is down.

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

from ._fleet import Plan

NONPREEMPTIBLE_ENV = "SHIPVOICE_AUTOSCALE_MODAL_NONPREEMPTIBLE"


def worker_options(
    *, nonpreemptible: bool | None = None, environ: Any = None
) -> dict[str, Any]:
    """Arguments for the worker's ``@app.function``.

    Modal preempts functions now and then: a stop signal, a short grace period, then a rerun.
    For a worker that ends its live calls. ``nonpreemptible`` (or
    ``SHIPVOICE_AUTOSCALE_MODAL_NONPREEMPTIBLE=1``) stops that, at 3x the list price for CPU
    and memory. Off by default."""
    if nonpreemptible is None:
        env = os.environ if environ is None else environ
        nonpreemptible = env.get(NONPREEMPTIBLE_ENV, "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    return {"nonpreemptible": True} if nonpreemptible else {}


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
    agent: str,
    worker_id: str,
    *,
    args: Sequence[str] = ("start",),
    env: dict[str, str] | None = None,
    reuse_container: bool = False,
) -> int:
    """Run one worker to its end inside a Modal function; returns its exit code.

    ``agent`` is your agent's file (``"/root/agent.py"``) or its module
    (``"myapp.agent"``, run with ``python -m``).

    A SIGTERM to the container (a deploy, ``modal app stop``) is passed on, so the worker
    drains: it takes no new call and waits for the live ones."""
    child_env = dict(os.environ, **(env or {}))
    child_env["SHIPVOICE_AUTOSCALE_ID"] = worker_id
    # Modal's run limit counts from here; the worker reports its age from the same moment
    child_env["SHIPVOICE_AUTOSCALE_STARTED_AT"] = str(time.time())
    child_env.setdefault("PYTHONUNBUFFERED", "1")
    # Its own session: a container stop signals the whole process group, and a second
    # SIGTERM (ours, forwarded) would tell LiveKit's CLI to stop at once, not drain.
    target = [agent] if agent.endswith(".py") else ["-m", agent]
    proc = subprocess.Popen(
        [sys.executable, *target, *args], env=child_env, start_new_session=True
    )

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


def run_fallback(fleet: str, *, db: str | None = None) -> Plan:
    """One decision straight against the database, for an optional scheduled function:
    if the backend is down, the minimum still comes back. Not needed while it runs."""
    from ._server import Autoscale

    return asyncio.run(Autoscale(fleet, db=db).run_once())
