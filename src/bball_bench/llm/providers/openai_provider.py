"""OpenAI adapter (Chat Completions, sampled frames only). No native video input."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

from ...config import BenchmarkSettings
from ..types import FrameInput, ProviderResult, UnsupportedModeError, Usage
from .common import classify_transport_error, parse_json_output, status_error


class OpenAIProvider:
    name = "openai"
    supports_native_video = False

    def __init__(self, settings: BenchmarkSettings, api_key: str):
        import openai

        self.settings = settings
        self.model = settings.model
        self.detail = os.environ.get("BENCHMARK_OPENAI_IMAGE_DETAIL", "auto")
        # blank = model default; e.g. minimal | low | medium | high for reasoning models
        self.reasoning_effort = os.environ.get("BENCHMARK_OPENAI_REASONING_EFFORT", "").strip() or None
        self.client = openai.OpenAI(api_key=api_key, max_retries=0, timeout=settings.request_timeout_seconds)

    def inference_settings(self) -> dict[str, Any]:
        out = {"temperature": self.settings.temperature, "max_output_tokens": self.settings.max_output_tokens,
               "image_detail": self.detail, "structured_output": "response_format.json_schema(strict)"}
        if self.reasoning_effort:  # only when set, so earlier cache keys stay valid
            out["reasoning_effort"] = self.reasoning_effort
        return out

    def analyze_frames(self, system: str, task: str, frames: list[FrameInput], schema: dict[str, Any]) -> ProviderResult:
        import openai

        content: list[dict[str, Any]] = [{"type": "text", "text": task}]
        for f in frames:
            b64 = base64.standard_b64encode(f.path.read_bytes()).decode()
            content.append({"type": "text", "text": f"Frame at t={f.timestamp_seconds:.3f}s"})
            content.append({"type": "image_url", "image_url": {"url": f"data:{f.mime_type};base64,{b64}", "detail": self.detail}})
        kw: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "shot_predictions", "strict": True, "schema": schema}},
            "max_completion_tokens": self.settings.max_output_tokens,
        }
        if self.settings.temperature is not None:
            kw["temperature"] = self.settings.temperature
        if self.reasoning_effort:
            kw["reasoning_effort"] = self.reasoning_effort
        try:
            resp = self.client.chat.completions.create(**kw)
        except openai.APIStatusError as e:
            raise status_error(e.status_code, f"OpenAI API error: {e.message}", e.request_id) from None
        except openai.APIConnectionError as e:
            raise classify_transport_error(e) from None
        u = resp.usage
        usage = Usage()
        if u is not None:
            ptd = getattr(u, "prompt_tokens_details", None)
            ctd = getattr(u, "completion_tokens_details", None)
            usage = Usage(input_tokens_total=u.prompt_tokens, output_tokens_total=u.completion_tokens,
                          cached_input_tokens=getattr(ptd, "cached_tokens", None) if ptd else None,
                          reasoning_tokens=getattr(ctd, "reasoning_tokens", None) if ctd else None,
                          raw=u.model_dump(exclude_none=True, mode="json"))
        choice = resp.choices[0]
        text = choice.message.content or ""
        return ProviderResult(text=text, parsed=parse_json_output(text), usage=usage, request_id=resp._request_id,
                              model_version=resp.model, finish_reason=choice.finish_reason)

    def analyze_video(self, system: str, task: str, video_path: Path, fps: float, schema: dict[str, Any]) -> ProviderResult:
        raise UnsupportedModeError("OpenAI adapter does not implement native video input; use sampled_frames")
