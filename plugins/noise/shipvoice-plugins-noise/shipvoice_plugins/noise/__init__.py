"""ManagedEnhancer: LiveKit Cloud noise cancellation (Krisp or ai-coustics).

Needs LiveKit Cloud. The cancellation runs there, so enhance() is a passthrough.
"""

from __future__ import annotations

from collections.abc import AsyncIterable
from typing import Any, Literal

from plugins.feature import Feature
from settings import Settings


class ManagedEnhancer:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def mode(self) -> Literal["managed"]:
        return "managed"

    def noise_cancellation(self) -> Any:
        model = self._settings.enhancer_model
        profile = self._settings.enhancer_profile
        if model == "krisp":
            nc = self._import(
                "livekit.plugins.noise_cancellation",
                "livekit-plugins-noise-cancellation",
            )
            # Voice isolation for a single caller, or background suppression.
            return nc.BVC() if profile == "isolation" else nc.NC()
        # ai-coustics
        aic = self._import("livekit.plugins.ai_coustics", "livekit-plugins-ai-coustics")
        model_name = (
            aic.EnhancerModel.QUAIL_VF_S
            if profile == "isolation"
            else aic.EnhancerModel.QUAIL_L
        )
        return aic.audio_enhancement(model=model_name)

    def for_agent(self, choice: str) -> Any | None:
        """A selector for the agent's own noise choice (phase 106): a phone
        caller gets the telephony model, anyone else the choice as saved."""
        if choice not in _CHOICES:
            return None
        vendor, model = _CHOICES[choice]

        def select(params: Any) -> Any:
            phone = _is_phone(getattr(params, "participant", None))
            return self._build(vendor, model, phone=phone)

        return select

    def vad_for(self, choice: str) -> Any | None:
        """ai-coustics' own voice detector, read off its enhancement, when the
        agent's noise is an ai-coustics model."""
        if choice not in _CHOICES or _CHOICES[choice][0] != "aic":
            return None
        aic = self._import("livekit.plugins.ai_coustics", "livekit-plugins-ai-coustics")
        return aic.VAD()

    def _build(self, vendor: str, model: str, *, phone: bool) -> Any:
        if vendor == "krisp":
            nc = self._import(
                "livekit.plugins.noise_cancellation",
                "livekit-plugins-noise-cancellation",
            )
            if model == "bvc" and phone:
                model = "bvct"
            return {"nc": nc.NC, "bvc": nc.BVC, "bvct": nc.BVCTelephony}[model]()
        aic = self._import("livekit.plugins.ai_coustics", "livekit-plugins-ai-coustics")
        return aic.audio_enhancement(model=getattr(aic.EnhancerModel, model))

    async def enhance(
        self, frames: AsyncIterable[Any], model_settings: Any
    ) -> AsyncIterable[Any]:
        # The cancellation runs in LiveKit Cloud. Frames pass through.
        async for frame in frames:
            yield frame

    @staticmethod
    def _import(module: str, package: str) -> Any:
        try:
            import importlib

            return importlib.import_module(module)
        except ImportError as exc:
            raise RuntimeError(
                f"Problem: SHIPVOICE_ENHANCER=managed selected '{module}', but that "
                f"plugin is not installed.\n"
                f"Cause: {package} is not in this environment.\n"
                f"Fix: run 'uv run shipvoice plugins add noise' and use LiveKit "
                f"Cloud, or set SHIPVOICE_ENHANCER=off."
            ) from exc


# The Advanced tab's noise choices this plugin runs: (vendor, model).
_CHOICES: dict[str, tuple[str, str]] = {
    "krisp-nc": ("krisp", "nc"),
    "krisp-viva": ("krisp", "bvc"),
    "krisp-viva-telephony": ("krisp", "bvct"),
    "aic-quail-l": ("aic", "QUAIL_L"),
    "aic-voice-focus-s": ("aic", "QUAIL_VF_S"),
    "aic-voice-focus-l": ("aic", "QUAIL_VF_L"),
}


def _is_phone(participant: Any) -> bool:
    """A caller on a phone line (a SIP participant)."""
    kind = getattr(participant, "kind", None)
    try:
        from livekit import rtc

        return bool(kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP)
    except Exception:
        return False


plugin = Feature("enhancer", "managed", ManagedEnhancer, credentials=())
