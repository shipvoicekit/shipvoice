"""Decisions: your own decision model, running inside your LiveKit agent server.

    from livekit.agents.beta import DecisionGuardrail
    from shipvoice.decisions import Mobius

    guardrail = DecisionGuardrail(session, model=Mobius())

``Mobius`` is a LiveKit ``llm.DecisionModel``, so it also goes to
``Register(..., decision_model=Mobius())``. A decision model answers questions about
the caller's words with a probability, a choice or a score. It writes no replies.

Import ``Mobius`` at the top of your agent's file, not inside the entrypoint: the import
makes LiveKit load the model once per agent server, in the process it runs its own turn
detector in. Every call on that server shares it. The default model needs a 16 GB NVIDIA
card. Three settings change it:

    SHIPVOICE_DECISION_MODEL     a model, or MODEL@REVISION
    SHIPVOICE_DECISION_DEVICE    cuda (default) or cpu
    SHIPVOICE_DECISION_KERNELS   fused (default), or engine for the engine's own slower ones

For a model server on another machine, use LiveKit's own
``inference.DecisionModel(name, base_url=...)``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from shipvoice.decisions.mobius import Mobius

__all__ = ["Mobius"]


def __getattr__(name: str) -> Any:
    # The engine imports shipvoice.decisions.kernels on a thread of its own. That must not
    # import LiveKit, whose runners register on the main thread only.
    if name == "Mobius":
        from shipvoice.decisions.mobius import Mobius

        return Mobius
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
