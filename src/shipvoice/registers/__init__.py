"""Registers: a LiveKit agent that speaks to this caller, about this topic, in this
moment, in the way your rules say.

    pip install "shipvoice[registers]"

``Rules`` holds the rules in plain sentences; ``RegisterAgent`` is a LiveKit
``Agent`` that applies them. The engine's functions, in ``shipvoice.registers.engine``,
take any object shaped like ``Rules``.

Limits: the moment phrases are English only; a realtime model gets the rules but no
per-reply moments; tone needs a speech-to-text that reports a voice profile; the
default thresholds are starting values, not tuned on real calls.
"""

import shipvoice.registers._extra  # noqa: F401  (first: names the extra)

from .agent import RegisterAgent
from .engine import (
    MOMENT_AT,
    MOMENT_WAIT,
    MOMENTS,
    TONE_FLOOR,
    MomentReader,
    Notes,
    read_moment,
    read_tone,
    strip_marker,
)
from .settings import Callers, Moment, Moments, Rules, Topic

__all__ = [
    "MOMENTS",
    "MOMENT_AT",
    "MOMENT_WAIT",
    "TONE_FLOOR",
    "Callers",
    "Moment",
    "MomentReader",
    "Moments",
    "Notes",
    "RegisterAgent",
    "Rules",
    "Topic",
    "read_moment",
    "read_tone",
    "strip_marker",
]
