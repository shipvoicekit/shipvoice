"""A LiveKit agent whose callers wait in line when every seat is taken.

    pip install "shipvoice[queue]"
    export LIVEKIT_URL=... LIVEKIT_API_KEY=... LIVEKIT_API_SECRET=...
    export SHIPVOICE_QUEUE_API=http://127.0.0.1:8090 SHIPVOICE_QUEUE_TOKEN=...
    shipvoice-sdk queue serve front-desk --seats 2     # or backend.py, in your own FastAPI app
    python agent.py dev

The agent keeps nothing: the backend says who talks, who waits, and who gets a callback.
The queue's lines here are the import and QueueTask("front-desk").
"""

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli, inference

from shipvoice.queue import QueueTask

server = AgentServer()


class FrontDesk(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions="You are the front desk. Keep every answer to one sentence."
        )

    async def on_enter(self) -> None:
        turn = QueueTask("front-desk")
        if await turn:
            await self.session.generate_reply(instructions="Greet the caller.")
        elif turn.outcome in ("full", "timed_out"):
            await self.session.say("We can't take your call now. Please call later.")
            self.session.shutdown()


# agent_name lets the backend send this agent to the callbacks it rings: set the same
# name in SHIPVOICE_QUEUE_AGENT where the backend runs.
@server.rtc_session(agent_name="front-desk")
async def entrypoint(ctx: JobContext) -> None:
    session = AgentSession(
        vad=inference.VAD(),
        stt=inference.STT("deepgram/nova-3"),
        llm=inference.LLM("openai/gpt-4.1-mini"),
        tts=inference.TTS("cartesia/sonic-3"),
    )
    await session.start(agent=FrontDesk(), room=ctx.room)


if __name__ == "__main__":
    cli.run_app(server)
