"""Daily transport.

``run_app(server)`` serves a LiveKit ``AgentServer`` in a Daily room: it creates a private
room, joins it as the agent and prints a link to join. ``serve_room``, ``DailyBot`` and
``DailyTransport`` are the lower-level pieces. With ``DAILY_PHONE_TOKEN`` set it also answers
a Twilio number's calls, one Daily room per call (see ``phone``). Needs
``pip install "shipvoice[daily]"``.
"""

import shipvoice.anysfu.transports.daily._extra  # noqa: F401  (first: names the extra)

from .api import DailyError, DailyREST, Room
from .server import run_app, serve_room
from .transport import AGENT_FORMAT, CALLER_FORMAT, DailyBot, DailyTransport

__all__ = [
    "AGENT_FORMAT",
    "CALLER_FORMAT",
    "DailyBot",
    "DailyError",
    "DailyREST",
    "DailyTransport",
    "Room",
    "run_app",
    "serve_room",
]
