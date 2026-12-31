"""A provider reached through the vendor's own LiveKit plugin, with the agency's key.

A bare model string would go through LiveKit Inference, which a self-hosted
LiveKit cannot use. So a vendor is resolved to its own LiveKit plugin here.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from shipvoice.sdk.errors import ConfigurationError

_STAGE_CLASS = {
    "stt": "STT",
    "llm": "LLM",
    "tts": "TTS",
    "realtime": "realtime.RealtimeModel",
}

# The speaking settings an agent's config holds, by their config names. Each
# vendor's plugin names them its own way, or lacks some.
SPEECH_KEYS = ("voice", "language", "speed", "stability", "volume")

# Keywords that send a vendor's requests somewhere other than the vendor. With one of
# them, the agency's key from the environment must not go along: the config that names
# the address names its own key too.
ADDRESS_KEYS = ("base_url", "api_base", "endpoint", "url", "ws_url", "server_url")

log = logging.getLogger("shipvoice.providers")


def own_address(provider: str, kwargs: dict[str, Any]) -> None:
    """Refuse an address of the config's own without a key of its own.

    The vendor's plugin would otherwise read the agency's key from the environment
    and send it to that address."""
    named = [k for k in ADDRESS_KEYS if kwargs.get(k)]
    if named and not kwargs.get("api_key"):
        raise ConfigurationError(
            problem=f"provider {provider!r} is given {named[0]} but no api_key",
            cause=(
                "the vendor's plugin would send the agency's own key, from the "
                "environment, to that address"
            ),
            fix=f"set api_key next to {named[0]}, the key of that endpoint",
        )


@dataclass(frozen=True)
class DirectProvider:
    """One vendor's LiveKit plugin, as a ProviderPlugin."""

    id: str
    package: str
    module: str
    stages: tuple[str, ...]
    credentials: tuple[str, ...] = ()
    slot: str = "provider"
    route: str = "direct"
    # Config name -> the plugin's keyword, for the speaking settings this
    # vendor's TTS takes. A setting it does not take is left out, and logged.
    speech: tuple[tuple[str, str], ...] = (("voice", "voice"),)
    # The vendor's own voice list, read with its key:
    # an async function of an httpx client and the key. None where the vendor
    # has no list this plugin reads.
    voices: Callable[[Any, str], Awaitable[list[dict[str, Any]]]] | None = None
    # Stage -> where its class is, where not at the plugin's top level: a path
    # in this plugin ('beta.GeminiTTS'), or in another LiveKit plugin, before a
    # colon ('openai:LLM.with_together', for a vendor that speaks OpenAI's API).
    classes: tuple[tuple[str, str], ...] = ()
    # Stage -> the keyword its class takes the model by, where not 'model'.
    model_keys: tuple[tuple[str, str], ...] = ()

    def speech_kwargs(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        """The TTS keywords, with the speaking settings in this vendor's names."""
        names = dict(self.speech)
        out = {k: v for k, v in kwargs.items() if k not in SPEECH_KEYS}
        for key in SPEECH_KEYS:
            if key not in kwargs:
                continue
            if key in names:
                out[names[key]] = kwargs[key]
            else:
                log.info(
                    "%s voices take no %s; it is left at the default", self.id, key
                )
        return out

    def _module(self, name: str = "") -> ModuleType:
        try:
            return importlib.import_module(f"livekit.plugins.{name or self.module}")
        except ImportError as error:
            raise ConfigurationError(
                problem=f"provider {self.id!r} needs {self.package}, which is not installed",
                cause="each vendor is its own package, and this install lacks it",
                fix=f"uv run shipvoice plugins add {self.id}",
            ) from error

    def load(self) -> None:
        self._module()

    def target(self, stage: str) -> Any:
        """The class, or factory, that builds this vendor's model for a stage."""
        path = dict(self.classes).get(stage, _STAGE_CLASS[stage])
        name, _, path = path.rpartition(":")
        found: Any = self._module(name)
        for part in path.split("."):
            found = getattr(found, part)
        return found

    def model_keyword(self, stage: str) -> str:
        """The keyword this vendor's class for a stage takes the model by."""
        return dict(self.model_keys).get(stage, "model")

    def build(self, stage: str, model: str, **extra: Any) -> Any:
        kwargs = dict(extra)
        own_address(self.id, kwargs)
        if stage == "vad":
            return self._module().VAD.load(**kwargs)
        if stage == "tts":
            kwargs = self.speech_kwargs(kwargs)
        if model:
            kwargs[self.model_keyword(stage)] = model
        return self.target(stage)(**kwargs)
