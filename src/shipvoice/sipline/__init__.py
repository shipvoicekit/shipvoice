"""A SIP line signed in from your FastAPI app: incoming calls relayed to LiveKit, outgoing calls
from LiveKit placed through the line.

    pip install "shipvoice[sipline]"

    from shipvoice.sipline import router

    app = FastAPI(lifespan=your_own_lifespan)          # left alone
    app.include_router(router(), prefix="/lines")       # reads SIPLINE_* from the environment

For a phone line that comes as a username and password (a hosted PBX extension, a Twilio SIP
domain user) rather than a trunk. The app keeps the line registered. Providers that send calls
back to the address the REGISTER came from (Twilio, most hosted PBXs behind NAT) send them to
the app's own UDP socket; with SIPLINE_RELAY_TO set to your LiveKit SIP host, the app passes
the call setup on to LiveKit. Audio goes directly between the provider and LiveKit, never
through the app. Your LiveKit agent is unchanged: a LiveKit inbound trunk for the line's user
and a dispatch rule send the call to it.

Outgoing: LiveKit's outbound trunk points at the app, which checks LiveKit's login and places
the call as the line, from the signed-in address (for providers that take calls only from a
signed-in extension). With LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET set, the app
makes what LiveKit needs at start (inbound trunk and dispatch rule to SIPLINE_AGENT, outbound
trunk to its own address), marked as its own and reused on every restart. An agent finds the
outbound trunk with outbound_trunk().

Redeploys hand the line over: each copy marks its own Contact, the newest copy removes older
copies' bindings (also one killed without SIGTERM), and a copy that stops keeps relaying its
calls in progress until they end. A device you did not start (a person's phone on the same
line) is never removed. With SIPLINE_LIVEKIT_TRUNK, the LiveKit trunk's allowed addresses
follow the app's public address, for hosts whose IP changes on every deploy.

Run one replica with one worker.
"""

import shipvoice.sipline._extra  # noqa: F401  (first: names the extra)

from ._line import MIN_FASTAPI, LineConfig, Registration, file_leader, router
from ._provision import outbound_trunk
from ._relay import Relay, RelayConfig
from ._trunk import LiveKitTrunks, TrunkAllowList

__all__ = [
    "MIN_FASTAPI",
    "LineConfig",
    "LiveKitTrunks",
    "Registration",
    "Relay",
    "RelayConfig",
    "TrunkAllowList",
    "file_leader",
    "outbound_trunk",
    "router",
]
