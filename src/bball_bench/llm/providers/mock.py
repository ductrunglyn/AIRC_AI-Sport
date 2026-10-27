"""Offline mock provider for tests and pipeline smoke checks. Its output is NOT a model prediction."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...config import BenchmarkSettings
from ..types import FrameInput, ProviderResult, Usage


class MockProvider:
    name = "mock"
    supports_native_video = True

    def __init__(self, settings: BenchmarkSettings, response: dict[str, Any] | None = None):
        self.settings = settings
        self.model = settings.model or "mock-model"
        self.response = response or {"video_summary": "mock", "shots": []}
        self.calls = 0

    def inference_settings(self) -> dict[str, Any]:
        return {"mock": True}

    def _result(self, n_images: int) -> ProviderResult:
        self.calls += 1
        text = json.dumps(self.response)
        return ProviderResult(text=text, parsed=self.response,
                              usage=Usage(input_tokens_total=100 + 250 * n_images, output_tokens_total=50),
                              request_id=f"mock-{self.calls}", model_version=self.model, finish_reason="STOP")

    def analyze_frames(self, system: str, task: str, frames: list[FrameInput], schema: dict[str, Any]) -> ProviderResult:
        return self._result(len(frames))

    def analyze_video(self, system: str, task: str, video_path: Path, fps: float, schema: dict[str, Any]) -> ProviderResult:
        return self._result(0)
