"""The SpeechEnhancer contract: noise cancellation, two ways.

'managed' hands LiveKit Cloud a noise_cancellation object. 'stt_node' runs a
transform over the audio frames before transcription.
"""

from __future__ import annotations

from collections.abc import AsyncIterable
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Protocol,
    runtime_checkable,
)

if TYPE_CHECKING:
    from livekit import rtc
    from livekit.agents.voice import ModelSettings


@runtime_checkable
class SpeechEnhancer(Protocol):
    @property
    def mode(self) -> Literal["managed", "stt_node", "off"]:
        """Which enhancement path this adapter drives."""
        ...

    def noise_cancellation(self) -> Any | None:
        """The object for AudioInputOptions when the mode is 'managed'. None otherwise."""
        ...

    def for_agent(self, choice: str) -> Any | None:
        """The noise cancellation an agent picked on its Advanced tab: a selector for AudioInputOptions that gives each participant its
        model (a phone caller the telephony one), or None when this enhancer
        does not run that choice. 'choice' is the saved config's value."""
        ...

    def vad_for(self, choice: str) -> Any | None:
        """A voice detector that rides the agent's noise choice (ai-coustics'
        own VAD), or None to keep the default detector."""
        ...

    def enhance(
        self,
        frames: AsyncIterable[rtc.AudioFrame],
        model_settings: ModelSettings,
    ) -> AsyncIterable[rtc.AudioFrame]:
        """Transform the frame stream when the mode is 'stt_node'. Passthrough otherwise."""
        ...
