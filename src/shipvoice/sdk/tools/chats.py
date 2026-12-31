"""Messaging the caller during a call: the same three tools for every chat
service (Photon first).

send_message writes to the caller, or to a number or address they give: by
email to an address, else by iMessage where the number has it and as a text
otherwise. get_recent_messages reads what the caller wrote lately, so the
agent knows what was said. check_message asks whether a sent message arrived.

One set of tools sends at most three messages, to at most two people, and
checks at most five times: build the tools once per call. The sentences are
the ones ShipVoice Pro's agents hear. ShipVoice Pro also keeps a
do-not-contact list; on its own a builder keeps their own.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.plugins.chats import ChatMessage, ChatsRefused
from shipvoice.sdk.plugins.crm import Session
from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.booking import _schema, _string, _text

logger = logging.getLogger("shipvoice.tools.chats")

MESSAGES_PER_CALL = 3
PEOPLE_PER_CALL = 2
CHECKS_PER_CALL = 5
RECENT_MAX = 20
OTHERWISE = "Offer to text or email it another way."
SAID = {
    "imessage": "iMessage",
    "sms": "a text",
    "whatsapp": "WhatsApp",
    "whatsapp_business": "WhatsApp",
    "telegram": "Telegram",
    "email": "email",
}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# A message's words in Photon's own status names.
_ARRIVED = {"delivered"}
_ARRIVING = {"dispatched", "accepted"}


def _digits(number: str | None) -> str:
    return re.sub(r"\D", "", number or "")


def _same_number(a: str | None, b: str | None) -> bool:
    """Two numbers are the same when their digits agree, a country code aside."""
    x, y = _digits(a), _digits(b)
    if len(x) < 7 or len(y) < 7:
        return False
    return (
        x == y or (x.endswith(y) and len(y) >= 10) or (y.endswith(x) and len(x) >= 10)
    )


def _words(message: ChatMessage) -> str:
    """The words of a message: its text, or the text parts of a group, or a
    note that something else came."""
    content = message.content
    kind = content.get("type")
    if kind == "text":
        return str(content.get("text") or "")
    if kind == "group":
        parts = [
            str(part.get("text") or "")
            for part in content.get("parts") or []
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        if any(parts):
            return "\n".join(p for p in parts if p)
    if kind in ("attachment", "voice"):
        return "[The person sent an attachment.]"
    return ""


def chat_tools(chats: Any, connection: Connection) -> list[AgentTool]:
    """send_message, get_recent_messages and check_message."""
    sent_to: list[str] = []
    sent_ids: set[str] = set()
    asked: list[str] = []
    senders: dict[str, str] = {}

    async def session() -> Session:
        opened: Session = await chats.open(connection.http(), connection.values)
        return opened

    async def sender(s: Session, platform: str) -> str | None:
        """The account's own line on this platform: the newest one a message
        came to."""
        if platform not in senders:
            found = await chats.messages(
                connection.http(),
                s,
                platform=platform,
                direction="received",
                page_size=1,
            )
            line = found[0].line if found else None
            if line is None:
                return None
            senders[platform] = line.id
        return senders[platform]

    async def send_message(args: Mapping[str, Any], call: Call) -> str:
        text = _text(args, "body")
        if not text:
            return "Say what the message should say, then send it."
        given = _text(args, "to")
        email = given.lower() if _EMAIL.match(given) else None
        address = email or given or call.caller
        if not address:
            return "There is no number or address to write to. Ask for one."
        if len(sent_to) >= MESSAGES_PER_CALL:
            return "This call has sent all the messages it may."
        if address not in sent_to and len(set(sent_to)) >= PEOPLE_PER_CALL:
            return "This call has written to all the people it may."
        tries = [
            p
            for p in (["email"] if email else ["imessage", "sms"])
            if p in chats.platforms
        ]
        last: Exception | None = None
        made: ChatMessage | None = None
        used = tries[0] if tries else ""
        # Counted before the send, so messages sent at once stay within the limits.
        sent_to.append(address)
        try:
            s = await session()
            for platform in tries:
                try:
                    line = await sender(s, platform)
                    if line is None:
                        continue
                    person = await chats.user(connection.http(), s, platform, address)
                    space = await chats.space(
                        connection.http(), s, platform, [line, person.id]
                    )
                    made = await chats.send_text(
                        connection.http(),
                        s,
                        space_id=space,
                        sender_id=line,
                        text=text,
                        subject="A message for you" if platform == "email" else None,
                    )
                except ChatsRefused as refused:
                    logger.info(
                        "[send_message] %s not sent (%s)", platform, refused.code
                    )
                    last = refused
                    continue
                used = platform
                break
        except Exception:
            sent_to.remove(address)
            logger.exception("[send_message] not sent")
            return f"The message could not be sent. {OTHERWISE}"
        if made is None:
            sent_to.remove(address)
            if last is not None:
                return f"Photon did not take the message: {last} {OTHERWISE}"
            return f"There is no line that can write to them yet. {OTHERWISE}"
        if made.id:
            sent_ids.add(made.id)
        said = f" Its ID is {made.id}, for check_message." if made.id else ""
        return f"Sent {address} {SAID.get(used, used)}. Tell the caller it is on its way.{said}"

    async def get_recent_messages(args: Mapping[str, Any], call: Call) -> str:
        if not call.caller:
            return "The caller has not written to this business before."
        try:
            wanted = max(1, min(int(args.get("limit") or 10), RECENT_MAX))
        except (TypeError, ValueError):
            wanted = 10
        found: list[tuple[str, str, str, str]] = []
        own_line = False  # the caller ID is one of the business's own lines
        try:
            s = await session()
            for platform in ("imessage", "sms", "whatsapp_business"):
                if platform not in chats.platforms:
                    continue
                try:
                    items = await chats.messages(
                        connection.http(), s, platform=platform, page_size=50
                    )
                except ChatsRefused:
                    continue
                for item in items:
                    who, line = item.sent_by, item.line
                    agent = who is not None and who.kind == "agent"
                    # The business's own line: who sent it when the business wrote,
                    # the line it came to when a customer wrote.
                    ours = who if agent else line
                    if _same_number(ours.handle if ours else None, call.caller):
                        own_line = True
                        continue
                    # The customer: who it went to, or who wrote it.
                    theirs = line if agent else who
                    if not _same_number(theirs.handle if theirs else None, call.caller):
                        continue
                    found.append(
                        (
                            item.created_at,
                            "agent" if agent else "caller",
                            SAID.get(platform, platform),
                            _words(item),
                        )
                    )
        except Exception:
            logger.exception("[get_recent_messages] not read")
            return "The messages could not be read right now."
        if own_line:
            # A call that shows the business's own number would otherwise read every
            # customer's messages; the number is easy to fake.
            return "Messages cannot be read on this call."
        if not found:
            return "The caller has not written to this business before."
        found.sort(key=lambda m: m[0])
        lines = [
            f"{at} {who} on {channel}: {text}"
            for at, who, channel, text in found[-wanted:]
        ]
        return "Recent messages, oldest first: " + " | ".join(lines)

    async def check_message(args: Mapping[str, Any], call: Call) -> str:
        if len(asked) >= CHECKS_PER_CALL:
            return "This call has asked after its messages all the times it may."
        ref = _text(args, "message_id")
        if ref not in sent_ids:
            return "That is not an ID send_message gave."
        try:
            found = await chats.message(connection.http(), await session(), ref)
        except ChatsRefused as refused:
            if refused.status == 404:
                return "Photon has no message with that ID."
            return "The message could not be checked right now."
        except Exception:
            logger.exception("[check_message] not done")
            return "The message could not be checked right now."
        asked.append(ref)
        status = found.status
        if status in _ARRIVED:
            return f"The message was {status}. Ask the caller whether they have it."
        if status in _ARRIVING:
            return "The message is on its way. It can take a minute to arrive."
        if status == "failed":
            return f"The message did not arrive. {OTHERWISE}"
        return "Photon has not said how the message went yet."

    return [
        AgentTool(
            "send_message",
            "Message the caller something they asked for: an address, a time, a"
            " confirmation, a link. It goes by iMessage where their number has it,"
            " else as a text, or by email to an address.",
            _schema(
                {
                    "body": _string("The message itself, short and plain."),
                    "to": _string(
                        "A number or email address the caller gave; read it back to"
                        " them first. Leave it out to message the number they are"
                        " calling from."
                    ),
                },
                ("body",),
            ),
            send_message,
        ),
        AgentTool(
            "get_recent_messages",
            "Read what the caller wrote to this business by iMessage, text or"
            " WhatsApp lately, so you know what was already said.",
            _schema(
                {"limit": {"type": "integer", "description": "How many, at most 20."}}
            ),
            get_recent_messages,
        ),
        AgentTool(
            "check_message",
            "Check whether a message you sent on this call arrived, when the caller"
            " says they do not have it.",
            _schema(
                {"message_id": _string("The ID send_message gave when it sent it.")},
                ("message_id",),
            ),
            check_message,
        ),
    ]
