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

from shipvoice.registers.engine import MODEL_MOMENTS

DEFAULT_MODEL = "vllm-sr/mobius-1-flash-FP8@1605cd405eba4a812ff7204cc465950428260278"
_ENGINE = "the decision engine is missing: install vllm-srun as examples/decisions/README.md says"


def _settings() -> tuple[str, str]:
    """The model and the device, from the environment."""
    return (
        os.environ.get("SHIPVOICE_DECISION_MODEL") or DEFAULT_MODEL,
        os.environ.get("SHIPVOICE_DECISION_DEVICE") or "cuda",
    )


def _family(model: str, device: str) -> str | None:
    """The engine family to load: ours with the fused kernels, or None for the engine's own."""
    kernels = os.environ.get("SHIPVOICE_DECISION_KERNELS") or "fused"
    if kernels not in ("fused", "engine"):
        raise ValueError("SHIPVOICE_DECISION_KERNELS must be fused or engine")
    flash = model.startswith("vllm-sr/mobius-1-flash")
    on = kernels == "fused" and flash and device.startswith("cuda")
    return "mobius_fused" if on else None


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
        config = ModelConfig(
            model=model,
            revision=revision or None,
            device=device,
            family=_family(model, device),
        )
        # Text questions about one turn: no media workers, and no answer is asked for twice.
        runtime = Runtime(
            ServeConfig(models=(config,), result_cache_entries=0, media_workers=0)
        )
        runtime.start(background=False)
        loop = asyncio.new_event_loop()
        threading.Thread(target=loop.run_forever, daemon=True).start()
        self._runtime, self._loop = runtime, loop
        self._warm_up()

    def _warm_up(self) -> None:
        """The first request of each new size compiles on a GPU, so ask those sizes now:
        what shipvoice.registers asks, and one to four questions on a short and a long text."""
        turn = "agent: How can I help you today?\ncaller: I need to move my cleaning.\n"
        asked = {
            f"moment_{key}": _question(text) for key, text in MODEL_MOMENTS.items()
        }
        for said in ("user: hi", turn, turn * 6):
            for count in range(1, len(asked) + 1):
                request = {
                    "state": said,
                    "questions": dict(list(asked.items())[:count]),
                }
                reply = json.loads(self.run(json.dumps(request).encode()))
                if reply["status"] != 200:
                    raise RuntimeError(f"the decision model did not answer: {reply}")

    def run(self, data: bytes) -> bytes:
        if not hasattr(self, "_runtime"):
            raise RuntimeError("the decision model did not load, see the log at start")
        request = json.loads(data)
        limit = request.get("options", {}).get("deadline_ms")
        call = self._runtime.call("decisions", request, len(data))
        answer = asyncio.run_coroutine_threadsafe(call, self._loop)
        try:
            # LiveKit's thread is shared with its turn detector: never hold it past the limit.
            status, body = answer.result(limit and limit / 1000)
        except TimeoutError:
            answer.cancel()
            raise RuntimeError("no answer within the time limit") from None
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
        request = json.dumps(
            {
                "state": input,
                "questions": questions,
                "options": {"deadline_ms": conn_options.timeout * 1000},
            }
        ).encode()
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
        # The engine says why one question failed. LiveKit's reader would call it invalid.
        failed = {
            name: str(answer["error"])
            for name, answer in parsed.answers.items()
            if "error" in answer
        }
        answered = {n: a for n, a in parsed.answers.items() if n not in failed}
        results, errors = wire.decode_answers(answered)
        return llm.DecisionResponse(
            results=results, errors=errors | failed, model=parsed.model
        )
