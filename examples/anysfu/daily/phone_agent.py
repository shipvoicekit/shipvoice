"""A phone agent that answers and places calls, transfers callers and hangs up.

The phone code is LiveKit's own (outbound with ``create_sip_participant``, cold transfer with
``transfer_sip_participant``, hang-up with ``delete_room``); on Daily the same calls act on
the Twilio call.

    python phone_agent.py start                # answer calls to your Twilio number
    python phone_agent.py dial +15551234567    # while it runs: call someone

Set TRANSFER_TO (+1... or sip:...) to the number "talk to a person" goes to.
"""

import json
import logging
import os

from dotenv import load_dotenv
from livekit import api
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    RunContext,
    function_tool,
    get_job_context,
)
from livekit.plugins import openai, silero

from shipvoice.anysfu.transports import daily

logger = logging.getLogger("phone-agent")

load_dotenv()


class PhoneAssistant(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions=(
                "You are a friendly voice assistant on a phone call. Keep every answer to one "
                "or two short sentences. If the caller asks for a person, transfer the call. "
                "When the caller says goodbye, end the call."
            ),
        )

    @function_tool()
    async def transfer_to_human(self, context: RunContext) -> str:
        """Transfer the caller to a person."""
        to = os.environ.get("TRANSFER_TO", "")
        if not to:
            return "Transfers are not set up; say so and keep helping."
        job_ctx = get_job_context()
        caller = next(iter(job_ctx.room.remote_participants.values()))
        await context.session.say("Transferring you now.", allow_interruptions=False)
        await job_ctx.transfer_sip_participant(caller, to)
        return "The call was transferred."

    @function_tool()
    async def end_call(self, context: RunContext) -> None:
        """End the call after saying goodbye."""
        await context.session.say("Goodbye!", allow_interruptions=False)
        await get_job_context().delete_room()


def prewarm(proc: JobProcess):
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer()
server.setup_fnc = prewarm


@server.rtc_session(agent_name="phone-agent")
async def phone_agent(ctx: JobContext):
    session = AgentSession(
        stt=openai.STT(model="gpt-4o-mini-transcribe"),
        llm=openai.LLM(model="gpt-4.1-mini"),
        tts=openai.TTS(model="gpt-4o-mini-tts", voice="ash"),
        vad=ctx.proc.userdata["vad"],
    )
    await session.start(agent=PhoneAssistant(), room=ctx.room)
    await ctx.connect()

    phone_number = json.loads(ctx.job.metadata or "{}").get("phone_number")
    if phone_number:  # we placed this call; as in LiveKit's outbound example
        await ctx.api.sip.create_sip_participant(
            api.CreateSIPParticipantRequest(
                room_name=ctx.room.name,
                sip_trunk_id=os.environ.get("SIP_OUTBOUND_TRUNK_ID", ""),
                sip_call_to=phone_number,
                participant_identity=phone_number,
                wait_until_answered=True,
            )
        )
        await session.generate_reply(
            instructions="Greet them and say why you are calling."
        )
    else:
        await session.generate_reply(
            instructions="Greet the caller and offer your help."
        )


if __name__ == "__main__":
    daily.run_app(server)
