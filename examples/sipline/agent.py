"""The LiveKit side: one agent for both directions. Run it next to (not inside) the FastAPI app.

    pip install "shipvoice[sipline]" livekit-agents
    python agent.py dev                      # answers incoming calls
    python agent.py call +14165550123        # places an outgoing call through the line

The app made the inbound trunk, the dispatch rule (to AGENT_NAME = the app's SIPLINE_AGENT) and
the outbound trunk at start. Nothing here creates LiveKit objects; outbound_trunk() only looks up
the trunk the app made. Needs LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET.
"""

import asyncio
import sys
import uuid

from livekit import agents, api
from livekit.agents import AgentServer, AgentSession, JobContext

from shipvoice.sipline import outbound_trunk

AGENT_NAME = "front-desk"  # the same value as the app's SIPLINE_AGENT
server = AgentServer()


@server.rtc_session(agent_name=AGENT_NAME)
async def entrypoint(ctx: JobContext) -> None:
    await ctx.connect()
    # Incoming: start the session right away. LiveKit keeps the caller ringing until the agent
    # is up, so waiting here for the call to be "active" would never end.
    session = AgentSession(
        stt="deepgram/nova-3", llm="openai/gpt-4.1-mini", tts="cartesia/sonic-3"
    )
    await session.start(
        room=ctx.room, agent=agents.Agent(instructions="You answer the phone.")
    )
    if ctx.job.metadata == "outgoing":
        return  # outgoing: the callee speaks first
    await session.generate_reply(instructions="Greet the caller.")


async def call(number: str) -> None:
    """Place an outgoing call: the agent joins the room, LiveKit dials through the app's line."""
    room = f"out-{uuid.uuid4().hex[:8]}"
    async with api.LiveKitAPI() as lk:
        await lk.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(
                agent_name=AGENT_NAME, room=room, metadata="outgoing"
            )
        )
        await lk.sip.create_sip_participant(
            api.CreateSIPParticipantRequest(
                sip_trunk_id=await outbound_trunk(),  # the trunk the app made for its line
                sip_call_to=number,
                room_name=room,
                participant_identity="callee",
                wait_until_answered=True,
            )
        )
    print("answered:", room)


if __name__ == "__main__":
    if sys.argv[1:2] == ["call"]:
        asyncio.run(call(sys.argv[2]))
    else:
        agents.cli.run_app(server)
