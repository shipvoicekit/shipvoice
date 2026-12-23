"""Kai, a receptionist that speaks in the register the caller, the topic and the moment
call for. A plain LiveKit agent: the only change is llm=Register(...).

    uv run agent.py console      # talk to it in your terminal
    uv run agent.py dev          # or join it from a LiveKit room
"""

import logging

from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    cli,
    inference,  # noqa: F401  (for the decision model below)
)
from livekit.plugins import silero

from shipvoice.registers import Moment, Register, Topic

logger = logging.getLogger("registers-agent")

load_dotenv()


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer()
server.setup_fnc = prewarm


@server.rtc_session(agent_name="kai")
async def entrypoint(ctx: JobContext) -> None:
    register = Register(
        "openai/gpt-4.1-mini",
        caller="first_time",
        topics=[
            Topic(
                id="billing",
                name="a bill or a payment",
                sounds="Calm and exact. Say amounts and dates slowly.",
            ),
            Topic(id="booking", name="a booking", sounds="Brisk and cheerful."),
        ],
        moments=[
            Moment(
                id="upset", sounds="Slow down. Say what went wrong before fixing it."
            ),
            Moment(id="confused", sounds="One step at a time, in plain words."),
            Moment(id="hurry", sounds="Short answers. Skip the small talk."),
            Moment(id="wants_person", sounds="Say you will pass them to the team."),
        ],
        # Recommended: a decision model reads the moments the phrases miss.
        # decision_model=inference.DecisionModel(),
    )
    session = AgentSession(
        stt="deepgram/nova-3",
        llm=register,
        tts="cartesia/sonic-3",
        vad=ctx.proc.userdata["vad"],
    )
    register.attach(session)
    kai = Agent(
        instructions=(
            "You are Kai, the receptionist of a small clinic. Keep every answer to "
            "one or two short sentences, because your words are spoken aloud."
        )
    )
    await session.start(agent=kai, room=ctx.room)
    await ctx.connect()
    await session.generate_reply(instructions="Greet the caller.")

    async def log_registers() -> None:
        for reply in register.replies:
            logger.info("register: %s", reply)

    ctx.add_shutdown_callback(log_registers)


if __name__ == "__main__":
    cli.run_app(server)
