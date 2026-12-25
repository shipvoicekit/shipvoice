"""Cloudflare RealtimeKit meetings (experimental): ``cloudflare.run_app(server,
mode="meeting")``.

The agent joins a meeting as a participant, through Cloudflare's own RealtimeKit SDK. The
SDK is JavaScript, so it runs in an engine beside this process: a headless Chrome
(``engine="chrome"``, the default) or Node alone (``engine="node"``). ``contract`` is what
the two sides say to each other.

Nothing imports this package until ``run_app`` runs in meeting mode.
"""

from .api import RealtimeKitAPI, RealtimeKitError
from .meeting import Meeting, MeetingTransport, Person
from .server import run_app, serve_meeting

__all__ = [
    "Meeting",
    "MeetingTransport",
    "Person",
    "RealtimeKitAPI",
    "RealtimeKitError",
    "run_app",
    "serve_meeting",
]
