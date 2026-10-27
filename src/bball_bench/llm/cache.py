"""On-disk cache of successful provider responses, keyed by everything that affects the output."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import CACHE_DIR
from ..jsonio import read_json, stable_hash, write_json_atomic


def cache_key(*, video_sha256: str, provider: str, model: str, prompt_version: str, mode: str,
              sampling: dict[str, Any], inference: dict[str, Any]) -> str:
    return stable_hash({
        "video_sha256": video_sha256, "provider": provider, "model": model, "prompt_version": prompt_version,
        "mode": mode, "sampling": sampling, "inference": inference,
    }, 32)


class ResponseCache:
    def __init__(self, root: Path = CACHE_DIR):
        self.root = root

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        p = self._path(key)
        return read_json(p) if p.exists() else None

    def put(self, key: str, value: dict[str, Any]) -> None:
        write_json_atomic(self._path(key), value)
