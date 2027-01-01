# Many servers behind one address

Two (or more) servers run the same `agent.py` from the [Cloudflare](../cloudflare) or
[Daily](../daily) example, behind [Caddy](https://caddyserver.com). Any load balancer that
can route by path, check health over HTTP and pass WebSockets works the same way.

```
                    https://agent.example.com  (PUBLIC_URL)
                                Caddy
             /box1/* ──────────┐      ┌────────── /box2/*
     anything else, to a ready │      │ server
                       10.0.0.11:8080   10.0.0.12:8080
                    BOX_URL=.../box1     BOX_URL=.../box2
```

## Files

- [`Caddyfile`](Caddyfile): the load balancer. `/box1/...` goes to server 1 and `/box2/...`
  to server 2. Anything else goes to a server whose `/readyz` answers 200.
- [`agent.service`](agent.service): a systemd unit for each server, with a stop grace period
  as long as `DRAIN_TIMEOUT`.

## Each server's `.env`

```sh
PUBLIC_URL=https://agent.example.com      # the same on every server
BOX_URL=https://agent.example.com/box1    # box1, box2, ... one per server
LOAD_THRESHOLD=0.7                        # LiveKit's production default
DRAIN_TIMEOUT=3600
# plus the transport's own settings (CF_APP_ID, CF_SIP_*, DAILY_*, ...) and your models'
```

## Phone calls

Run `phone-setup` once, from any server, with `PUBLIC_URL` set to the load balancer. The SIP
webhook (Cloudflare) or the Twilio voice URL (Daily) then points at the load balancer, and
every server keeps it there when it starts.

## Add a server

1. Start it with the next `BOX_URL` (`.../box3`).
2. Add a `handle_path /box3/*` block, and its address to the `reverse_proxy` list.
3. Reload Caddy: `caddy reload`.

## Deploy without cutting calls

Stop and update one server at a time. `systemctl restart agent` sends SIGTERM:

- `/readyz` turns 503 at once, so Caddy sends no new calls there.
- Live calls finish, up to `DRAIN_TIMEOUT`.
- Then the server stops and starts again on the new code.

## Without a load balancer of your own (experimental)

On a host that gives replicas no address of their own, such as Railway, let the Cloudflare
servers share the calls through a Redis instead. No Caddy, no `BOX_URL`, the same `agent.py`:

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/dispatcher-dark.png">
    <img src="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/dispatcher-light.png" alt="A new call lands on worker 1, which is full. Its dispatcher asks Redis who is free, and worker 2 takes the call. All three workers are replicas of one service, each with your agent and a dispatcher inside." width="100%">
  </picture>
</p>

```sh
pip install "shipvoice[cloudflare,dispatch]"   # Python 3.12 or newer
```

```sh
PUBLIC_URL=https://agent.example.com      # the same on every server
SHIPVOICE_DISPATCH_URL=redis://...        # the same on every server
CF_TRANSPORT=webrtc
MAX_CALLS=10                              # calls one server takes
DRAIN_TIMEOUT=3600
```

A new call goes to the least busy server with room, whichever server the request reached.
A full server passes calls on, a stopping one finishes its calls, and if one crashes the
others hang up its phone calls so nobody stays on a silent line. With Twilio, that needs
`TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` on every server. On Railway, set the health
check to `/healthz` and `RAILWAY_DEPLOYMENT_DRAINING_SECONDS=3600`.

The servers share calls, but none of them starts another. To add and remove servers with the
number of calls, use `shipvoice.autoscale`: see
[Calls on Cloudflare's SFU](../../../docs/autoscale.md#calls-on-cloudflares-sfu).

Place, list and end calls from your own backend:

```python
from shipvoice.anysfu.dispatch import DispatchAPI

async with DispatchAPI() as dispatch:  # reads SHIPVOICE_DISPATCH_URL
    call = await dispatch.dial("+15551234567", metadata={"name": "John Doe"})
    print(await dispatch.list_calls())
    await dispatch.end_call(call.id)
```

See [Any SFU in production](https://docs.shipvoice.dev/anysfu/production) for what each setting does.
