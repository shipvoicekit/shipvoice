"""What every decision model here shares: one copy in LiveKit's inference process, and the
LiveKit ``llm.DecisionModel`` that asks it from a call."""

from __future__ import annotations

import json
from abc import abstractmethod
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from livekit import rtc
from livekit.agents import (
    APIConnectionError,
    APIConnectOptions,
    APIError,
    get_job_context,
    llm,
)

# Private in LiveKit "until we stabilize the API": the extras keep a narrow range.
from livekit.agents.inference_runner import _InferenceRunner
from livekit.agents.llm import _systemone as wire

Reply = tuple[int, dict[str, Any]]


def question(text: str) -> dict[str, Any]:
    return dict(wire.encode_question(llm.Probability(text)))


def split_revision(name: str) -> tuple[str, str | None]:
    """MODEL@REVISION as its two parts."""
    model, _, revision = name.partition("@")
    return model, revision or None


class OneAtATime(_InferenceRunner):
    """A runner for an engine that answers in plain Python, one request after the other.

    LiveKit shares its inference threads with its own turn detector, so a request never holds
    one past its time limit, and a request that is still waiting by then is dropped.
    """

    @abstractmethod
    def load(self) -> None:
        """Load the model. An error here leaves the server taking calls with checks off."""

    @abstractmethod
    def answer(self, request: dict[str, Any]) -> Reply:
        """A status and a body, as a System One server would send them."""

    def initialize(self) -> None:
        self.load()
        self._worker = ThreadPoolExecutor(1, thread_name_prefix=self.INFERENCE_METHOD)
        hello = {"q": question("The caller asks to speak with a person.")}
        reply = self.run(json.dumps({"state": "user: hi", "questions": hello}).encode())
        if json.loads(reply)["status"] != 200:
            raise RuntimeError(f"the decision model did not answer: {reply!r}")

    def run(self, data: bytes) -> bytes:
        if not hasattr(self, "_worker"):
            raise RuntimeError("the decision model did not load, see the log at start")
        request = json.loads(data)
        limit = request.pop("options", {}).get("deadline_ms")
        waiting = self._worker.submit(self.answer, request)
        try:
            status, body = waiting.result(limit and limit / 1000)
        except TimeoutError:
            waiting.cancel()
            raise RuntimeError("no answer within the time limit") from None
        return json.dumps({"status": status, "body": body}).encode()


class InProcess(llm.DecisionModel):
    """A LiveKit decision model that runs on this agent server.

    Make it inside the entrypoint: it reaches the model through the call's job context.
    """

    def __init__(self, method: str, model: str) -> None:
        super().__init__(
            capabilities=llm.DecisionCapabilities(
                decision_kinds=["probability", "choice", "score"]
            )
        )
        self._executor = get_job_context().inference_executor
        self._method, self._model = method, model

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
        request = json.dumps(
            {
                "state": input,
                "questions": {n: wire.encode_question(d) for n, d in decisions.items()},
                "options": {"deadline_ms": conn_options.timeout * 1000},
            }
        ).encode()
        try:
            raw = await self._executor.do_inference(self._method, request)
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
