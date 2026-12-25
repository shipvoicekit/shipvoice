"""Cloudflare Realtime SFU (Serverless SFU) transport.

``run_app(server)`` serves a LiveKit ``AgentServer`` here, and with ``mode="meeting"`` it
joins a RealtimeKit meeting instead (``realtimekit``, loaded only then). ``create_app`` is the same server
as an aiohttp app. ``CloudflareAdapters`` and ``CloudflareTransport`` are the lower-level
pieces for running your own server. ``phone`` adds phone calls through SIP dial-in.
``latest_frame`` and ``with_latest_frame`` hand the caller's video to the LLM.
"""

import shipvoice.anysfu.transports.cloudflare._extra  # noqa: F401  (first: names the extra)
from shipvoice.anysfu._core.video import latest_frame, with_latest_frame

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
    "latest_frame",
    "run_app",
    "with_latest_frame",
]
