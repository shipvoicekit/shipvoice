"""Mobius against a stand-in engine: LiveKit's own guardrail types, no model, no GPU."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
import time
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

from shipvoice.decisions import Mobius, _process, mobius

ONCE = APIConnectOptions(max_retry=0, timeout=2.0)
PERSON = {"person": llm.Probability("The caller asks to speak with a person.")}


class Executor:
    """LiveKit's inference executor, answering with one fixed reply."""

    def __init__(self, status: int = 200, fail: str = "") -> None:
        self.status, self.fail = status, fail
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.answer: dict[str, Any] = {"type": "noul", "noul": 0.94}

    async def do_inference(self, method: str, data: bytes) -> bytes:
        self.asked.append((method, json.loads(data)))
        if self.fail:
            raise RuntimeError(self.fail)
        body = {
            "model": "small",
            "answers": {"person": self.answer},
        }
        return json.dumps({"status": self.status, "body": body}).encode()


@pytest.fixture
def executor(monkeypatch: pytest.MonkeyPatch) -> Executor:
    found = Executor()
    monkeypatch.setattr(
        _process, "get_job_context", lambda: SimpleNamespace(inference_executor=found)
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


async def test_the_engine_gets_livekits_time_limit(executor: Executor) -> None:
    await Mobius().evaluate(input="hi", decisions=PERSON, conn_options=ONCE)
    assert executor.asked[0][1]["options"] == {"deadline_ms": 2000.0}


async def test_a_failed_question_keeps_the_engines_reason(executor: Executor) -> None:
    executor.answer = {"type": "noul", "error": "deadline_exceeded"}
    answer = await Mobius().evaluate(input="hi", decisions=PERSON)
    assert answer.errors == {"person": "deadline_exceeded"}
    assert not answer.results


def test_a_slow_engine_gives_livekits_thread_back() -> None:
    async def call(*_: Any) -> None:
        await asyncio.sleep(30)

    runner = mobius._Runner()
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    runner._runtime, runner._loop = SimpleNamespace(call=call), loop
    start = time.monotonic()
    with pytest.raises(RuntimeError, match="time limit"):
        runner.run(b'{"options": {"deadline_ms": 50}}')
    assert time.monotonic() - start < 5
    loop.call_soon_threadsafe(loop.stop)
    thread.join(5)


def test_the_package_alone_imports_no_livekit() -> None:
    """The engine loads shipvoice.decisions.kernels off the main thread."""
    code = "import sys, shipvoice.decisions; sys.exit('livekit.agents' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_the_fused_kernels_are_for_flash_on_nvidia_and_can_be_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flash = "vllm-sr/mobius-1-flash-FP8"
    monkeypatch.delenv("SHIPVOICE_DECISION_KERNELS", raising=False)
    assert mobius._family(flash, "cuda:0") == "mobius_fused"
    assert mobius._family(flash, "cpu") is None
    assert mobius._family("small", "cuda") is None
    monkeypatch.setenv("SHIPVOICE_DECISION_KERNELS", "engine")
    assert mobius._family(flash, "cuda") is None
    monkeypatch.setenv("SHIPVOICE_DECISION_KERNELS", "fast")
    with pytest.raises(ValueError, match="fused or engine"):
        mobius._family(flash, "cuda")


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
