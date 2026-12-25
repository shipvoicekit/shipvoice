from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, inference
from livekit.plugins import silero

from shipvoice.anysfu.transports import cloudflare

load_dotenv()

server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext):
    session = AgentSession(
        stt=inference.STT("deepgram/nova-3"),
        llm=inference.LLM("openai/gpt-4.1-mini"),
        tts=inference.TTS("cartesia/sonic-3"),
        vad=silero.VAD.load(),
    )
    await session.start(
        agent=Agent(
            instructions=(
                "You are George, a friendly voice assistant in a meeting. Keep every answer "
                "to one or two short sentences, because your words are spoken aloud."
            )
        ),
        room=ctx.room,
    )
    await ctx.connect()
    await session.generate_reply(instructions="Greet everyone and offer your help.")


if __name__ == "__main__":
    cloudflare.run_app(server, mode="meeting", agent_name="George")
