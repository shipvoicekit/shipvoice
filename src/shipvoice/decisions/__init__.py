"""Decisions: your own decision model, running inside your LiveKit agent server.

    from livekit.agents.beta import DecisionGuardrail
    from shipvoice.decisions import Mobius

    guardrail = DecisionGuardrail(session, model=Mobius())

Each model is one class with its own extra, so you install only the one you use:

    Mobius      shipvoice[mobius]      MOBIUS-1 Flash, on a 16 GB NVIDIA card
    Strands     shipvoice[strands]     Strands Decider v2 E4B, on an NVIDIA card
    VelaPico    shipvoice[vela-pico]   vela3.1-pico 150M, on a CPU

Each is a LiveKit ``llm.DecisionModel``, so it also goes to
``Register(..., decision_model=Mobius())``. A decision model answers questions about
the caller's words with a probability, a choice or a score. It writes no replies.

Import the class at the top of your agent's file, not inside the entrypoint: the import
makes LiveKit load the model once per agent server, in the process it runs its own turn
detector in. Every call on that server shares it. These settings change them:

    SHIPVOICE_DECISION_MODEL     Mobius: a model, or MODEL@REVISION
    SHIPVOICE_DECISION_DEVICE    Mobius: cuda (default) or cpu
    SHIPVOICE_DECISION_KERNELS   Mobius: fused (default), or engine for the engine's own slower ones
    SHIPVOICE_STRANDS_MODEL      Strands: a model, or MODEL@REVISION
    SHIPVOICE_STRANDS_DEVICE     Strands: cuda (default) or cpu
    SHIPVOICE_VELA_THREADS       VelaPico: CPU threads, 4 by default

For a model server on another machine, use LiveKit's own
``inference.DecisionModel(name, base_url=...)``.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from shipvoice.decisions.mobius import Mobius
    from shipvoice.decisions.strands import Strands
    from shipvoice.decisions.vela import VelaPico

__all__ = ["Mobius", "Strands", "VelaPico"]

_HOME = {"Mobius": "mobius", "Strands": "strands", "VelaPico": "vela"}


def __getattr__(name: str) -> Any:
    # Only the model you import is registered. And the MOBIUS engine imports
    # shipvoice.decisions.kernels on a thread of its own, which must not import LiveKit,
    # whose runners register on the main thread only.
    if name in _HOME:
        return getattr(import_module(f"{__name__}.{_HOME[name]}"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
