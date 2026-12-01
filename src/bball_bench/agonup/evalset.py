"""Evaluation set helpers: short display codes and file paths for the labelled videos (old 13 + client Data/)."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from ..config import MANIFEST_PATH, PROJECT_ROOT
from ..jsonio import read_json

TIKTOK_ID = re.compile(r"^v[0-9a-z]{2}044g[a-z0-9]{25}$")


def short_id(video_id: str) -> str:
    """6-character code used in tables: c5m6nb for the TikTok ids, the last 6 characters for the 40-character upload
    names of the client's Data/ folder, the first letters otherwise."""
    if TIKTOK_ID.match(video_id):
        return video_id[12:18]
    if re.fullmatch(r"[a-z0-9]{30,}", video_id):
        return video_id[-6:]
    return re.sub(r"[^a-z0-9]+", "", video_id.lower())[:6]


@lru_cache(maxsize=1)
def _manifest() -> dict[str, dict]:
    return {v["video_id"]: v for v in read_json(MANIFEST_PATH)["videos"]}


def video_path(video_id: str) -> Path:
    """Local file of a manifest video (videos/<file> for the old 13, videos/Data/<video_id>.mp4 for the client's)."""
    return PROJECT_ROOT / _manifest()[video_id]["relative_path"]
