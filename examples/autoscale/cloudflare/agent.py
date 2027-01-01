"""Your LiveKit agent. Everything here is stock LiveKit Agents but autoscale.enable()."""

import os

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli
from livekit.plugins import silero

from shipvoice import autoscale

server = AgentServer()
autoscale.enable(server, seats=int(os.environ.get("SHIPVOICE_AUTOSCALE_SEATS", "3")))


def prewarm(proc) -> None:  # type: ignore[no-untyped-def]
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name=os.environ["AGENT_NAME"])
async def entrypoint(ctx: JobContext) -> None:
    session = AgentSession(
        stt="deepgram/nova-3",
        llm="openai/gpt-4.1-mini",
        tts="cartesia/sonic-3",
        vad=ctx.proc.userdata["vad"],
    )
    await ctx.connect()
    await session.start(
        agent=Agent(instructions="You are a friendly receptionist."), room=ctx.room
    )


if __name__ == "__main__":
    cli.run_app(server)
