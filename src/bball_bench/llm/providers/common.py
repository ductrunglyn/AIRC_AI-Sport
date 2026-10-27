"""Helpers shared by provider adapters."""

from __future__ import annotations

import json
from typing import Any

from ...logging_setup import redact
from ..types import ProviderError


def parse_json_output(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{"):] if "{" in t else t
    try:
        val = json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            val = json.loads(t[start:end + 1])
        except json.JSONDecodeError:
            return None
    return val if isinstance(val, dict) else None


def classify_transport_error(exc: BaseException) -> ProviderError:
    """Map httpx-level failures: connect failures are safe to retry; anything after sending is 'unknown'."""
    import httpx

    root = exc
    while root.__cause__ is not None and not isinstance(root, httpx.HTTPError):
        root = root.__cause__
    msg = redact(f"{type(exc).__name__}: {exc}")
    if isinstance(root, (httpx.ConnectError, httpx.ConnectTimeout)):
        return ProviderError(msg, retryable=True, completion_unknown=False)
    return ProviderError(msg, retryable=True, completion_unknown=True)


def status_error(status: int | None, message: str, request_id: str | None) -> ProviderError:
    msg = redact(message)
    if status in (400, 404) and any(w in msg.lower() for w in ("image", "video", "modality", "mime")):
        msg += " (the selected model may not support this image/video input)"
    retryable = status is not None and (status == 429 or status >= 500)
    return ProviderError(msg, retryable=retryable, completion_unknown=False, status_code=status, request_id=request_id)
