"""Strands and VelaPico against stand-in engines, and what each import brings in."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("livekit.agents")

from livekit.agents import llm
from livekit.agents.inference_runner import _InferenceRunner

from shipvoice.decisions import Strands, VelaPico, _process, strands, vela
from shipvoice.decisions._process import OneAtATime

PERSON = {"person": llm.Probability("The caller asks to speak with a person.")}


class Slow(OneAtATime):
    INFERENCE_METHOD = "slow"
    wait = 0.0

    def load(self) -> None:
        self.seen: list[str] = []

    def answer(self, request: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        self.seen.append(request["state"])
        time.sleep(self.wait)
        return 200, {"model": "slow", "answers": {}}


def ask(state: str, limit: float | None = None) -> bytes:
    options = {} if limit is None else {"deadline_ms": limit}
    return json.dumps({"state": state, "questions": {}, "options": options}).encode()


@pytest.mark.parametrize("model", [(Strands, strands), (VelaPico, vela)])
async def test_each_class_asks_its_own_runner(
    model: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    made, module = model
    asked: list[str] = []

    async def do_inference(method: str, data: bytes) -> bytes:
        asked.append(method)
        body = {"model": "m", "answers": {"person": {"type": "noul", "noul": 0.9}}}
        return json.dumps({"status": 200, "body": body}).encode()

    found = SimpleNamespace(
        inference_executor=SimpleNamespace(do_inference=do_inference)
    )
    monkeypatch.setattr(_process, "get_job_context", lambda: found)
    answer = await made().evaluate(input="user: A person.", decisions=PERSON)
    assert answer.results["person"].value == pytest.approx(0.9)
    assert asked == [module._Runner.INFERENCE_METHOD]
    assert asked[0] in _InferenceRunner.registered_runners


def test_a_late_answer_gives_the_thread_back_and_waiting_ones_are_dropped() -> None:
    runner = Slow()
    runner.initialize()
    runner.wait = 0.5
    late: list[str] = []

    def call(name: str) -> None:
        try:
            runner.run(ask(name, 50))
        except RuntimeError as error:
            late.append(str(error))

    threads = [threading.Thread(target=call, args=(n,)) for n in ("a", "b", "c")]
    start = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert time.monotonic() - start < 0.4
    assert late == ["no answer within the time limit"] * 3
    runner.wait = 0.0
    assert json.loads(runner.run(ask("next")))["status"] == 200
    assert len(runner.seen) == 3  # the warm-up, the one that had started, and the next


def test_a_model_that_did_not_load_says_so() -> None:
    with pytest.raises(RuntimeError, match="did not load"):
        strands._Runner().run(ask("hi"))


@pytest.mark.parametrize("name", ["Mobius", "Strands", "VelaPico"])
def test_importing_one_model_registers_only_that_one(name: str) -> None:
    code = (
        f"from shipvoice.decisions import {name}; import sys;"
        "from livekit.agents.inference_runner import _InferenceRunner as r;"
        "ours = [m for m in r.registered_runners if m.startswith('shipvoice_')];"
        "heavy = {'torch', 'transformers', 'strands_decider', 'vllm_srun'} & set(sys.modules);"
        "sys.exit(f'{ours} {heavy}' if len(ours) != 1 or heavy else 0)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True
    )
    assert done.returncode == 0, done.stderr


def test_the_environment_picks_the_strands_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SHIPVOICE_STRANDS_MODEL", raising=False)
    monkeypatch.delenv("SHIPVOICE_STRANDS_DEVICE", raising=False)
    assert strands._settings() == (strands.DEFAULT_MODEL, "cuda")
    monkeypatch.setenv("SHIPVOICE_STRANDS_MODEL", "small@abc")
    monkeypatch.setenv("SHIPVOICE_STRANDS_DEVICE", "cpu")
    assert strands._settings() == ("small@abc", "cpu")
