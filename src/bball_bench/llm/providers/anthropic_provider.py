"""Anthropic Claude adapter (sampled frames only; the Messages API has no native video input).

Server-side refusal fallbacks are intentionally NOT enabled: a fallback would answer with a different
model and contaminate per-model benchmark results. Refusals are recorded as errors.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from ...config import BenchmarkSettings
from ...logging_setup import redact
from ..types import FrameInput, ProviderError, ProviderResult, UnsupportedModeError, Usage
from .common import classify_transport_error, parse_json_output, status_error

MAX_IMAGES_PER_REQUEST = 100


class AnthropicProvider:
    name = "anthropic"
    supports_native_video = False

    def __init__(self, settings: BenchmarkSettings, api_key: str):
        import anthropic

        self.settings = settings
        self.model = settings.model
        self.client = anthropic.Anthropic(api_key=api_key, max_retries=0, timeout=settings.request_timeout_seconds)

    def inference_settings(self) -> dict[str, Any]:
        return {"temperature": self.settings.temperature, "max_output_tokens": self.settings.max_output_tokens,
                "thinking": "model default", "structured_output": "output_config.json_schema"}

    def analyze_frames(self, system: str, task: str, frames: list[FrameInput], schema: dict[str, Any]) -> ProviderResult:
        import anthropic

        if len(frames) > MAX_IMAGES_PER_REQUEST:
            raise ProviderError(f"{len(frames)} frames exceeds Anthropic limit of {MAX_IMAGES_PER_REQUEST} images", retryable=False)
        content: list[dict[str, Any]] = [{"type": "text", "text": task}]
        for f in frames:
            content.append({"type": "text", "text": f"Frame at t={f.timestamp_seconds:.3f}s"})
            content.append({"type": "image", "source": {"type": "base64", "media_type": f.mime_type,
                                                        "data": base64.standard_b64encode(f.path.read_bytes()).decode()}})
        kw: dict[str, Any] = {
            "model": self.model, "max_tokens": self.settings.max_output_tokens, "system": system,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
        }
        if self.settings.temperature is not None:
            kw["temperature"] = self.settings.temperature
        try:
            msg = self.client.messages.create(**kw)
        except anthropic.APIStatusError as e:
            raise status_error(e.status_code, f"Anthropic API error: {e.message}", e.request_id) from None
        except anthropic.APIConnectionError as e:
            raise classify_transport_error(e) from None

        if msg.stop_reason == "refusal":
            raise ProviderError(redact(f"model refused (stop_details={getattr(msg, 'stop_details', None)})"),
                                retryable=False, request_id=msg._request_id)
        u = msg.usage
        cache_read = getattr(u, "cache_read_input_tokens", None)
        cache_write = getattr(u, "cache_creation_input_tokens", None)
        usage = Usage(
            input_tokens_total=(u.input_tokens or 0) + (cache_read or 0) + (cache_write or 0),
            cached_input_tokens=cache_read, cache_write_tokens=cache_write, output_tokens_total=u.output_tokens,
            raw=u.model_dump(exclude_none=True, mode="json"),
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text")
        return ProviderResult(text=text, parsed=parse_json_output(text), usage=usage, request_id=msg._request_id,
                              model_version=msg.model, finish_reason=msg.stop_reason)

    def analyze_video(self, system: str, task: str, video_path: Path, fps: float, schema: dict[str, Any]) -> ProviderResult:
        raise UnsupportedModeError("Anthropic Messages API does not accept video input; use sampled_frames")
