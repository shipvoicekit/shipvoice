"""The part of a Pipecat bot that books on Cal.com, with no ShipVoice.

    pip install "shipvoice-integration-calcom[pipecat]"
    export SHIPVOICE_CALCOM_API_KEY=cal_live_...
    export SHIPVOICE_CALCOM_EVENT_TYPE_ID=123456

Build the rest of the bot (transport, STT, LLM, TTS, pipeline) as Pipecat's
own examples do. The only line that is not Pipecat's own is
tools=tools(plugin, ...).
"""

from pipecat.processors.aggregators.llm_context import LLMContext
from shipvoice.integrations.calcom import plugin
from shipvoice.sdk.pipecat import tools

messages = [
    {
        "role": "system",
        "content": (
            "You are the front desk. Offer the caller open times and book the one"
            " they pick. Read the day and time back."
        ),
    }
]
context = LLMContext(messages, tools=tools(plugin, zone="America/Toronto"))
