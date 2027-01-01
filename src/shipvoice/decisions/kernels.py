"""The engine's fused kernels for MOBIUS-1 Flash, allowed on NVIDIA cards.

vllm-srun ships these kernels but its released settings keep them to AMD cards, and pin
two slots to a slow reference. ``MobiusFused`` is a model family the engine finds through
its own entry point, ``vllm_srun.families``. It changes settings only, no engine code, and
leaves the engine's own ``mobius`` family as it was.

They are not bit-exact on NVIDIA. On one L40S, over 228 questions about made-up calls, no
decision changed and the largest change in a probability was 0.057.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from vllm_srun.families.mobius.family import MobiusFamily

FUSED = frozenset(
    {
        "add_rmsnorm",
        "residual_add",
        "silu_mul",
        "attn_prep",
        "gated_rmsnorm",
        "sigmoid_gate",
        "rotary_half",
        "gdn_prep",
    }
)
REFERENCE_SLOTS = ("causal_conv1d", "gdn_prep")


def fused_spec(spec: Any) -> Any:
    """``spec`` with the fused kernels allowed on CUDA. Other models' come back unchanged."""
    variants = dict(spec.kernel_variants)
    if not all(variants.get(slot) == "fp64_naive" for slot in REFERENCE_SLOTS):
        return spec
    for slot in REFERENCE_SLOTS:
        del variants[slot]
    dtype = replace(
        spec.dtype,
        approximate_kernels=FUSED,
        approximate_accelerators=frozenset({"cuda"}),
    )
    return replace(spec, dtype=dtype, kernel_variants=variants)


class MobiusFused(MobiusFamily):  # type: ignore[misc]  # the engine ships no types
    name = "mobius_fused"
    # The engine's own family keeps the table of pinned models.
    builtin_table = None
    fixture_writer = None

    def describe(self, package: Any) -> Any:
        return fused_spec(super().describe(package))
