"""The shared core of the transports. Internal: an agent imports a transport, like
``shipvoice.anysfu.transports.cloudflare``, never this.

The core is SFU-agnostic: ``PcmAudioInput`` / ``PcmAudioOutput`` fill an ``AgentSession``'s
audio slots the way RoomIO does, and a connector moves PCM between them and its SFU.
"""

from .audio import PcmAudioInput, PcmAudioOutput, PcmFormat
from .session import Transport, attach, run_agent, start_session, wait_for_end
from .stats import CallStats
from .text import CallText
from .video import JpegVideoInput, latest_frame, with_latest_frame

__all__ = [
    "CallStats",
    "CallText",
    "JpegVideoInput",
    "PcmAudioInput",
    "PcmAudioOutput",
    "PcmFormat",
    "Transport",
    "attach",
    "latest_frame",
    "run_agent",
    "start_session",
    "wait_for_end",
    "with_latest_frame",
]
