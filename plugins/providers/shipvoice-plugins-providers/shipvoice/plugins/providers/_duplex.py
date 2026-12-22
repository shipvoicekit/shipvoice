"""Full duplex, for a provider whose LiveKit plugin ships a duplex model.

shipvoice-sdk's DirectProvider knows the stages stt, llm, tts and realtime;
a duplex class is always named in 'classes', so it is found there first.
"""

from dataclasses import dataclass
from typing import Any

from shipvoice.sdk.providers import DirectProvider


@dataclass(frozen=True)
class DuplexProvider(DirectProvider):
    def target(self, stage: str) -> Any:
        if stage != "duplex":
            return super().target(stage)
        found: Any = self._module()
        for part in dict(self.classes)["duplex"].split("."):
            found = getattr(found, part)
        return found
