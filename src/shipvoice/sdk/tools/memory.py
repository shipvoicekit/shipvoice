"""A caller's memory during a call, for every memory service (Mem0, Zep and Memanto):
<id>_remember keeps a short note for the caller's next call, <id>_recall finds
what was kept.

The memory belongs to the caller's phone number, from the call, never from a
tool argument: the model cannot name another person. With no number, or a
withheld one (anonymous, restricted and the like), memory is off for the call,
or every withheld caller would share one memory. A number can be faked, so
memory is a convenience, never proof of who someone is.

The key is the 'key' value or SHIPVOICE_<ID>_KEY, and a self-hosted service's
address 'url' or SHIPVOICE_<ID>_URL. 'scope' or SHIPVOICE_<ID>_SCOPE keeps two
businesses on one account apart. One set of tools keeps at most five notes:
build the tools once per call.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from pydantic import SecretStr

from shipvoice.memory import Memory
from shipvoice.sdk.feature import Feature
from shipvoice.sdk.tools import AgentTool, Call
from shipvoice.sdk.tools.booking import _schema, _string, _text

logger = logging.getLogger("shipvoice.tools.memory")

NOTES_PER_CALL = 5
RECALLED = 5
NOTE_CHARS = 300
# Seconds a tool waits for the service before it gives up.
WAIT = 4.0

OFF = (
    "Memory is off for this call: the caller's number is withheld or unknown. "
    "Nothing was kept or read. Carry on without it."
)
UNREACHABLE = "Memory can't be reached right now. Carry on without it."
NOT_KEPT = "That note was not kept. Carry on without it, and don't say it was saved."

# What carriers send for a caller who hides their number, as words and as the
# keypad digits some carriers turn them into.
_HIDDEN_WORDS = (
    "anonymous",
    "restricted",
    "unavailable",
    "unknown",
    "private",
    "blocked",
    "withheld",
)
_KEYPAD = str.maketrans("abcdefghijklmnopqrstuvwxyz", "22233344455566677778889999")
_HIDDEN_DIGITS = {word.translate(_KEYPAD) for word in _HIDDEN_WORDS}
_SCOPE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def memory_user(caller: str | None, scope: str = "") -> str | None:
    """The memory's owner for this caller: 'phone-<digits>', after the scope
    when there is one, the same however the number was written. None for no
    number or a withheld one."""
    raw = (caller or "").strip().lower()
    if not raw or any(word in raw for word in _HIDDEN_WORDS):
        return None
    if raw.startswith(("tel:", "sip:", "sips:")):
        raw = raw.split(":", 1)[1].split("@", 1)[0].split(";", 1)[0]
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 7 or digits in _HIDDEN_DIGITS or not digits.strip("0"):
        return None
    return f"{scope}-phone-{digits}" if scope else f"phone-{digits}"


def _setting(plugin: Feature, values: Mapping[str, str], name: str) -> str:
    found = values.get(name) or os.environ.get(
        f"SHIPVOICE_{plugin.id}_{name}".upper(), ""
    )
    return found.strip()


def memory_tools(
    plugin: Feature, values: Mapping[str, str] | None = None
) -> list[AgentTool]:
    """remember and recall for this memory service, or none without a key."""
    values = values or {}
    key = _setting(plugin, values, "key")
    if not key:
        logger.warning(
            "%s gives no memory tools: set SHIPVOICE_%s_KEY",
            plugin.id,
            plugin.id.upper(),
        )
        return []
    scope = _setting(plugin, values, "scope")
    if scope and not _SCOPE.match(scope):
        raise ValueError(
            f"SHIPVOICE_{plugin.id.upper()}_SCOPE takes letters, digits, '-' and "
            "'_' only, up to 64 of them."
        )
    store: Memory = plugin.build(
        SimpleNamespace(key=SecretStr(key), url=_setting(plugin, values, "url"))
    )
    kept = 0
    keeping = asyncio.Lock()

    async def remember(args: Mapping[str, Any], call: Call) -> str:
        nonlocal kept
        user = memory_user(call.caller, scope)
        if user is None:
            return OFF
        note = " ".join(_text(args, "note").split())
        if not note:
            return "Say the note to keep, in one short sentence."
        if len(note) > NOTE_CHARS:
            return "That note was not kept: keep it to one short sentence."
        async with keeping:
            if kept >= NOTES_PER_CALL:
                return (
                    f"That note was not kept: this call has kept {NOTES_PER_CALL} "
                    "notes already."
                )
            kept += 1
        try:
            await asyncio.wait_for(store.add(user, note), WAIT)
        except TimeoutError:
            logger.warning("%s did not answer in time to keep a note", plugin.id)
            return (
                "That note could not be confirmed as kept. Don't tell the caller "
                "it was saved."
            )
        except Exception as error:  # a service error never reaches the call
            logger.warning(
                "%s could not keep a note: %s", plugin.id, type(error).__name__
            )
            return NOT_KEPT
        return "Noted for next time. It can take a moment before it can be recalled."

    async def recall(args: Mapping[str, Any], call: Call) -> str:
        user = memory_user(call.caller, scope)
        if user is None:
            return OFF
        about = _text(args, "about") or "what this caller asked to keep"
        try:
            found = await asyncio.wait_for(store.search(user, about, RECALLED), WAIT)
        except TimeoutError:
            logger.warning("%s did not answer in time to recall", plugin.id)
            return UNREACHABLE
        except Exception as error:  # a service error never reaches the call
            logger.warning("%s could not recall: %s", plugin.id, type(error).__name__)
            return UNREACHABLE
        notes = [r.text.strip() for r in found[:RECALLED] if r.text.strip()]
        if not notes:
            return "Nothing is remembered about that for this caller yet."
        lines = "\n".join(f"- {n}" for n in notes)
        return f"From this caller's earlier calls:\n{lines}"

    return [
        AgentTool(
            name=f"{plugin.id}_remember",
            description=(
                "Keep one short note about this caller for their next call, such "
                "as a preference or what they are waiting for. Keep only what "
                "will help next time. Never keep card numbers, health details, "
                "passwords or ID numbers."
            ),
            parameters=_schema(
                {"note": _string("The note, in one short sentence.")}, ("note",)
            ),
            run=remember,
        ),
        AgentTool(
            name=f"{plugin.id}_recall",
            description=("Look up what was kept about this caller on earlier calls."),
            parameters=_schema(
                {"about": _string("What to look for, such as 'their last order'.")},
                ("about",),
            ),
            run=recall,
        ),
    ]
