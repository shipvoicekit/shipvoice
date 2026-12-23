"""Registers: a LiveKit LLM that speaks to this caller, about this topic, in this
moment, the way your rules say.

    pip install "shipvoice[registers]"

    session = AgentSession(stt=..., llm=Register("openai/gpt-4.1-mini"), tts=...)

``Register`` wraps any LiveKit LLM and uses ``RegisterCall``, one call's register,
which an agent with its own ``llm_node`` can also call step by step.

Limits: works with STT, LLM and TTS pipelines; a speech-to-speech model gets only
``written_rules``. The moment phrases are English only and miss most upset
callers, so a decision model is recommended. Tone needs a speech-to-text that
reports a voice profile. The thresholds are starting values, not tuned on real
calls.
"""

import shipvoice.registers._extra  # noqa: F401  (first: names the extra)

from .call import ORDER, RegisterCall, Reply, Turn
from .register import Register, written_rules
from .settings import BUILT_IN, STARTER, Moment, Rules, Topic

__all__ = [
    "BUILT_IN",
    "ORDER",
    "STARTER",
    "Moment",
    "Register",
    "RegisterCall",
    "Reply",
    "Rules",
    "Topic",
    "Turn",
    "written_rules",
]
