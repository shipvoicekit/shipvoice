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


plugin = Feature("enhancer", "managed", ManagedEnhancer, credentials=())
