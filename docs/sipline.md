# sipline: `shipvoice[sipline]`

A SIP line that comes as a username and password (a hosted PBX extension, a Twilio SIP domain
user) answered by your LiveKit agent. Your FastAPI app signs the line in. Calls come back to that
app's UDP socket, and it passes only the call setup on to LiveKit. The audio goes directly between
the provider and LiveKit. The agent is an ordinary LiveKit agent.

```
provider (Twilio, a PBX) --SIP--> your FastAPI app --SIP--> LiveKit SIP --> your agent
          \______________ audio (RTP), direct, never through the app ______/
```

This covers incoming calls. Outgoing calls are not part of it yet.

## 1. The FastAPI app

```bash
pip install "shipvoice[sipline]"
```

```python
from fastapi import FastAPI
from shipvoice.sipline import router

app = FastAPI(lifespan=your_own_lifespan)  # left alone
# Signs the line in. GET /lines shows its state.
app.include_router(router(), prefix="/lines")
```

Run one replica with one worker, and let uvicorn receive SIGTERM (`exec uvicorn ...`), so a
redeploy signs the old copy out. [examples/sipline](../examples/sipline) has the app and a
Dockerfile.

Settings (environment variables):

| variable | example | what |
| --- | --- | --- |
| `SIPLINE_REGISTRAR` | `yourdomain.sip.twilio.com` | the provider's SIP domain or registrar |
| `SIPLINE_USER`, `SIPLINE_PASSWORD` | | the line's login |
| `SIPLINE_AUTH_USER` | | only when the auth name differs from the user |
| `SIPLINE_RELAY_TO` | `xxxx.sip.livekit.cloud:5060` | your LiveKit project's SIP host; turns the relay on |
| `SIPLINE_PROVIDERS` | `198.51.100.0/24` | addresses allowed to send you calls, comma separated. The registrar's own addresses always are, and Twilio's for a Twilio domain. Set it when another provider sends calls from other addresses |
| `SIPLINE_LOCAL_PORT` | `5070` | a fixed UDP port (default: any free port) |
| `SIPLINE_EXPIRES` | `600` | registration lifetime asked for, in seconds |
| `SIPLINE_DRAIN` | `300` | on shutdown, keep relaying calls in progress this long |
| `SIPLINE_LIVEKIT_TRUNK` | `ST_...` | optional: keep this LiveKit trunk's allowed address current |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | | only with `SIPLINE_LIVEKIT_TRUNK` |
| `SIPLINE_TAKEOVER` | `true` | sign in alongside other devices on the line, which stay signed in (default: report a conflict and wait) |

`GET /lines` shows each line's state, never its login or addresses. Set `SIPLINE_NAME` to give the line a
name there.

Leave `SIPLINE_CONTACT` unset. On Railway, set `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` to at least
`SIPLINE_DRAIN`.

What it does on a redeploy:

- Each copy marks its own Contact. The newest copy removes older copies' bindings, also those of a
  copy killed without SIGTERM. An older copy that sees a newer one steps back. It checks
  every minute, and signs in again once no newer copy holds the line, for example after a deploy that failed.
- A device you did not start, such as a person's phone on the same line, is never removed. The
  line reports a conflict and keeps checking, unless `SIPLINE_TAKEOVER` is set.
- If the UDP port is busy at start, the app keeps trying and `GET /lines` says so.
- A copy that stops keeps its socket open while it has calls in progress, so their hang-ups still
  reach the provider.
- With `SIPLINE_LIVEKIT_TRUNK`, the trunk's allowed addresses follow the app's public address. It
  adds its own address, removes only addresses it added once they are stale, and never writes an
  empty list.

## 2. LiveKit: one-time setup

An inbound trunk for the line's user and a dispatch rule to your agent.
[examples/sipline/setup_livekit.py](../examples/sipline/setup_livekit.py) creates both:

- `numbers=[SIPLINE_USER]`: the relay sends `INVITE sip:<user>@<LiveKit SIP host>`.
- `allowed_addresses`: your host's fixed public IP, or a placeholder such as `192.0.2.1/32` when
  the app keeps it current through `SIPLINE_LIVEKIT_TRUNK`. Never leave it empty: an empty list
  accepts calls from anyone.
- A dispatch rule that sends each call to your agent's `agent_name`.

## 3. The agent

Unchanged. The caller's details arrive as participant attributes: `sip.phoneNumber` (caller ID as
the provider sent it), `sip.trunkPhoneNumber` (the line user), `sip.hostname`, and with
`include_headers` every SIP header as `sip.h.<name>`. Hanging up from the agent sends the BYE back
through your app to the provider.

## Tested

Live, on a temporary Twilio SIP domain and LiveKit Cloud: from a Mac, and on Railway with
redeploys during calls (the new copy took over in 0.1 to 2 s; a call in progress kept its audio
and its hang-up). Not yet tested: any provider other than
Twilio, hosts other than Railway, long calls, many calls at once, and outgoing calls.
