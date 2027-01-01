"""vela3.1-pico in LiveKit's inference process, on the CPU, read by the model's own loader."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any

from livekit.agents.inference_runner import _InferenceRunner

from shipvoice.decisions._process import (
    InProcess,
    OneAtATime,
    Reply,
    split_revision,
)

# Not a setting: the loader is Python code inside the model's repository, so only the commit
# we read and tested runs.
MODEL = "vllm-sr/vela3.1-pico-150m@8d64b784777d2cf7d5527a0edab769bc323c84c1"


class _Runner(OneAtATime):
    INFERENCE_METHOD = "shipvoice_vela_pico"

    def load(self) -> None:
        try:
            import onnxruntime  # noqa: F401
            import torch  # noqa: F401
            import transformers  # noqa: F401
            from huggingface_hub import snapshot_download
        except ImportError as error:
            raise RuntimeError(
                "VelaPico needs its extra: pip install 'shipvoice[vela-pico]'"
            ) from error

        model, revision = split_revision(MODEL)
        package = Path(snapshot_download(model, revision=revision))
        file = package / "onnx" / "run_onnx_int8.py"
        spec = importlib.util.spec_from_file_location("shipvoice_vela_loader", file)
        assert spec and spec.loader
        loader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loader)
        threads = int(os.environ.get("SHIPVOICE_VELA_THREADS") or 4)
        self._encoder = loader.load(package, threads)

    def answer(self, request: dict[str, Any]) -> Reply:
        found = self._encoder.system_one(request["state"], request["questions"], MODEL)
        return 200, dict(found)


_InferenceRunner.register_runner(_Runner)


class VelaPico(InProcess):
    """vela3.1-pico 150M, int8, on this agent server's own CPU."""

    def __init__(self) -> None:
        super().__init__(_Runner.INFERENCE_METHOD, MODEL)
