# Seats and warm spares for LiveKit workers: `shipvoice.autoscale`

A voice call cannot wait for a cold start. A new LiveKit worker takes 12 to 16 seconds to boot
and register, so the workers that will take the next calls must already be up. This module
keeps them up: each worker takes a fixed number of calls (seats), and your backend keeps enough
empty seats for the calls that arrive during one boot. Workers with no call are stopped, never
one with a live call.

```bash
pip install "shipvoice[autoscale]"
```

Two lines: one on the worker, one in your backend.

## On the worker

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

`enable` does three things:

- **Seats.** The worker's load is its calls divided by `seats`, and it says no to the call
  after its last seat. LiveKit then offers that call to the next worker, at once. LiveKit
  counts a call from the moment a worker says yes, before any audio, so two calls arriving
  together never take the same seat.
- **Free at hang-up.** When the last caller leaves the room, the job ends. Without it a job
  keeps its seat about 20 seconds more, until LiveKit closes the empty room.
- **Report.** With `SHIPVOICE_AUTOSCALE_API` set to where your backend's router answers, the
  worker sends its seats every second. It keeps no state and decides nothing; when the backend
  answers `stop` (only ever with no call), it drains and exits.

Without `SHIPVOICE_AUTOSCALE_API`, only the seat rule and free-at-hang-up apply, for a fixed
fleet.

## In your backend

```python
from fastapi import FastAPI

from shipvoice.autoscale import Autoscale

app = FastAPI()
app.include_router(Autoscale("front-desk").router(), prefix="/autoscale")
```

| Route                          | What it does                                    |
| ------------------------------ | ----------------------------------------------- |
| `POST /workers/{id}/beat`      | A worker's seats; answers whether to stop       |
| `POST /workers/{id}/gone`      | A worker that stopped                           |
| `GET /fleet`                   | Every worker, the arrival rate, seats needed    |

Every route asks for `SHIPVOICE_AUTOSCALE_TOKEN` as a Bearer token; the workers send the same
token. The router's lifespan runs a loop: once a second, one transaction drops workers that
went silent and boots that never registered, decides, and records the decision. Then the
provider starts the new workers.

Where the rows live, from `SHIPVOICE_AUTOSCALE_DB`:

- nothing set: a SQLite file on the machine, for one backend;
- `sqlite:///path`: that file;
- `postgresql://...`: any number of backend replicas. They take turns under one advisory
  lock per fleet and use Postgres's clock, so nothing is started twice.

The rows are soft state: workers report every second, so a lost database fills again at once.

## The rule

The backend keeps both of these true:

- free seats >= calls per second x boot time, because a worker takes no call until it
  registers, so the spare must hold every call that arrives during one boot;
- at least `min_spare` empty workers (2 by default). Booting workers count, so nothing is
  started twice.

The arrival rate is measured, so it cannot see a burst coming: `min_spare x seats` must cover
the biggest burst you expect.

An empty worker is stopped after it has run `min_uptime_s` (120) and been empty `idle_grace_s`
(60), and only while the rule still holds without it. If a call lands on it before it stops,
the stop is called off.

A worker up `max_uptime_s` (20 hours) is retired before its host ends it (Modal caps one run
at 24 hours): its seats stop counting, so a replacement starts first; once registered workers
cover the rule without it, the old worker takes no new call, finishes its live ones and exits.
If the host stops it while it does (a redeploy), the live calls still finish.
One worker retires at a time. Each worker reports its own age, so a backend that loses its
database (a redeploy with the default SQLite file) still retires workers on time.

Measured on Modal with one core per worker, LiveKit Inference models and 4 seats:

| Test                          | Spares | Waited over 5 s  | Stopped with a call |
| ----------------------------- | ------ | ---------------- | ------------------- |
| 12 calls, one every 3 s       | 1      | 1 of 12          | 0                   |
| 12 calls, one every 3 s       | 2      | 0 of 12          | 0                   |
| 10 calls at once              | 2      | 3 of 10          | 0                   |
| 10 calls at once              | 3      | 1 of 10 (5.28 s) | 0                   |

## How many seats

Measure your own agent: seats are the calls one worker serves with every caller hearing a
first reply in a few seconds. On one Modal core with Deepgram, GPT-4.1 mini and Cartesia
through LiveKit Inference:

| Turn detector                  | Clean calls per core | Idle memory |
| ------------------------------ | -------------------- | ----------- |
| LiveKit's local model          | 3                    | 2.0 GB      |
| LiveKit's cloud turn detector  | 4                    | 0.9 GB      |

At 4 seats the 4th caller on a worker heard the first reply later (8 to 10 s), and four calls
starting at the same moment on one core delayed greetings up to 16 s.

## Settings

The backend reads these; arguments to `Autoscale` and `enable` win.

| Variable                             | Default   | Meaning                                         |
| ------------------------------------ | --------- | ----------------------------------------------- |
| `SHIPVOICE_AUTOSCALE_API`            |           | Worker: where the router answers, prefix included |
| `SHIPVOICE_AUTOSCALE_TOKEN`          |           | Both: the Bearer token                          |
| `SHIPVOICE_AUTOSCALE_DB`             | a file    | Backend: `sqlite:///...` or `postgresql://...`  |
| `SHIPVOICE_AUTOSCALE_SEATS`          | 4         | Calls one worker takes                          |
| `SHIPVOICE_AUTOSCALE_MIN_SPARE`      | 2         | Empty workers to keep                           |
| `SHIPVOICE_AUTOSCALE_BOOT_S`         | 15        | Seconds from start to registered                |
| `SHIPVOICE_AUTOSCALE_MAX_WORKERS`    | 20        | Never more workers than this                    |
| `SHIPVOICE_AUTOSCALE_MIN_UPTIME_S`   | 120       | A worker runs at least this long                |
| `SHIPVOICE_AUTOSCALE_IDLE_GRACE_S`   | 60        | Empty this long before it may stop              |
| `SHIPVOICE_AUTOSCALE_MAX_UPTIME_S`   | 72000     | Up this long, it is replaced and drains         |
| `SHIPVOICE_AUTOSCALE_PROVIDER`       | none      | `modal`, or `cloudflare` (set for you there)    |
| `SHIPVOICE_AUTOSCALE_MODAL_APP`      |           | The deployed Modal app                          |
| `SHIPVOICE_AUTOSCALE_MODAL_FUNCTION` | `worker`  | Its worker function                             |

## On Modal

```python
import modal

from shipvoice.autoscale import modal as autoscale_modal

app = modal.App("front-desk")
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "shipvoice[autoscale]", "livekit-agents==1.9.6", "livekit-plugins-silero==1.9.6"
    )
    .add_local_file("agent.py", "/root/agent.py")
)
secrets = [modal.Secret.from_name("front-desk")]  # LiveKit keys, the token, the API URL


@app.function(
    image=image,
    secrets=secrets,
    cpu=(1.0, 1.0),
    memory=2048,
    timeout=24 * 3600,
    **autoscale_modal.worker_options(),
)
def worker(worker_id: str) -> int:
    return autoscale_modal.serve("/root/agent.py", worker_id)
```

`serve` runs your agent as `python agent.py start` with the worker's id and returns when it
stops; the container is not reused. Your backend uses `SHIPVOICE_AUTOSCALE_PROVIDER=modal` and
`SHIPVOICE_AUTOSCALE_MODAL_APP=front-desk` to start workers by spawning that function. Modal's
own autoscaling is not used for workers: it counts function inputs, not calls, and would stop
a container with a live call.

In the 10-at-once run with 3 spares, one call joined at 5.28 s: every call landed on a worker
already up, so that is LiveKit handing out 10 calls in the same second, not a boot.

A backend that runs outside Modal starts workers with a Modal token: set `MODAL_TOKEN_ID`
and `MODAL_TOKEN_SECRET` (from `modal token new`) in its environment. Inside Modal it needs
nothing.

Modal may preempt a function: it sends the container a stop signal, gives it a short grace
period and runs it again. For a worker that ends its live calls (the rerun boots a fresh
worker). `worker_options()` adds `nonpreemptible=True` when
`SHIPVOICE_AUTOSCALE_MODAL_NONPREEMPTIBLE=1` is set in the shell where you run `modal deploy`
(or with `worker_options(nonpreemptible=True)`); the backend never reads it.
Modal then never preempts the workers, and bills their CPU and memory at 3x the list price.
It is off by default.

If the backend itself may be down for long, `autoscale_modal.run_fallback("front-desk")` on a
schedule makes one decision straight against the database, so the minimum comes back.

## On Cloudflare

You need the Workers Paid plan, Docker and Node.js. Your packages are in `requirements.txt` or
`uv.lock`, with `shipvoice[autoscale]` among them, and your keys are in `.env.local`, with a
`SHIPVOICE_AUTOSCALE_TOKEN` you make up. In your agent's folder:

```bash
shipvoice-sdk autoscale cloudflare agent.py --name front-desk --seats 3
cd cloudflare
npm install
npx wrangler login
npx wrangler deploy --secrets-file ../.env.local
```

The first command writes a `cloudflare` folder and changes none of your files: a Worker, its
settings in `wrangler.jsonc`, and a Dockerfile that installs your packages and copies your
folder without your `.env` files. Everything in `.env.local` becomes a secret of that Worker
and reaches your agent, so your model keys work as they do on your machine.

The backend runs there too, in one small container, so you don't add the router to an app of
your own. Your first request starts it, and two empty workers come up:

```bash
curl -H "Authorization: Bearer $SHIPVOICE_AUTOSCALE_TOKEN" https://front-desk-autoscale.<you>.workers.dev/autoscale/fleet
```

`POST /fleet/down` stops it all: live calls finish first. `POST /fleet/up` starts it again.
Each call runs in its own process, so a worker needs about 0.5 GiB and 0.4 GiB per seat; the
command sets the memory from `--seats`.

### A new version

Don't run `wrangler deploy` again once calls come in. A few minutes after a deploy, Cloudflare
replaces every running container with about 20 seconds' notice, so a call still on it is cut.
Switch instead, in the `cloudflare` folder:

```bash
shipvoice-sdk autoscale cloudflare switch --secrets-file ../.env.local
```

Your agent lives on two Workers in turn, `front-desk-autoscale` and `front-desk-autoscale-b`,
with the same `agent_name`. A switch deploys the one that is not live, waits until its empty
workers are registered with LiveKit, then stops the old fleet as `POST /fleet/down` does:
LiveKit sends every new call to the new version, and each old call runs to its end. If the new
workers don't come up within 5 minutes, it stops them and leaves the live fleet as it was.
`.switch.json` in the folder keeps which Worker is live; the next switch goes back to the first.

`GET /fleet` on the old Worker lists the workers still finishing calls. Once none runs, delete
it: `npx wrangler delete --name front-desk-autoscale`, then its two container apps
(`npx wrangler containers list`). `--delete-old-after` waits for that and does both. A switch
never deploys over a Worker that is up or still finishing calls.

A provider is one method, `async spawn(worker_id)`; Railway or Fly can be another.

## Calls on Cloudflare's SFU

A worker served by `shipvoice.anysfu` (`cloudflare.run_app(server)`) has no LiveKit server to
hand it calls. `enable` works there too, with no other change to your agent:

- the seats are the worker's call cap, counted from the moment it says yes. `MAX_CALLS` wins
  if you set it;
- the worker reports that same count, once it is ready for calls;
- `stop` and `retire` drain it as a deploy does: no new call, the live ones finish, also if
  the host stops the worker while they do.

To share the calls between the workers, give them all the same Redis
([the dispatcher](https://github.com/shipvoicekit/shipvoice/tree/main/examples/anysfu/many-servers#without-a-load-balancer-of-your-own-experimental)).
Each part has one job: the backend decides how many workers there are, and the dispatcher
picks a worker with a free seat for each call. It never starts or stops one.

```sh
SHIPVOICE_DISPATCH_URL=redis://...                             # the same on every worker
SHIPVOICE_AUTOSCALE_API=https://backend.example.com/autoscale
SHIPVOICE_AUTOSCALE_TOKEN=...
SHIPVOICE_AUTOSCALE_SEATS=4
CF_TRANSPORT=webrtc
```

Workers come and go, so `PUBLIC_URL` needs something that stays. Run the same agent once more,
outside the autoscaler, with `MAX_CALLS=0`: a front door that takes no call itself and passes
each one to a worker through Redis. It is not listed in `GET /fleet` and is never stopped.

A caller turned away because every worker is full counts in the arrival rate, once per call
for phone calls. A browser that tries again counts again. A refused outgoing call does not
count.

Not on Cloudflare Containers: the container's own health check listens on the port this agent
needs.

One RealtimeKit meeting per worker (`mode="meeting"`) is not reported, so do not autoscale it.
