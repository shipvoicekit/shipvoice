"""Decisions: your own decision model, running inside your LiveKit agent server.

    from livekit.agents.beta import DecisionGuardrail
    from shipvoice.decisions import Mobius

    guardrail = DecisionGuardrail(session, model=Mobius())

``Mobius`` is a LiveKit ``llm.DecisionModel``, so it also goes to
``Register(..., decision_model=Mobius())``. A decision model answers questions about
the caller's words with a probability, a choice or a score. It writes no replies.

Importing this module makes LiveKit load the model once per agent server, in the
process it runs its own turn detector in. Every call on that server shares it. The
default model needs an NVIDIA card with more than 12 GB. Two settings change it:

    SHIPVOICE_DECISION_MODEL     a model, or MODEL@REVISION
    SHIPVOICE_DECISION_DEVICE    cuda (default) or cpu

For a model server on another machine, use LiveKit's own
``inference.DecisionModel(name, base_url=...)``.
"""

from shipvoice.decisions.mobius import Mobius

__all__ = ["Mobius"]
