"""Emailing the caller during a call, from a mailbox the agent may send from
(Gmail first): send_email.

The token is the mailbox's access token, from the 'access_token' value or
SHIPVOICE_<ID>_ACCESS_TOKEN. The agent reads the address back before it
sends, so a mistyped one is caught on the call. One set of tools sends at
most three emails, to at most two addresses: build the tools once per call.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from email.message import EmailMessage
from typing import Any

from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.booking import _schema, _string, _text

logger = logging.getLogger("shipvoice.tools.mail")

EMAILS_PER_CALL = 3
ADDRESSES_PER_CALL = 2
OTHERWISE = "Offer to take a message."
_ADDRESS = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def mail_tools(factory: Any, connection: Connection) -> list[AgentTool]:
    """send_email, from this connection's mailbox."""
    sent_to: list[str] = []

    def _token() -> str:
        prefix = f"SHIPVOICE_{connection.plugin.id}_".upper()
        return (
            connection.values.get("access_token")
            or os.environ.get(prefix + "ACCESS_TOKEN", "")
        ).strip()

    async def send_email(args: Mapping[str, Any], call: Call) -> str:
        token = _token()
        if not token:
            return f"Email is not available. {OTHERWISE}"
        to = _text(args, "to").lower()
        if not _ADDRESS.match(to):
            return "That is not an email address. Ask the caller to spell it again."
        subject, text = _text(args, "subject"), _text(args, "text")
        if not subject or not text:
            return "Say what the email is about and what it says, then send it."
        if len(sent_to) >= EMAILS_PER_CALL:
            return f"This call has sent all the emails it may. {OTHERWISE}"
        if to not in sent_to and len(set(sent_to)) >= ADDRESSES_PER_CALL:
            return f"This call has emailed all the addresses it may. {OTHERWISE}"
        mime = EmailMessage()
        mime["To"] = to
        mime["Subject"] = subject
        mime.set_content(text)
        # Counted before the send, so emails sent at once stay within the limits.
        sent_to.append(to)
        try:
            await factory(connection.http(), token).send(mime, None)
        except Exception:
            sent_to.remove(to)
            logger.exception("[send_email] not sent")
            return f"The email could not be sent. {OTHERWISE}"
        return "Sent. Tell the caller to check their inbox."

    return [
        AgentTool(
            "send_email",
            "Email the caller from the business's mailbox, once they agree.",
            _schema(
                {
                    "to": _string("Their address, read back to them first."),
                    "subject": _string("The email's subject."),
                    "text": _string("What the email says, plain and short."),
                },
                ("to", "subject", "text"),
            ),
            send_email,
        )
    ]
