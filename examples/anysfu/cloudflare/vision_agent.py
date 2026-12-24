"""A voice agent that also sees the caller's camera or screen, on Cloudflare Realtime SFU.

Open the page, start a call, press Share screen and ask "what's on my screen?". Captions
and chat work the same as in agent.py: the page shows both sides as they talk.

LiveKit sends video only to realtime models, so this STT-LLM-TTS agent attaches the newest
frame to the user's last message before each reply itself. With a realtime model (Gemini
Live, OpenAI realtime) ``room_options=RoomOptions(video_input=True)`` alone is enough.

STT, LLM and TTS run on LiveKit Inference, so the only keys are Cloudflare's and your
LiveKit project's (LIVEKIT_API_KEY, LIVEKIT_API_SECRET). The LLM has to take images.
"""

import logging
import os

from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    inference,
    llm,
)
from livekit.plugins import silero

from shipvoice.anysfu.transports import cloudflare

logger = logging.getLogger("vision-agent")

load_dotenv()

# The picture sent with each reply: longer side in pixels, and OpenAI's detail level
# ("low" is cheapest but can't read small text; "auto" lets the model choose).
IMAGE_MAX_SIZE = int(os.environ.get("VISION_IMAGE_MAX_SIZE", "768"))
IMAGE_DETAIL = os.environ.get("VISION_IMAGE_DETAIL", "auto")
# A LiveKit Inference LLM that takes images.
VISION_LLM = os.environ.get("VISION_LLM", "openai/gpt-4.1-mini")


class Assistant(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions=(
                "You are a friendly voice assistant. You hear the user's voice and also read "
                "what they type in the chat, and you answer out loud. When they share their "
                "camera or screen, you get a picture of it with each message: use it when they "
                "ask about what they're showing. Keep every answer to one or two short "
                "sentences, with no lists or formatting, because your words are spoken aloud."
            ),
        )

    def llm_node(self, chat_ctx: llm.ChatContext, tools, model_settings):
        # Runs before every reply, spoken or typed (typed chat skips on_user_turn_completed).
        # One picture per reply, on a copy of the context: old frames never pile up.
        frame = cloudflare.latest_frame(self.session)
        logger.debug(
            "reply with %s",
            f"a {frame.width}x{frame.height} frame" if frame else "no frame",
        )
        chat_ctx = cloudflare.with_latest_frame(
            chat_ctx, frame, max_size=IMAGE_MAX_SIZE, detail=IMAGE_DETAIL
        )
        return Agent.default.llm_node(self, chat_ctx, tools, model_settings)


def prewarm(proc: JobProcess):
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer()
server.setup_fnc = prewarm


@server.rtc_session(agent_name="vision-agent")
async def vision_agent(ctx: JobContext):
    session = AgentSession(
        stt=inference.STT("deepgram/nova-3"),
        llm=inference.LLM(VISION_LLM),
        tts=inference.TTS("cartesia/sonic-3"),
        vad=ctx.proc.userdata["vad"],
    )

    @session.on("metrics_collected")
    def _log_tokens(ev):
        m = ev.metrics
        if getattr(m, "type", "") == "llm_metrics":
            logger.info(
                "llm call: %d input tokens, %d output",
                m.prompt_tokens,
                m.completion_tokens,
            )

    await session.start(agent=Assistant(), room=ctx.room)

    await ctx.connect()

    await session.generate_reply(
        instructions="Greet the user. Say they can share their camera or screen and ask about it."
    )


if __name__ == "__main__":
    cloudflare.run_app(server)
