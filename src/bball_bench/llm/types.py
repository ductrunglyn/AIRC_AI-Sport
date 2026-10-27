"""Provider-neutral request/response types and error classes."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass
class Usage:
    """Normalized usage. None = provider did not report it (never coerced to 0)."""

    input_tokens_total: int | None = None       # all prompt tokens incl. cached reads and cache writes
    cached_input_tokens: int | None = None      # cache-read tokens (subset of total)
    cache_write_tokens: int | None = None       # cache-creation tokens (subset of total; Anthropic)
    output_tokens_total: int | None = None      # all generated tokens incl. reasoning/thinking
    reasoning_tokens: int | None = None         # subset of output (if reported separately)
    modality_input_tokens: dict[str, int] | None = None   # e.g. {"TEXT": 900, "IMAGE": 16000}
    raw: dict[str, Any] = field(default_factory=dict)     # provider usage object as returned

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProviderResult:
    text: str
    parsed: dict[str, Any] | None
    usage: Usage
    request_id: str | None
    model_version: str | None
    finish_reason: str | None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class FrameInput:
    path: Path
    timestamp_seconds: float
    mime_type: str = "image/jpeg"


class ProviderError(Exception):
    """Base error; message must already be sanitized (no secrets)."""

    def __init__(self, message: str, *, retryable: bool = False, completion_unknown: bool = False,
                 status_code: int | None = None, request_id: str | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.completion_unknown = completion_unknown   # request may have been processed (and billed)
        self.status_code = status_code
        self.request_id = request_id


class ConfigurationError(Exception):
    pass


class UnsupportedModeError(ConfigurationError):
    pass


class Provider(Protocol):
    name: str
    model: str
    supports_native_video: bool

    def analyze_frames(self, system: str, task: str, frames: list[FrameInput], schema: dict[str, Any]) -> ProviderResult: ...

    def analyze_video(self, system: str, task: str, video_path: Path, fps: float, schema: dict[str, Any]) -> ProviderResult: ...

    def inference_settings(self) -> dict[str, Any]: ...
