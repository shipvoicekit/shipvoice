"""Taking a message for the team during a call: one tool for every chat tool
alerts go to (Slack, Teams, Discord).

take_message posts the caller's name, number and reason where the team reads
its alerts, the way ShipVoice Pro's agents leave one. On its own a builder
gives the webhook, or a bot token and a channel, in SHIPVOICE_<ID>_WEBHOOK,
SHIPVOICE_<ID>_BOT_TOKEN and SHIPVOICE_<ID>_CHANNEL. One set of tools posts
at most three messages: build the tools once per call.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.plugins.alerts import Alerts, webhook_of
from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.booking import _schema, _string, _text

logger = logging.getLogger("shipvoice.tools.alerts")

MESSAGES_PER_CALL = 3
TAKEN = "The message is with the team. Tell the caller someone will call back."
NOT_SENT = (
    "The message was not sent to the team. Tell the caller it is noted, and do"
    " not promise when someone will call back."
)
NOT_CONNECTED = (
    "No team channel is connected. Ask the caller to call back during opening hours."
)


def _reach(
    connection: Connection, alerts: Alerts
) -> tuple[str, str, str | None] | None:
    """The way, secret and channel to post with, from the values or else the
    environment."""
    prefix = f"SHIPVOICE_{connection.plugin.id}_".upper()
    values = connection.values
    for way in alerts.ways:
        given = webhook_of(values) if way == "webhook" else values.get(way)
        secret = given or os.environ.get(prefix + way.upper(), "")
        if secret:
            channel = values.get("channel") or os.environ.get(prefix + "CHANNEL")
            return way, secret.strip(), (channel or "").strip() or None
    return None


def message_text(caller_name: str, callback_number: str, reason: str) -> str:
    """The message the team reads."""
    lines = [
        "New message from a call",
        f"Name: {caller_name}",
        f"Callback: {callback_number}",
    ]
    if reason:
        lines.append(f"Reason: {reason}")
    return "\n".join(lines)


def alert_tools(alerts: Alerts, connection: Connection) -> list[AgentTool]:
    """The take_message tool, posting with this connection's keys."""
    posted = 0

    async def take_message(args: Mapping[str, Any], call: Call) -> str:
        nonlocal posted
        reach = _reach(connection, alerts)
        if reach is None:
            return NOT_CONNECTED
        if posted >= MESSAGES_PER_CALL:
            return "The team already has this caller's messages. Tell the caller."
        name, number = _text(args, "caller_name"), _text(args, "callback_number")
        number = number or call.caller or ""
        if not name or not number:
            return "Ask for the caller's name and a number to call back first."
        way, secret, channel = reach
        text = message_text(name, number, _text(args, "reason"))
        wrong = await alerts.post(connection.http(), way, secret, channel, text)
        if wrong is not None:
            logger.warning("[take_message] not posted: %s", wrong)
            return NOT_SENT
        posted += 1
        return TAKEN

    return [
        AgentTool(
            "take_message",
            "Leave the team the caller's message. Call it once, as soon as you"
            " have their name and a number to call back.",
            _schema(
                {
                    "caller_name": _string("The caller's name."),
                    "callback_number": _string(
                        "The number to call back; empty for the one they call from."
                    ),
                    "reason": _string("Why they called, in a few words."),
                },
                ("caller_name",),
            ),
            take_message,
        )
    ]
