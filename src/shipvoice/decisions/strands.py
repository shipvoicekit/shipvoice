"""Strands Decider in LiveKit's inference process, answered by its own package."""

from __future__ import annotations

import os
from typing import Any

from livekit.agents.inference_runner import _InferenceRunner

from shipvoice.decisions._process import (
    InProcess,
    OneAtATime,
    Reply,
    split_revision,
)

DEFAULT_MODEL = "StrandsAgents/strands-decider-E4B-gemma4-v2-2611@1717bca732ba4ef8c8c531fbc9875fafaf858811"


def _settings() -> tuple[str, str]:
    """The model and the device, from the environment."""
    return (
        os.environ.get("SHIPVOICE_STRANDS_MODEL") or DEFAULT_MODEL,
        os.environ.get("SHIPVOICE_STRANDS_DEVICE") or "cuda",
    )


class _Runner(OneAtATime):
    INFERENCE_METHOD = "shipvoice_strands"

    def load(self) -> None:
        try:
            from strands_decider.decision import load_decision_engine
        except ImportError as error:
            raise RuntimeError(
                "Strands needs its extra: pip install 'shipvoice[strands]'"
            ) from error

        name, device = _settings()
        model, revision = split_revision(name)
        self._engine = load_decision_engine(model, revision=revision, device=device)

    def answer(self, request: dict[str, Any]) -> Reply:
        from strands_decider.core import Request
        from strands_decider.refusals import RequestRefused

        try:
            found = self._engine.evaluate(Request.model_validate(request))
        except RequestRefused as error:
            return 400, {"error": str(error)}
        return 200, found.model_dump(mode="json")


_InferenceRunner.register_runner(_Runner)


class Strands(InProcess):
    """Strands Decider v2 E4B on this agent server's own GPU."""

    def __init__(self) -> None:
        super().__init__(_Runner.INFERENCE_METHOD, _settings()[0])
