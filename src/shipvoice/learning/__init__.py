"""Learning: what your agent can pick up from your team.

    from shipvoice.learning import Learner

    learner = Learner()

    @server.rtc_session(on_session_end=learner.at_end())
    async def entrypoint(ctx):
        session = AgentSession(...)
        await session.start(agent=..., room=ctx.room)
        learner.attach(ctx, session)

`attach` keeps the call's turns: the caller and the agent from your session, and
every teammate who joins the room after the caller, each heard by a second
session that only turns speech into text and never speaks. `at_end` runs your own
session end function first, then hands the call's turns on.

This module needs LiveKit Agents: install `shipvoice[learning]`.
"""

from __future__ import annotations

from shipvoice.sdk.extras import require

require("learning", "Learning", "livekit.agents")

from shipvoice.learning._learner import Learner, Turn  # noqa: E402

__all__ = ["Learner", "Turn"]
