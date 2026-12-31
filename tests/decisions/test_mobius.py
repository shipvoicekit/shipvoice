"""Mobius against a stand-in engine: LiveKit's own guardrail types, no model, no GPU."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("livekit.agents")

from livekit.agents import (
    APIConnectionError,
    APIConnectOptions,
    APIError,
    llm,
)
from livekit.agents.inference_runner import _InferenceRunner

from shipvoice.decisions import Mobius, mobius

ONCE = APIConnectOptions(max_retry=0, timeout=2.0)
PERSON = {"person": llm.Probability("The caller asks to speak with a person.")}


class Executor:
    """LiveKit's inference executor, answering with one fixed reply."""

    def __init__(self, status: int = 200, fail: str = "") -> None:
        self.status, self.fail = status, fail
        self.asked: list[tuple[str, dict[str, Any]]] = []

    async def do_inference(self, method: str, data: bytes) -> bytes:
        self.asked.append((method, json.loads(data)))
        if self.fail:
            raise RuntimeError(self.fail)
        body = {
            "model": "small",
            "answers": {"person": {"type": "noul", "noul": 0.94}},
        }
        return json.dumps({"status": self.status, "body": body}).encode()


@pytest.fixture
def executor(monkeypatch: pytest.MonkeyPatch) -> Executor:
    found = Executor()
    monkeypatch.setattr(
        mobius, "get_job_context", lambda: SimpleNamespace(inference_executor=found)
    )
    return found


async def test_it_answers_through_livekits_inference_process(
    executor: Executor,
) -> None:
    answer = await Mobius().evaluate(input="user: A person, please.", decisions=PERSON)
    assert answer.results["person"].value == pytest.approx(0.94)
    method, request = executor.asked[0]
    assert method in _InferenceRunner.registered_runners
    assert request["state"] == "user: A person, please."
    assert list(request["questions"]) == ["person"]


async def test_a_failed_model_is_a_livekit_error(executor: Executor) -> None:
    executor.fail = "did not load"
    with pytest.raises(APIConnectionError, match="did not load"):
        await Mobius().evaluate(input="hi", decisions=PERSON, conn_options=ONCE)


async def test_a_refused_request_is_not_retried(executor: Executor) -> None:
    executor.status = 400
    with pytest.raises(APIError):
        await Mobius().evaluate(input="hi", decisions=PERSON)
    assert len(executor.asked) == 1


def test_a_runner_that_did_not_load_says_so() -> None:
    with pytest.raises(RuntimeError, match="did not load"):
        mobius._Runner().run(b"{}")


def test_the_environment_picks_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHIPVOICE_DECISION_MODEL", "")
    monkeypatch.delenv("SHIPVOICE_DECISION_DEVICE", raising=False)
    assert mobius._settings() == (mobius.DEFAULT_MODEL, "cuda")
    monkeypatch.setenv("SHIPVOICE_DECISION_MODEL", "small@abc")
    monkeypatch.setenv("SHIPVOICE_DECISION_DEVICE", "cpu")
    assert mobius._settings() == ("small@abc", "cpu")


def test_the_engine_finds_the_fused_family_and_only_flash_changes() -> None:
    from dataclasses import dataclass, field
    from importlib.metadata import entry_points

    pytest.importorskip("vllm_srun")
    (found,) = entry_points(group="vllm_srun.families", name="mobius_fused")
    family = found.load()
    from shipvoice.decisions.kernels import FUSED, fused_spec

    @dataclass(frozen=True)
    class DType:
        approximate_kernels: frozenset[str] = frozenset()
        approximate_accelerators: frozenset[str] = frozenset({"rocm"})

    @dataclass(frozen=True)
    class Spec:
        kernel_variants: dict[str, str] = field(default_factory=dict)
        dtype: DType = DType()

    assert family.name == "mobius_fused"
    pinned = {"causal_conv1d": "fp64_naive", "gdn_prep": "fp64_naive", "other": "x"}
    fused = fused_spec(Spec(pinned))
    assert fused.kernel_variants == {"other": "x"}
    assert fused.dtype == DType(FUSED, frozenset({"cuda"}))
    assert fused_spec(Spec()) == Spec()
