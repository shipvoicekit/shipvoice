"""Who is calling, as the tools that act for the caller take it.

A caller ID that is withheld ('anonymous', 'private', a row of zeros) names no one:
every caller who hides their number would share it. Such a caller gets None here,
and a tool that needs to know who is calling says it cannot do that on this call.
"""

from __future__ import annotations


def caller_number(caller: str | None) -> str | None:
    """The caller's number as '+<digits>', the same however it was written. None for
    no number or a withheld one."""
    # Here, not at the top: the memory tools import the booking tools, which use this.
    from shipvoice.sdk.tools.memory import memory_user

    owner = memory_user(caller)
    return "+" + owner.removeprefix("phone-") if owner else None
