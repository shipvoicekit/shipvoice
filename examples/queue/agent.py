"""A LiveKit agent that talks to two callers at once. The third one holds.

    pip install "shipvoice[queue]"
    export LIVEKIT_URL=... LIVEKIT_API_KEY=... LIVEKIT_API_SECRET=...
    python agent.py dev

The queue's lines are the import, Queue(...) and QueueTask(queue).
"""

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli, inference

from shipvoice.queue import Queue, QueueTask

queue = Queue("front-desk", seats=2, max_waiting=10, max_wait=600)
server = AgentServer()


class FrontDesk(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions="You are the front desk. Keep every answer to one sentence."
        )

    async def on_enter(self) -> None:
        turn = QueueTask(queue)
        if await turn:
            await self.session.generate_reply(instructions="Greet the caller.")
        elif turn.outcome in ("full", "timed_out"):
            await self.session.say("We can't take your call now. Please call later.")
            self.session.shutdown()


@server.rtc_session()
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
