"""Run the agent as a child process that drains on SIGTERM; shared by the hosts' runners."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from typing import Any


def run_agent(
    agent: str,
    worker_id: str,
    *,
    args: Sequence[str] = ("start",),
    env: dict[str, str] | None = None,
) -> int:
    """Run ``agent`` (a file, or a module run with ``python -m``) to its end; returns its
    exit code. Each SIGTERM or SIGINT here is passed on: on the first, the worker drains (it
    takes no new call and waits for the live ones); a second from the host ends them at once,
    as LiveKit's CLI does. The worker's own retire drain is not signalled, so it does not use
    up the first. This also works as a container's PID 1, which gets no default signal
    handlers."""
    child_env = dict(os.environ, **(env or {}))
    child_env["SHIPVOICE_AUTOSCALE_ID"] = worker_id
    # the host's run limit counts from here; the worker reports its age from this moment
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

    previous = {s: signal.signal(s, forward) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        return proc.wait()
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)
