"""MOBIUS-1 Flash in LiveKit's inference process, answered by the vllm-srun engine."""

from __future__ import annotations

import asyncio
import json
import os
import threading
from collections.abc import Mapping
from typing import Any

from livekit import rtc
from livekit.agents import (
    APIConnectionError,
    APIConnectOptions,
    APIError,
    get_job_context,
    llm,
)

# Private in LiveKit "until we stabilize the API": the extra keeps a narrow range.
from livekit.agents.inference_runner import _InferenceRunner
from livekit.agents.llm import _systemone as wire

DEFAULT_MODEL = "vllm-sr/mobius-1-flash-FP8@1605cd405eba4a812ff7204cc465950428260278"
_ENGINE = "the decision engine is missing: install vllm-srun as examples/decisions/README.md says"


def _settings() -> tuple[str, str]:
    """The model and the device, from the environment."""
    return (
        os.environ.get("SHIPVOICE_DECISION_MODEL") or DEFAULT_MODEL,
        os.environ.get("SHIPVOICE_DECISION_DEVICE") or "cuda",
    )


def _question(text: str) -> dict[str, Any]:
    return dict(wire.encode_question(llm.Probability(text)))


class _Runner(_InferenceRunner):
    """One model per agent server, in LiveKit's inference process."""

    INFERENCE_METHOD = "shipvoice_decisions"

    def initialize(self) -> None:
        try:
            from vllm_srun.config import ModelConfig, ServeConfig
            from vllm_srun.runtime import Runtime
        except ImportError as error:
            raise RuntimeError(_ENGINE) from error

        name, device = _settings()
        model, _, revision = name.partition("@")
        config = ModelConfig(model=model, revision=revision or None, device=device)
        runtime = Runtime(ServeConfig(models=(config,)))
        runtime.start(background=False)
        loop = asyncio.new_event_loop()
        threading.Thread(target=loop.run_forever, daemon=True).start()
        self._runtime, self._loop = runtime, loop
        self._warm_up()

    def _warm_up(self) -> None:
        """The first request of each new size compiles on a GPU, so ask a few sizes now."""
        for turns in (1, 20):
            for count in (1, 2, 4):
                said = "user: Can I book a cleaning for Tuesday?\n" * turns
                asked = {
                    f"q{n}": _question("The caller asks to speak with a person.")
                    for n in range(count)
                }
                reply = json.loads(
                    self.run(json.dumps({"state": said, "questions": asked}).encode())
                )
                if reply["status"] != 200:
                    raise RuntimeError(f"the decision model did not answer: {reply}")

    def run(self, data: bytes) -> bytes:
        if not hasattr(self, "_runtime"):
            raise RuntimeError("the decision model did not load, see the log at start")
        call = self._runtime.call("decisions", json.loads(data), len(data))
        status, body = asyncio.run_coroutine_threadsafe(call, self._loop).result()
        return json.dumps({"status": status, "body": body}).encode()


_InferenceRunner.register_runner(_Runner)


class Mobius(llm.DecisionModel):
    """A LiveKit decision model that runs on this agent server's own GPU.

    Make it inside the entrypoint: it reaches the model through the call's job context.
    """

    def __init__(self) -> None:
        super().__init__(
            capabilities=llm.DecisionCapabilities(
                decision_kinds=["probability", "choice", "score"]
            )
        )
        self._executor = get_job_context().inference_executor
        self._model = _settings()[0]

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return "shipvoice"

    async def _evaluate_impl(
        self,
        *,
        input: str,
        decisions: Mapping[str, llm.Decision],
        conn_options: APIConnectOptions,
        extra_headers: Mapping[str, str],
        audio: rtc.AudioFrame | None = None,
    ) -> llm.DecisionResponse:
        questions = {name: wire.encode_question(d) for name, d in decisions.items()}
        request = json.dumps({"state": input, "questions": questions}).encode()
        try:
            raw = await self._executor.do_inference(_Runner.INFERENCE_METHOD, request)
        except RuntimeError as error:
            raise APIConnectionError(f"the decision model failed: {error}") from error
        reply = json.loads(raw or b"{}")
        if reply.get("status") != 200:
            raise APIError(
                "the decision model refused the request", body=reply, retryable=False
            )
        parsed = wire.Response.model_validate(reply["body"])
        results, errors = wire.decode_answers(parsed.answers)
        return llm.DecisionResponse(results=results, errors=errors, model=parsed.model)
