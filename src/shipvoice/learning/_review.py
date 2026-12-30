"""'shipvoice-sdk learning': answer and approve what the agent could not, in a terminal."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

from shipvoice.learning._learn import Status, Suggestion
from shipvoice.learning._store import URL_ENV, SQLiteStore, Store, open_store

_LIMIT = 500


def _plain(text: str) -> str:
    """One line with no control characters: a caller's words must not be able to
    move the cursor or repaint the terminal."""
    return "".join(c for c in " ".join(text.split()) if c.isprintable())


def _show(s: Suggestion, say: Callable[[str], None]) -> None:
    calls = len({q.call for q in s.quotes}) or 1
    say(f"\n{_plain(s.question)}  ({calls} call{'' if calls == 1 else 's'})")
    for q in s.quotes[-3:]:
        say(f'  {_plain(q.speaker).capitalize()}: "{_plain(q.text)}"')
    if s.newer:
        say(f"  Your agent says: {_plain(s.answer)}")
        say(f"  New answer: {_plain(s.newer)}")
    elif s.answer:
        say(f"  Answer: {_plain(s.answer)}")


async def review(
    store: Store,
    *,
    approved: bool = False,
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
) -> int:
    """Go through what waits for a person, one at a time, and return how many
    were decided. ``approved`` goes through the answers the agent already has."""
    statuses: tuple[Status, ...] = ("approved", "open", "unanswered")
    waiting = [
        s
        for status in (statuses[:1] if approved else statuses)
        for s in await store.recent(_LIMIT, status)
        if approved or s.waits
    ]
    if not waiting:
        say("No approved answers yet." if approved else "Nothing is waiting for you.")
        return 0
    what = "approved" if approved else "waiting"
    say(f"{len(waiting)} {what}. Enter skips, q stops.")
    decided = taught = 0
    for s in waiting:
        _show(s, say)
        answer: str | None = None
        while True:
            if s.newer:
                keys = "[a]pprove the new one [k]eep the old [e]dit [r]eject both: "
                choice = ask(f"  {keys}").strip().lower()
                if choice == "a":
                    answer = s.newer
                elif choice == "k":
                    answer, choice = None, "a"
                elif choice == "e":
                    answer = ask("  New answer: ").strip() or None
                    choice = "a" if answer else ""
            elif s.needs_person:
                typed = ask("  Type the answer, or [r]eject: ").strip()
                if len(typed) == 1 and typed.isalpha() and typed.lower() not in "qr":
                    say("  Nobody has answered this one yet: type the whole answer.")
                    continue
                if typed.lower() not in ("", "q", "r"):
                    answer, choice = typed, "a"
                else:
                    choice = typed.lower()
            else:
                keys = (
                    "[e]dit [r]eject: " if approved else "[a]pprove [e]dit [r]eject: "
                )
                choice = ask(f"  {keys}").strip().lower()
                if choice == "e":
                    answer = ask("  New answer: ").strip() or None
                    choice = "a" if answer else ""
            if choice in ("", "a", "r", "q"):
                break
        if choice == "q":
            break
        if choice:
            try:
                await store.decide(
                    s.id, "approved" if choice == "a" else "rejected", answer
                )
            except ValueError:
                say("  Not approved: replace the [MASK] with the real words.")
                continue
            decided += 1
            taught += choice == "a" or approved
            say("  Approved." if choice == "a" else "  Rejected.")
    if taught:
        say("\nYour agent uses this from its next call.")
    return decided


def main(*, approved: bool = False) -> str:
    """Review the store SHIPVOICE_LEARNING_URL names. Returns what went wrong, or ""."""
    try:
        store = open_store()
    except ValueError as refused:
        return str(refused)
    if isinstance(store, SQLiteStore) and not Path(store.path).exists():
        return (
            f"There is no {store.path} here yet. It is made at the end of the first "
            f"call that teaches something. If your agent keeps it elsewhere, set {URL_ENV}."
        )
    try:
        asyncio.run(review(store, approved=approved))
    except (EOFError, KeyboardInterrupt):
        print()
    except Exception as e:  # never the message: a database error can hold the URL
        return f"The suggestions could not be read or saved ({type(e).__name__})."
    return ""
