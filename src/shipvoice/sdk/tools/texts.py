"""Texting the caller during a call, through the client's own carrier
(Twilio first): send_sms and get_message_status.

send_sms texts the caller, or a number they give, from the number in
SHIPVOICE_<ID>_FROM_NUMBER (or the 'from_number' value). get_message_status
says whether a text this agent sent arrived. One set of tools sends at most
three texts, to at most two numbers, and checks at most five times: build
the tools once per call. The sentences are the ones ShipVoice Pro's agents
hear. ShipVoice Pro also keeps a do-not-contact list; on its own a builder
keeps their own.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.plugins.carriers import CarrierRefused
from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.booking import _schema, _string, _text

logger = logging.getLogger("shipvoice.tools.texts")

TEXTS_PER_CALL = 3
NUMBERS_PER_CALL = 2
CHECKS_PER_CALL = 5
OTHERWISE = "Offer to email it instead."
_ARRIVED = {"delivered", "read"}
_ARRIVING = {"accepted", "queued", "sending", "sent", "scheduled"}


def status_said(found: Mapping[str, Any]) -> str:
    """A text's status as a line the agent can act on."""
    status = str(found.get("status") or "")
    if status in _ARRIVED:
        return f"The text was {status}. Ask the caller whether they have it."
    if status in _ARRIVING:
        return "The text is on its way. It can take a minute to arrive."
    if status in {"undelivered", "failed", "canceled"}:
        code = found.get("error_code")
        why = f" (carrier error {code})" if code else ""
        return f"The text did not arrive{why}. {OTHERWISE}"
    return "The carrier has not said how the text went yet."


def text_tools(carrier: Any, connection: Connection) -> list[AgentTool]:
    """send_sms and get_message_status, on this connection's account."""
    sent_to: list[str] = []
    mine: set[str] = set()
    asked = 0

    def _sender() -> str:
        prefix = f"SHIPVOICE_{connection.plugin.id}_".upper()
        return (
            connection.values.get("from_number")
            or os.environ.get(prefix + "FROM_NUMBER", "")
        ).strip()

    async def send_sms(args: Mapping[str, Any], call: Call) -> str:
        sender = _sender()
        if not connection.values or not sender:
            return f"Texts cannot be sent on this call. {OTHERWISE}"
        body = _text(args, "body")
        if not body:
            return "Say what the text should say, then send it."
        to = _text(args, "to") or call.caller or ""
        if not to:
            return "Ask for the number to text, then send it."
        if len(sent_to) >= TEXTS_PER_CALL:
            return f"This call has sent all the texts it may. {OTHERWISE}"
        if to not in sent_to and len(set(sent_to)) >= NUMBERS_PER_CALL:
            return f"This call has texted all the numbers it may. {OTHERWISE}"
        # Counted before the send, so texts sent at once stay within the limits.
        sent_to.append(to)
        try:
            sid = await carrier.send_text(
                connection.http(), connection.values, sender=sender, to=to, body=body
            )
        except CarrierRefused as error:
            sent_to.remove(to)
            logger.warning("[send_sms] not sent: %s", error)
            return f"{str(error).rstrip()} {OTHERWISE}"
        except Exception:
            sent_to.remove(to)
            logger.exception("[send_sms] not sent")
            return f"The text could not be sent. {OTHERWISE}"
        mine.add(sid)
        shown = "the caller" if to == call.caller else to
        ref = f" Its ID is {sid}, for get_message_status." if sid else ""
        return f"Texted {shown}. Tell the caller it is on its way.{ref}"

    async def get_message_status(args: Mapping[str, Any], call: Call) -> str:
        nonlocal asked
        sid = _text(args, "message_sid")
        if sid not in mine:
            return "That is not a text this call sent."
        if asked >= CHECKS_PER_CALL:
            return "This call has asked after its texts all the times it may."
        asked += 1
        try:
            found = await carrier.message(connection.http(), connection.values, sid)
        except Exception:
            logger.exception("[get_message_status] not done")
            return "The text could not be checked right now."
        if found is None:
            return "The carrier has not said how the text went yet."
        return status_said(found)

    return [
        AgentTool(
            "send_sms",
            "Text the caller something they asked for: an address, a time, a"
            " confirmation, a link.",
            _schema(
                {
                    "body": _string("The text itself, short and plain."),
                    "to": _string(
                        "A number the caller gave for the text, read back to them"
                        " first; empty for the number they call from."
                    ),
                },
                ("body",),
            ),
            send_sms,
        ),
        AgentTool(
            "get_message_status",
            "Check whether a text you sent on this call arrived, when the caller"
            " says they do not have it.",
            _schema(
                {"message_sid": _string("The ID send_sms gave when it sent the text.")},
                ("message_sid",),
            ),
            get_message_status,
        ),
    ]
