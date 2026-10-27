"""Google Gemini adapter (google-genai SDK): sampled frames and native video via the Files API.

Native video: the provider samples the uploaded video itself (default 1 fps; configurable via
VideoMetadata.fps). It does NOT process every original frame. Token usage is reported per modality in
usage_metadata.prompt_tokens_details when available.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import httpx

from ...config import BenchmarkSettings
from ...logging_setup import log, redact
from ..types import FrameInput, ProviderError, ProviderResult, Usage
from .common import classify_transport_error, parse_json_output, status_error

logger = logging.getLogger(__name__)

_MEDIA_RES = {"low": "MEDIA_RESOLUTION_LOW", "medium": "MEDIA_RESOLUTION_MEDIUM", "high": "MEDIA_RESOLUTION_HIGH"}


class GeminiProvider:
    name = "gemini"
    supports_native_video = True

    def __init__(self, settings: BenchmarkSettings, api_key: str):
        from google import genai
        from google.genai import types

        self.settings = settings
        self.model = settings.model
        self._types = types
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=int(settings.request_timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),  # retries are handled by our policy
            ),
        )

    def inference_settings(self) -> dict[str, Any]:
        return {"temperature": self.settings.temperature, "max_output_tokens": self.settings.max_output_tokens,
                "media_resolution": self.settings.gemini_media_resolution or None,
                "structured_output": "response_json_schema"}

    def _config(self, system: str, schema: dict[str, Any]):
        t = self._types
        kw: dict[str, Any] = {
            "system_instruction": system,
            "response_mime_type": "application/json",
            "response_json_schema": schema,
            "max_output_tokens": self.settings.max_output_tokens,
        }
        if self.settings.temperature is not None:
            kw["temperature"] = self.settings.temperature
        if self.settings.gemini_media_resolution in _MEDIA_RES:
            kw["media_resolution"] = getattr(t.MediaResolution, _MEDIA_RES[self.settings.gemini_media_resolution])
        return t.GenerateContentConfig(**kw)

    def _generate(self, contents: list[Any], system: str, schema: dict[str, Any]) -> ProviderResult:
        from google.genai import errors

        try:
            resp = self.client.models.generate_content(model=self.model, contents=contents,
                                                       config=self._config(system, schema))
        except errors.APIError as e:
            raise status_error(getattr(e, "code", None), f"Gemini API error: {e}", None) from None
        except (httpx.HTTPError, OSError) as e:  # transport errors
            raise classify_transport_error(e) from None
        return self._to_result(resp)

    def _to_result(self, resp: Any) -> ProviderResult:
        um = getattr(resp, "usage_metadata", None)
        usage = Usage()
        if um is not None:
            prompt = um.prompt_token_count
            cand = um.candidates_token_count
            thoughts = um.thoughts_token_count
            usage = Usage(
                input_tokens_total=prompt,
                cached_input_tokens=um.cached_content_token_count,
                output_tokens_total=None if cand is None and thoughts is None else (cand or 0) + (thoughts or 0),
                reasoning_tokens=thoughts,
                modality_input_tokens={str(getattr(d.modality, "value", d.modality)): d.token_count
                                       for d in (um.prompt_tokens_details or [])} or None,
                raw=um.model_dump(exclude_none=True, mode="json"),
            )
        finish = None
        if resp.candidates:
            fr = resp.candidates[0].finish_reason
            finish = str(getattr(fr, "value", fr)) if fr is not None else None
        try:
            text = resp.text or ""
        except Exception:
            text = ""
        return ProviderResult(text=text, parsed=parse_json_output(text), usage=usage,
                              request_id=getattr(resp, "response_id", None),
                              model_version=getattr(resp, "model_version", None), finish_reason=finish)

    def analyze_frames(self, system: str, task: str, frames: list[FrameInput], schema: dict[str, Any]) -> ProviderResult:
        t = self._types
        parts: list[Any] = [t.Part.from_text(text=task)]
        for f in frames:
            parts.append(t.Part.from_text(text=f"Frame at t={f.timestamp_seconds:.3f}s"))
            parts.append(t.Part.from_bytes(data=f.path.read_bytes(), mime_type=f.mime_type))
        return self._generate([t.Content(role="user", parts=parts)], system, schema)

    def analyze_video(self, system: str, task: str, video_path: Path, fps: float, schema: dict[str, Any]) -> ProviderResult:
        """Uploads the video to the Gemini Files API (stored by Google ~48h; deleted after the call)."""
        from google.genai import errors

        t = self._types
        try:
            uploaded = self.client.files.upload(file=str(video_path), config=t.UploadFileConfig(mime_type="video/mp4"))
            deadline = time.monotonic() + 300
            while str(getattr(uploaded.state, "name", uploaded.state)) == "PROCESSING":
                if time.monotonic() > deadline:
                    raise ProviderError("Gemini file processing timed out", retryable=False)
                time.sleep(2)
                uploaded = self.client.files.get(name=uploaded.name)
            if str(getattr(uploaded.state, "name", uploaded.state)) != "ACTIVE":
                raise ProviderError(f"Gemini file not usable: state={uploaded.state}", retryable=False)
        except errors.APIError as e:
            raise status_error(getattr(e, "code", None), f"Gemini upload error: {e}", None) from None
        except ProviderError:
            raise
        except (httpx.HTTPError, OSError) as e:
            err = classify_transport_error(e)
            err.completion_unknown = False  # uploads are not billed as generation
            raise err from None
        try:
            video_part = t.Part(file_data=t.FileData(file_uri=uploaded.uri, mime_type=uploaded.mime_type),
                                video_metadata=t.VideoMetadata(fps=fps))
            result = self._generate([t.Content(role="user", parts=[video_part, t.Part.from_text(text=task)])],
                                    system, schema)
            result.extra["uploaded_file_name"] = uploaded.name
            return result
        finally:
            try:
                self.client.files.delete(name=uploaded.name)
            except Exception as e:  # pragma: no cover
                log(logger, logging.WARNING, "could not delete uploaded file (expires automatically)",
                    error=redact(str(e))[:200])
