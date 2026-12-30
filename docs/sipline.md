# sipline: `shipvoice[sipline]`

A SIP line that comes as a username and password (a hosted PBX extension, a Twilio SIP domain
user), used by your LiveKit agent for calls in both directions. Your FastAPI app signs the line in,
the way a desk phone would. LiveKit has no way to sign in to a line itself, so the app does that part
and passes only the call setup between the provider and LiveKit. The audio goes directly between
the provider and LiveKit. The agent is an ordinary LiveKit agent.

```
incoming:  provider --SIP--> your FastAPI app --SIP--> LiveKit SIP --> your agent
outgoing:  your agent --> LiveKit SIP --SIP--> your FastAPI app --SIP--> provider
           \______________ audio (RTP), direct, never through the app ______________/
```

Reading and writing SIP messages and the digest login use
[aiosipua](https://pypi.org/project/aiosipua/) (MIT), pinned to an exact version. The sign-in loop,
the relay and the LiveKit setup are this package's own.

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
redeploy signs the old copy out. [examples/sipline](../examples/sipline) has the app, the agent and
a Dockerfile.

### Settings (environment variables)

The line:

| variable | example | what |
| --- | --- | --- |
| `SIPLINE_REGISTRAR` | `yourdomain.sip.twilio.com` | the provider's SIP domain or registrar |
| `SIPLINE_USER`, `SIPLINE_PASSWORD` | | the line's login |
| `SIPLINE_AUTH_USER` | | only when the auth name differs from the user |
| `SIPLINE_DOMAIN` | | only when the line's domain differs from the registrar |
| `SIPLINE_PROXY` | `pbx.example.net:5060` | where to send the sign-in when the login domain does not itself point at the phone server (no DNS record, or another host answers SIP) |
| `SIPLINE_RELAY_TO` | `xxxx.sip.livekit.cloud:5060` | your LiveKit project's SIP host; turns incoming calls on |
| `SIPLINE_AGENT` | `front-desk` | your agent's `agent_name`; the app routes incoming calls to it |
| `SIPLINE_PROVIDERS` | `198.51.100.0/24` | addresses allowed to send you calls, comma separated. The registrar's own addresses always are, and Twilio's for a Twilio domain. Set it when another provider sends calls from other addresses |
| `SIPLINE_LOCAL_PORT` | `5070` | a fixed UDP port (default: any free port) |
| `SIPLINE_EXPIRES` | `600` | registration lifetime asked for, in seconds |
| `SIPLINE_DRAIN` | `300` | on shutdown, keep relaying calls in progress this long |
| `SIPLINE_KEEPALIVE` | `25` | seconds between small pings to the provider that keep the network path open; `0` turns them off |
| `SIPLINE_TAKEOVER` | `true` | sign in alongside other devices on the line, which stay signed in (default: report a conflict and wait) |
| `SIPLINE_NAME` | | a name for the line in `GET /lines` |
| `SIPLINE_LINE_KEY` | | the marker on this app's own sign-ins (default: from the user and registrar). Only to run two separate apps on one line |
| `SIPLINE_TRUNK_STALE_AFTER` | `1800` | with `SIPLINE_LIVEKIT_TRUNK`: remove an address the app added once unseen this many seconds |
| `SIPLINE_LIVEKIT_TRUNK` | `ST_...` | only if you made the inbound trunk yourself: the app keeps that trunk's allowed address current and makes no inbound trunk or dispatch rule of its own |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | | your LiveKit project; the app sets LiveKit up with them (section 2) |

Outgoing calls:

| variable | example | what |
| --- | --- | --- |
| `SIPLINE_OUT_ADDRESS` | `proxy.example.net:31234` | the public host:port where LiveKit reaches the app. On Railway leave it unset: the TCP proxy's address is read from `RAILWAY_TCP_PROXY_DOMAIN` and `RAILWAY_TCP_PROXY_PORT` |
| `SIPLINE_OUT_TRANSPORT` | `tcp` | how LiveKit reaches that address (default `tcp`) |
| `SIPLINE_OUT_TCP_PORT` | `5070` | the TCP port the app listens on for LiveKit. Default: Railway's `RAILWAY_TCP_APPLICATION_PORT`, else `SIPLINE_LOCAL_PORT` |
| `SIPLINE_OUT_CALLER` | | the caller user shown to the provider (default: the line's user) |
| `SIPLINE_OUT_NUMBER_FORMAT` | `digits` | how the dialed number is sent: `digits` (no `+`), `plus`, or `as-is` |
| `SIPLINE_OUT_USER`, `SIPLINE_OUT_PASSWORD` | | the login LiveKit uses toward the app. Leave unset: it is derived from `LIVEKIT_API_SECRET`, the same on every copy, and never printed |
| `SIPLINE_AUTO_LIVEKIT` | `false` | turn the automatic LiveKit setup off (default: on when the LiveKit keys are set) |

Outgoing calls are on when the app has an address LiveKit can reach and the LiveKit keys are set.
When they are off, the log and `GET /lines` say why, and incoming calls are not affected.

`GET /lines` shows each line's state, never its login or addresses. Leave `SIPLINE_CONTACT` unset: a fixed Contact turns off the redeploy handover below.
On Railway, set `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` to at least `SIPLINE_DRAIN`.

### On Railway

1. Deploy the app (the example Dockerfile works as it is).
2. Under the service's Networking, add a TCP proxy to the port in `SIPLINE_LOCAL_PORT`, for
   example `5070`. Railway then sets `RAILWAY_TCP_PROXY_DOMAIN`, `RAILWAY_TCP_PROXY_PORT` and
   `RAILWAY_TCP_APPLICATION_PORT`, and the app uses them for outgoing calls.
3. Set `PORT=8080`. Without it, Railway can hand the proxied port to uvicorn, which then fails with
   "address already in use".

### What it does on a redeploy

- Each copy marks its own Contact. The newest copy removes older copies' bindings, also those of a
  copy killed without SIGTERM. An older copy that sees a newer one steps back. It checks every
  minute, and signs in again once no newer copy holds the line, for example after a deploy that
  failed.
- A device you did not start, such as a person's phone on the same line, is never removed. When
  the provider reports one, the line reports a conflict and keeps checking, unless
  `SIPLINE_TAKEOVER` is set. Some providers do not report other devices: a sign-in request that
  changes nothing lists none, and the answer to a real sign-in lists only the device that sent it.
  So no conflict means none reported by the provider, not that no other phone is signed in.
- If the UDP port is busy at start, the app keeps trying and `GET /lines` says so.
- Some providers allow one phone per login and list only the newest one. Before each renewal and before signing out, a copy asks who holds the line (a sign-in request that changes nothing). If a newer copy holds it, the older copy neither renews nor signs out. A provider that does not answer that question gets plain renewals, as before.
- A copy that stops keeps its socket open while it has calls in progress, incoming or outgoing, so
  their hang-ups still reach the provider.

## 2. LiveKit: nothing to set up by hand

With `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` set, the app finds or makes what
LiveKit needs at every start, and marks each object as its own in its metadata:

- an inbound trunk for the line's user, open only to the app's public address (made once that
  address is known, so it is never open to everyone, and only when `SIPLINE_AGENT` is set),
- a dispatch rule from that trunk to `SIPLINE_AGENT`,
- an outbound trunk that dials the app itself (only when outgoing calls are on).

It is safe to repeat. A start reuses what is marked as its own, updates it when the settings
changed, and creates only what is missing. Objects not marked as its own are never changed or
deleted. If another trunk already has the line's number, nothing is created and the conflict is
reported.

## 3. The agent

Incoming calls need no change in the agent. The caller's details arrive as participant attributes:
`sip.phoneNumber` (caller ID as the provider sent it), `sip.trunkPhoneNumber` (the line user),
`sip.hostname`, and with `include_headers` every SIP header as `sip.h.<name>`.

Start the agent session right away. LiveKit keeps the caller ringing until the agent's session has
started, so an agent that waits for the call to be "active" first never answers.

For an outgoing call, look up the trunk the app made and dial through it:

```python
from livekit import api
from shipvoice.sipline import outbound_trunk

async with api.LiveKitAPI() as lk:
    await lk.sip.create_sip_participant(
        api.CreateSIPParticipantRequest(
            sip_trunk_id=await outbound_trunk(),  # the app's trunk, found by its marker
            sip_call_to="+14165550123",
            room_name="out-1",
            participant_identity="callee",
            wait_until_answered=True,
        )
    )
```

`outbound_trunk()` takes `line="user@domain"` when the project has more than one sipline line.
Hanging up from the agent, in either direction, sends the BYE through your app to the provider.

## Limits

- Tested live on two providers (see Tested). Others should work the same way but have not been
  tried.
- One login, one phone. If another phone signs in with the same login, the provider decides which
  one rings, and calls may not reach sipline. Give sipline its own extension or login. sipline does
  not sign out and back in on renewals to win the line back.
- Other phones on the line are shown only as far as the provider reports them. Some report none
  even while another phone is signed in (see "What it does on a redeploy").
- No `MD5-sess` login. A provider that asks for it gets a refused login, reported in `GET /lines`.
  MD5 and SHA-256 work, with and without `qop=auth`.
- A redeploy that keeps the same UDP port while a call is up can leave the line signed out until
  that call ends.
- A copy killed without SIGTERM keeps its binding until it expires. Where the shortest
  registration is 600 seconds, so the line can point at the dead copy for about 11 minutes, unless
  a newer copy removes it first.
- A call still ringing during a restart is lost; calls already answered keep their audio and
  their hang-up.
- On the TCP port LiveKit dials, one message may have at most 64 KB of headers and 1 MB of body;
  a peer that sends more has its connection closed. At most 256 connections are open at once. A
  connection that has not sent LiveKit's login within 20 seconds is closed, and so is one with no
  call on it and nothing sent for 3 minutes. A call's connection stays open while the call lasts,
  however quiet: LiveKit sends no keep-alives over TCP.
- A request in an outgoing call that LiveKit sends over TCP (a hang-up, a re-INVITE) goes to
  the provider over UDP, so the app resends it on the usual SIP timers until the provider gives a
  final answer, for at most 32 seconds (or the drain time, if shorter). A copy that is draining
  stays up until those answers arrive, so a hang-up passed on just before it stops is not lost.
- An outgoing call counts as live for at most 4 hours. After that its connection may close, its
  route carries only its hang-up, and a provider's challenge is answered only for that hang-up. A
  call that never gets a hang-up cannot hold a connection longer.
- A copy that starts during a call (a redeploy) carries the call on from what the call's own
  messages carry, signed with a key that is the same on every copy. A hang-up is taken from
  any address. Other requests from LiveKit's side (a re-INVITE, a transfer) are taken only from
  the address the call came from, so a transfer after LiveKit reconnects from another address,
  or after a redeploy behind a proxy that shows other addresses, fails.
- Requests from the provider's side go to the address LiveKit gave when it placed the call (its
  proxy, if it sent one, else its Contact). A re-INVITE that changes LiveKit's Contact is not
  followed.
- LiveKit's To override (`sip_to_header` or a trunk's To settings) is refused with 403: LiveKit
  signs its login for the number it dials, and sipline checks that the login names the number in
  the request. Set the number with `sip_call_to` only.
- LiveKit dials outgoing calls over TCP. Over UDP, LiveKit's address must not be inside
  `SIPLINE_PROVIDERS`, or its calls are taken for the provider's.
- Each login LiveKit sends is for one number and is accepted once; a redial gets a new challenge.
- Two deployments of the same line in one LiveKit project share its trunks, so each sets the
  trunk address to its own. Run one deployment per line and LiveKit project.

## Tested

Live, with LiveKit Cloud, on two providers.

- First provider (a temporary SIP domain): from a Mac, and on Railway with redeploys during calls.
  Incoming: the new copy took over in 0.1 to 2 s, and a call in progress kept its audio and its
  hang-up. Outgoing: answered in under a second, audio both ways, and a redeploy during the call
  kept its audio and its hang-up. A call quiet for longer than the sign-in renewal kept its
  connection and got its hang-up.
- Second provider (a business phone system that drops our Contact parameters, sends unsolicited
  voicemail NOTIFYs and drops `;transport=tcp` from an ACK's Request-URI): incoming calls answered
  in about 0.5 s and an outgoing call, both with clean hang-ups.

Not yet tested live: a call past the sign-in expiry on the second provider, many calls at once,
very long calls, and hosts other than Railway.
