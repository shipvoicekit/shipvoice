import logging

from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
)
from livekit.plugins import openai, silero

from shipvoice.anysfu.transports import cloudflare

logger = logging.getLogger("agent")

load_dotenv()


class Assistant(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions=(
                "You are a friendly voice assistant. Keep every answer to one or two short "
                "sentences, with no lists or formatting, because your words are spoken aloud."
            ),
        )


def prewarm(proc: JobProcess):
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer()
server.setup_fnc = prewarm


@server.rtc_session(agent_name="my-agent")
async def my_agent(ctx: JobContext):
    session = AgentSession(
        stt=openai.STT(model="gpt-4o-mini-transcribe"),
        llm=openai.LLM(model="gpt-4.1-mini"),
        tts=openai.TTS(model="gpt-4o-mini-tts", voice="ash"),
        vad=ctx.proc.userdata["vad"],
    )

    await session.start(agent=Assistant(), room=ctx.room)

    await ctx.connect()

    await session.generate_reply(instructions="Greet the user and offer your help.")


if __name__ == "__main__":
    cloudflare.run_app(server)
