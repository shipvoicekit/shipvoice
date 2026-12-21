"""A LiveKit Agents receptionist that books on Cal.com, with no ShipVoice.

    pip install "shipvoice-integration-calcom[livekit]"
    export SHIPVOICE_CALCOM_API_KEY=cal_live_...
    export SHIPVOICE_CALCOM_EVENT_TYPE_ID=123456
    export LIVEKIT_URL=... LIVEKIT_API_KEY=... LIVEKIT_API_SECRET=...
    python livekit_calcom.py dev

The only line that is not LiveKit's own is tools=tools(plugin, ...).
"""

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli, inference
from shipvoice_integrations.calcom import plugin
from shipvoice_sdk.livekit import tools

server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    session = AgentSession(
        vad=inference.VAD(),
        stt=inference.STT("deepgram/nova-3"),
        llm=inference.LLM("openai/gpt-4.1-mini"),
        tts=inference.TTS("cartesia/sonic-3"),
    )
    agent = Agent(
        instructions=(
            "You are the front desk. Offer the caller open times and book the one"
            " they pick. Read the day and time back."
        ),
        tools=tools(plugin, zone="America/Toronto"),
    )
    await session.start(agent=agent, room=ctx.room)
    await session.generate_reply(
        instructions="Greet the caller and ask how you can help."
    )


if __name__ == "__main__":
    cli.run_app(server)
