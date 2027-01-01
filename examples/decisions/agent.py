"""Kai, a receptionist that checks each caller turn with a decision model on your own GPU
before it replies. A plain LiveKit agent: the new lines are marked.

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
    cli,
    function_tool,
    llm,
)
from livekit.agents.beta import DecisionGuardrail, SteerResponse  # new

from shipvoice.decisions import Mobius  # new

logger = logging.getLogger("decisions-agent")

load_dotenv()


class Kai(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions=(
                "You are Kai, the receptionist of a small clinic. Keep every answer to "
                "one or two short sentences, because your words are spoken aloud."
            )
        )

    @function_tool()
    async def transfer_to_human(self) -> str:
        """Pass the caller to a person."""
        logger.info("transfer_to_human")  # your own transfer goes here
        return "Tell the caller a person will be with them shortly."


server = AgentServer()


@server.rtc_session(agent_name="kai")
async def entrypoint(ctx: JobContext) -> None:
    session = AgentSession(
        stt="deepgram/nova-3",
        llm="openai/gpt-4.1-mini",
        tts="cartesia/sonic-3",
    )
    guardrail = DecisionGuardrail(session, model=Mobius())  # new

    @guardrail.on_user_turn(  # new
        decisions={
            "person": llm.Probability(
                "In their last message the caller asks to speak with a person."
            )
        },
        input="history",
    )
    def route(turn):
        if turn.get("person", 0.0) > 0.8:
            return SteerResponse(tool_calls="transfer_to_human")
        return None

    await session.start(agent=Kai(), room=ctx.room)
    await ctx.connect()
    await session.generate_reply(instructions="Greet the caller.")


if __name__ == "__main__":
    cli.run_app(server)
