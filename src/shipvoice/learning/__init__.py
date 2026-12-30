"""Learning: what your agent can pick up from your team.

    from shipvoice.learning import Learner

    learner = Learner()

    @server.rtc_session(on_session_end=learner.at_end(save))
    async def entrypoint(ctx):
        session = AgentSession(...)
        await session.start(agent=..., room=ctx.room)
        learner.attach(ctx, session)

When a teammate joins a call and answers what the agent could not, the
question and their answer become a suggestion, with the teammate's exact words.
Repeats are merged, and what the agent already knows or a one-time favour is
left out. Nothing reaches the agent until a person approves it.

`attach` hears the caller and the agent from your session, and each teammate who
joins after the caller through a second session that only turns speech into
text. `at_end` runs your own session end function first, then learns from the
call with one model call, and only when a teammate spoke.

This module needs LiveKit Agents: install `shipvoice[learning]`.
"""

from __future__ import annotations

from shipvoice.sdk.extras import require

require("learning", "Learning", "livekit.agents")

from shipvoice.learning._learn import (  # noqa: E402
    PAST_LIMIT,
    Learned,
    LeftOut,
    Quote,
    Suggestion,
    learn,
    quoted,
)
from shipvoice.learning._learner import Learner  # noqa: E402
from shipvoice.learning._store import SQLiteStore, Store  # noqa: E402

__all__ = [
    "PAST_LIMIT",
    "Learned",
    "Learner",
    "LeftOut",
    "Quote",
    "SQLiteStore",
    "Store",
    "Suggestion",
    "learn",
    "quoted",
]
