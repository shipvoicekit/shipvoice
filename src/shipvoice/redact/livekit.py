"""Redact a LiveKit Agents call when it ends, then hand you only the masked text.

    from shipvoice.redact.livekit import redacted

    async def save(ctx: JobContext, transcript: Redacted) -> None:
        await db.save(ctx.room.name, transcript.text())

    @server.rtc_session(agent_name="front-desk", on_session_end=redacted(save, names=["John Doe"]))
    async def entrypoint(ctx: JobContext) -> None: ...

LiveKit runs on_session_end after the session has closed, with five minutes to
finish by default. save never sees the raw transcript. If redaction fails, save
is not called: on_failure gets the kind of error and no text, and the log line
names only that kind.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from shipvoice.redact import Redacted, Redactor, Turn, name_list

log = logging.getLogger("shipvoice.redact")

SPEAKERS: Mapping[str, str] = {"user": "caller", "assistant": "agent"}

Names = Iterable[str] | str | Callable[[Any], Iterable[str] | str]


def turns(history: Any, speakers: Mapping[str, str] = SPEAKERS) -> list[Turn]:
    """The spoken turns of a ChatContext, such as session.history: caller and
    agent messages in order, with instructions, tool calls and empty ones left out."""
    found = []
    for item in getattr(history, "items", ()):
        if getattr(item, "type", "message") != "message":
            continue
        speaker = speakers.get(getattr(item, "role", ""))
        text = getattr(item, "text_content", None) or ""
        if speaker is not None and text.strip():
            found.append(Turn(speaker, text))
    return found


async def redact_history(
    history: Any,
    redactor: Redactor,
    *,
    names: Iterable[str] | str = (),
    speakers: Mapping[str, str] = SPEAKERS,
) -> Redacted:
    """Redact the spoken turns of a ChatContext."""
    return await redactor.redact(turns(history, speakers), names=names)


def redacted(
    save: Callable[[Any, Redacted], Awaitable[None]],
    *,
    redactor: Redactor | None = None,
    names: Names = (),
    on_failure: Callable[[Any, str], Awaitable[None]] | None = None,
    speakers: Mapping[str, str] = SPEAKERS,
) -> Callable[[Any], Awaitable[None]]:
    """An on_session_end function for LiveKit Agents. It redacts the call's
    history and passes it to save(ctx, transcript). redactor defaults to
    LocalRedactor. names may be a function of ctx, read at the end of the call,
    for a caller the agent only learned during it. on_failure(ctx, kind) runs
    instead of save when redaction fails; kind is the error's class name.

    LiveKit pickles this to send it to each job's process, so save, on_failure
    and a names function must be module-level functions, not lambdas."""
    # Read a list, string or generator once, here, so every call gets all of it.
    fixed = names if callable(names) else name_list(names)
    return _SessionEnd(save, redactor, fixed, on_failure, dict(speakers))


@dataclass(frozen=True)
class _SessionEnd:
    """What redacted returns: an object, since LiveKit cannot pickle a closure."""

    save: Callable[[Any, Redacted], Awaitable[None]]
    redactor: Redactor | None
    names: Names
    on_failure: Callable[[Any, str], Awaitable[None]] | None
    speakers: Mapping[str, str]

    async def __call__(self, ctx: Any) -> None:
        try:
            people = name_list(self.names(ctx) if callable(self.names) else self.names)
            history = ctx.make_session_report().chat_history
            done = await redact_history(
                history,
                self.redactor or _default(),
                names=people,
                speakers=self.speakers,
            )
        except Exception as error:
            kind = type(error).__name__
            log.warning("transcript not saved: redaction failed (%s)", kind)
            if self.on_failure is not None:
                await self.on_failure(ctx, kind)
            return
        await self.save(ctx, done)


_local: Redactor | None = None


def _default() -> Redactor:
    global _local
    if _local is None:
        from shipvoice.redact.local import LocalRedactor

        _local = LocalRedactor()
    return _local


__all__ = ["SPEAKERS", "redact_history", "redacted", "turns"]
