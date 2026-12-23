"""Cloudflare Realtime SFU (Serverless SFU) transport.

``run_app(server)`` serves a LiveKit ``AgentServer`` here. ``create_app`` is the same server
as an aiohttp app. ``CloudflareAdapters`` and ``CloudflareTransport`` are the lower-level
pieces for running your own server. ``phone`` adds phone calls through SIP dial-in.
"""

import shipvoice.anysfu.transports.cloudflare._extra  # noqa: F401  (first: names the extra)

from .api import CloudflareError, RealtimeSFU
from .phone import PhoneConfig, PhoneLine
from .server import create_app, run_app
from .transport import WIRE_FORMAT, CloudflareAdapters, CloudflareTransport

__all__ = [
    "WIRE_FORMAT",
    "CloudflareAdapters",
    "CloudflareError",
    "CloudflareTransport",
    "PhoneConfig",
    "PhoneLine",
    "RealtimeSFU",
    "create_app",
    "run_app",
]
