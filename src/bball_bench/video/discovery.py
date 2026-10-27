"""Discover video files, probe metadata with OpenCV, detect duplicates, build the manifest."""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import IGNORED_DIRS, PROJECT_ROOT, VIDEO_EXTENSIONS
from ..jsonio import sha256_file
from ..logging_setup import log

logger = logging.getLogger(__name__)

MANIFEST_VERSION = "1.0.0"


def discover_videos(root: Path, ignored_dirs: set[str] = IGNORED_DIRS) -> list[Path]:
    """Recursively find supported video files (case-insensitive extension), skipping ignored/hidden dirs."""
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in ignored_dirs and not d.startswith("."))
        for name in sorted(filenames):
            if Path(name).suffix.lower() in VIDEO_EXTENSIONS:
                found.append(Path(dirpath) / name)
    return found


def probe_video(path: Path) -> dict[str, Any]:
    """Read container metadata via OpenCV. Values OpenCV cannot report are returned as None."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            return {"readable": False, "fps": None, "total_frames": None, "width": None,
                    "height": None, "duration_seconds": None}
        fps = float(cap.get(cv2.CAP_PROP_FPS)) or None
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or None
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or None
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or None
        fourcc_int = int(cap.get(cv2.CAP_PROP_FOURCC))
        fourcc = "".join(chr((fourcc_int >> (8 * i)) & 0xFF) for i in range(4)).strip("\x00") or None
        duration = round(n / fps, 4) if fps and n else None
        return {"readable": True, "fps": round(fps, 4) if fps else None, "total_frames": n,
                "width": w, "height": h, "duration_seconds": duration, "codec_fourcc": fourcc}
    finally:
        cap.release()


def make_video_id(path: Path, sha256: str, taken: set[str]) -> str:
    """Stable ID: sanitized lowercase filename stem; suffixed with a hash prefix on collision."""
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", path.stem).strip("_").lower() or "video"
    vid = base if base not in taken else f"{base}_{sha256[:8]}"
    taken.add(vid)
    return vid


def build_manifest(root: Path = PROJECT_ROOT) -> dict[str, Any]:
    videos = []
    taken: set[str] = set()
    by_hash: dict[str, str] = {}
    for path in discover_videos(root):
        sha = sha256_file(path)
        meta = probe_video(path)
        vid = make_video_id(path, sha, taken)
        dup_of = by_hash.get(sha)
        by_hash.setdefault(sha, vid)
        entry = {
            "video_id": vid,
            "relative_path": path.relative_to(root).as_posix(),
            "source_filename": path.name,
            "source_sha256": sha,
            "file_size_bytes": path.stat().st_size,
            **meta,
            "duplicate_of": dup_of,
            "metadata_source": "opencv",
        }
        videos.append(entry)
        log(logger, logging.INFO, "probed video", video_id=vid, duration=meta["duration_seconds"],
            fps=meta["fps"], duplicate_of=dup_of)
    durations = [v["duration_seconds"] for v in videos if v["duration_seconds"]]
    return {
        "manifest_version": MANIFEST_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "root": ".",
        "video_count": len(videos),
        "unique_video_count": len(by_hash),
        "total_duration_seconds": round(sum(durations), 3),
        "notes": ("Metadata from OpenCV container headers (FFprobe not installed). total_frames may be "
                  "approximate for variable-frame-rate files; timestamps assume constant frame rate."),
        "videos": videos,
    }
