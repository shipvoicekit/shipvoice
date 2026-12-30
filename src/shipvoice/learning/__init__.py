"""Learning: what your agent could not answer, and the answers your team approves.

    from shipvoice.learning import Learner

    learner = Learner()

    @server.rtc_session(on_session_end=learner.at_end(save))
    async def entrypoint(ctx):
        session = AgentSession(...)
        await session.start(agent=..., room=ctx.room)
        learner.attach(ctx, session)

Each question the agent could not answer is kept, once however often it is
asked. If a teammate joined the call and answered it, their answer is kept with
their exact words. Answer or approve them with `shipvoice-sdk learning`: from
the next call, the agent has the approved ones. Nothing reaches it before that.

`attach` adds the approved answers to the agent's instructions, and hears the
caller, the agent and each teammate who joins after the caller. `at_end` runs
your own session end function first, then learns from the call with one model
call.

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
from shipvoice.learning._learner import APPROVED_LIMIT, Learner  # noqa: E402
from shipvoice.learning._review import review  # noqa: E402
from shipvoice.learning._store import (  # noqa: E402
    PostgresStore,
    SQLiteStore,
    Store,
    open_store,
)

__all__ = [
    "APPROVED_LIMIT",
    "PAST_LIMIT",
    "Learned",
    "Learner",
    "LeftOut",
    "PostgresStore",
    "Quote",
    "SQLiteStore",
    "Store",
    "Suggestion",
    "learn",
    "open_store",
    "quoted",
    "review",
]
