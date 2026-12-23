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

See [Production](https://github.com/shipvoicekit/livekit-any-sfu/blob/main/docs/guide/production.md) for what each setting does.
