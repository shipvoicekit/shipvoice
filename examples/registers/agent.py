"""Kai, a receptionist that speaks in the register the caller, the topic and the moment
call for. A LiveKit agent; only the Agent class and its rules are new.

    uv run agent.py console      # talk to it in your terminal
    uv run agent.py dev          # or join it from a LiveKit room
"""

import logging

from dotenv import load_dotenv
from livekit.agents import AgentServer, AgentSession, JobContext, JobProcess, cli
from livekit.plugins import openai, silero

from shipvoice.registers import Callers, Moment, Moments, RegisterAgent, Rules, Topic

logger = logging.getLogger("registers-agent")

load_dotenv()

RULES = Rules(
    caller=Callers(
        first_time="Say who you are and what you can help with.",
        returning="Greet them as someone you know. Skip the introduction.",
    ),
    topics=(
        Topic(
            id="billing",
            name="a bill or a payment",
            sounds="Calm and exact. Say amounts and dates slowly.",
        ),
        Topic(id="booking", name="a booking", sounds="Brisk and cheerful."),
    ),
    moments=Moments(
        upset=Moment(
            on=True, sounds="Slow down. Say what went wrong before fixing it."
        ),
        confused=Moment(on=True, sounds="One step at a time, in plain words."),
        hurry=Moment(on=True, sounds="Short answers. Skip the small talk."),
        wants_person=Moment(on=True, sounds="Say you will pass them to the team."),
    ),
)


class Kai(RegisterAgent):
    def __init__(self, *, returning: bool) -> None:
        super().__init__(
            instructions=(
                "You are Kai, the receptionist of a small clinic. Keep every answer to "
                "one or two short sentences, because your words are spoken aloud."
            ),
            rules=RULES,
            returning=returning,
            # Optional: a decision model also reads the moments the phrases miss.
            # moment_model=openai.DecisionModel(),
        )


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer()
server.setup_fnc = prewarm


@server.rtc_session(agent_name="kai")
async def entrypoint(ctx: JobContext) -> None:
    session = AgentSession(
        stt=openai.STT(model="gpt-4o-mini-transcribe"),
        llm=openai.LLM(model="gpt-4.1-mini"),
        tts=openai.TTS(model="gpt-4o-mini-tts", voice="ash"),
        vad=ctx.proc.userdata["vad"],
    )
    kai = Kai(returning=False)
    await session.start(agent=kai, room=ctx.room)
    await ctx.connect()
    await session.generate_reply(instructions="Greet the caller.")

    async def log_registers() -> None:
        logger.info("registers this call: %s", kai.register_turns)

    ctx.add_shutdown_callback(log_registers)


if __name__ == "__main__":
    cli.run_app(server)
