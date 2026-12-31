# Seats and warm spares for LiveKit workers: `shipvoice.autoscale`

A voice call cannot wait for a cold start. A new LiveKit worker takes 12 to 16 seconds to boot
and register, so the workers that will take the next calls must already be up. This module
keeps them up: each worker takes a fixed number of calls (seats), and the fleet always keeps
enough empty seats for the calls that arrive during one boot. Workers with no call are stopped,
never one with a live call.

```bash
pip install "shipvoice[autoscale]"
```

## Add it to your agent

```python
from livekit.agents import AgentServer, AgentSession, JobContext, cli

from shipvoice import autoscale

server = AgentServer()
autoscale.enable(server, seats=4)


@server.rtc_session(agent_name="front-desk")
async def entrypoint(ctx: JobContext) -> None:
    session = AgentSession(stt=..., llm=..., tts=..., vad=...)
    await session.start(agent=FrontDesk(), room=ctx.room)


if __name__ == "__main__":
    cli.run_app(server)
```

`enable` does three things on its own:

- **Seats.** The worker's load is its calls divided by `seats`, and it says no to the call
  after its last seat. LiveKit then offers that call to the next worker, at once. LiveKit
  counts a call from the moment a worker says yes, before any audio, so two calls arriving
  together never take the same seat.
- **Free at hang-up.** When the last caller leaves the room, the job ends. Without it a job
  keeps its seat about 20 seconds more, until LiveKit closes the empty room.
- **Warm spares**, when `SHIPVOICE_AUTOSCALE_URL` names a Redis. Every worker reports its calls
  each second. One worker at a time holds a lease and runs the scaler: it starts workers
  through a provider and asks empty ones to stop. A worker asked to stop drains and exits, and
  only when it has no call.

Without Redis, only the seat rule and free-at-hang-up apply, for a fixed fleet.

## The rule

The scaler keeps both of these true:

- free seats >= calls per second x boot time, because a worker takes no call until it
  registers, so the spare must hold every call that arrives during one boot;
- at least `min_spare` empty workers (2 by default). Booting workers count, so nothing is
  started twice.

An empty worker is stopped after it has run `min_uptime_s` (120) and been empty `idle_grace_s`
(60), and only while the rule still holds without it.

Measured on Modal with one core per worker and LiveKit Inference models: one empty worker at
one call every 3 seconds left one caller in twelve waiting 4.7 seconds, as 4 seats x 3 s = 12 s
of cover is less than a 13 to 16 s boot. Two empty workers cover it.

## How many seats

Measure your own agent: seats are the calls one worker serves with every caller hearing a
first reply in a few seconds. On one Modal core with Deepgram, GPT-4.1 mini and Cartesia
through LiveKit Inference:

| Turn detector                  | Clean calls per core | Idle memory |
| ------------------------------ | -------------------- | ----------- |
| LiveKit's local model          | 3                    | 2.0 GB      |
| LiveKit's cloud turn detector  | 4                    | 0.9 GB      |

## Settings

Arguments to `enable` win over the environment.

| Variable                             | Default   | Meaning                                         |
| ------------------------------------ | --------- | ----------------------------------------------- |
| `SHIPVOICE_AUTOSCALE_URL`            |           | Redis for reports and the lease; off without it |
| `SHIPVOICE_AUTOSCALE_SEATS`          | 4         | Calls one worker takes                          |
| `SHIPVOICE_AUTOSCALE_MIN_SPARE`      | 2         | Empty workers to keep                           |
| `SHIPVOICE_AUTOSCALE_BOOT_S`         | 15        | Seconds from start to registered                |
| `SHIPVOICE_AUTOSCALE_MAX_WORKERS`    | 20        | Never more workers than this                    |
| `SHIPVOICE_AUTOSCALE_MIN_UPTIME_S`   | 120       | A worker runs at least this long                |
| `SHIPVOICE_AUTOSCALE_IDLE_GRACE_S`   | 60        | Empty this long before it may stop              |
| `SHIPVOICE_AUTOSCALE_PROVIDER`       | none      | `modal` to start workers on Modal               |
| `SHIPVOICE_AUTOSCALE_MODAL_APP`      |           | The deployed Modal app                          |
| `SHIPVOICE_AUTOSCALE_MODAL_FUNCTION` | `worker`  | Its worker function                             |

The fleet is named for the agent name, so several agents can share one Redis.

## On Modal

```python
import modal

from shipvoice.autoscale import modal as autoscale_modal

app = modal.App("front-desk")
image = modal.Image.debian_slim(python_version="3.12").pip_install(
    "shipvoice[autoscale]", "livekit-agents==1.9.6", "livekit-plugins-silero==1.9.6"
).add_local_file("agent.py", "/root/agent.py")
secrets = [modal.Secret.from_name("front-desk")]  # LiveKit keys, Redis URL


@app.function(image=image, secrets=secrets, cpu=(1.0, 1.0), memory=2048, timeout=24 * 3600)
def worker(worker_id: str) -> int:
    return autoscale_modal.serve("/root/agent.py", worker_id)


@app.function(image=image, secrets=secrets, schedule=modal.Period(minutes=1))
def watchdog() -> None:
    autoscale_modal.run_watchdog("front-desk")
```

Put `SHIPVOICE_AUTOSCALE_PROVIDER=modal` and `SHIPVOICE_AUTOSCALE_MODAL_APP=front-desk` in the
secret, then `modal deploy`. The watchdog starts the minimum when no worker is scaling (after a
deploy, or if every worker died) and does nothing otherwise. Modal's own autoscaling is not
used for workers: it counts function inputs, not calls, and would stop a container with a
live call.

A provider is one method, `async spawn(worker_id)`; Railway or Fly can be another.
