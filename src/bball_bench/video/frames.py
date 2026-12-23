"""Deterministic frame sampling and extraction (OpenCV).

Timestamps are computed as frame_index / fps (constant-frame-rate assumption), so the same config
always yields the same frames. A frame is selected for target time t as frame_index = round(t * fps).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..jsonio import read_json, stable_hash, write_json_atomic
from ..logging_setup import log

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SamplingConfig:
    strategy: str = "uniform"           # "uniform" | "event_focused"
    interval_seconds: float = 1.0
    max_frames: int = 64
    max_side: int = 768                 # longest side after resize; aspect ratio preserved; never upscaled
    jpeg_quality: int = 85
    dedup_threshold: float = 2.0        # mean abs diff (0-255) on a 32x32 gray thumbnail; 0 disables
    # event_focused only (EXPERIMENTAL): motion-energy peaks get denser sampling
    event_scan_interval_seconds: float = 0.2
    event_window_seconds: float = 1.5
    event_dense_interval_seconds: float = 0.25
    event_top_k: int = 6

    def key(self) -> str:
        return stable_hash(asdict(self), 12)


@dataclass
class FrameRecord:
    frame_index: int
    timestamp_seconds: float
    path: str
    width: int
    height: int


@dataclass
class FrameSet:
    video_id: str
    config: dict[str, Any]
    config_key: str
    original_total_frames: int | None
    fps: float
    duration_seconds: float
    candidate_frames: int               # timestamps targeted before dedup/budget
    after_dedup_frames: int
    dropped_near_duplicates: int
    frames: list[FrameRecord] = field(default_factory=list)

    @property
    def submitted_frames(self) -> int:
        return len(self.frames)

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["submitted_frames"] = self.submitted_frames
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "FrameSet":
        d = dict(d)
        d.pop("submitted_frames", None)
        d["frames"] = [FrameRecord(**f) for f in d["frames"]]
        return cls(**d)


def uniform_indices(total_frames: int, fps: float, interval: float) -> list[int]:
    if total_frames <= 0 or fps <= 0 or interval <= 0:
        return []
    step = interval * fps
    idx, k = [], 0
    while True:
        i = int(round(k * step))
        if i >= total_frames:
            break
        if not idx or i != idx[-1]:
            idx.append(i)
        k += 1
    return idx


def subsample_evenly(items: list[int], budget: int) -> list[int]:
    """Deterministically keep `budget` items spread evenly (always keeps first and last)."""
    if budget <= 0:
        return []
    if len(items) <= budget:
        return list(items)
    picks = np.linspace(0, len(items) - 1, budget).round().astype(int)
    return [items[i] for i in sorted(set(picks.tolist()))]


def resize_keep_aspect(img: np.ndarray, max_side: int) -> np.ndarray:
    import cv2

    h, w = img.shape[:2]
    scale = min(1.0, max_side / max(h, w))
    if scale >= 1.0:
        return img
    return cv2.resize(img, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)


def _thumb(img: np.ndarray) -> np.ndarray:
    import cv2

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)


def _read_frames(path: Path, wanted: list[int]) -> dict[int, np.ndarray]:
    """Sequentially decode and keep only wanted indices (decode-accurate; avoids keyframe seek drift)."""
    import cv2

    wanted_set = set(wanted)
    last = max(wanted) if wanted else -1
    out: dict[int, np.ndarray] = {}
    cap = cv2.VideoCapture(str(path))
    try:
        i = 0
        while i <= last and cap.grab():
            if i in wanted_set:
                ok, frame = cap.retrieve()
                if ok:
                    out[i] = frame
            i += 1
    finally:
        cap.release()
    return out


def can_decode(path: Path) -> bool:
    """True when OpenCV decodes the first frame (some OpenCV builds cannot decode AV1, for example)."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    try:
        return bool(cap.isOpened() and cap.read()[0])
    finally:
        cap.release()


def keyframe_times(path: Path, timeout_s: float = 30.0) -> list[float]:
    """Seconds (from the first frame) of the video's keyframes, read from the container without decoding. [] when
    ffprobe is missing or fails."""
    import shutil
    import subprocess

    if not shutil.which("ffprobe"):
        return []
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
           "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", str(path)]
    try:
        out = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout_s).stdout
    except (subprocess.SubprocessError, OSError):
        return []
    rows = [line.split(",") for line in out.splitlines() if "," in line]
    pts = [(float(r[0]), "K" in r[1]) for r in rows if r[0] not in ("", "N/A")]
    first = min((t for t, _ in pts), default=0.0)
    return sorted(round(t - first, 3) for t, key in pts if key)


def wide_gamut(path: Path, timeout_s: float = 30.0) -> bool:
    """True for a video tagged with wider colours than HD video's, such as an iPhone's Display P3. OpenCV 5 converts
    every such frame to RGB about 20 times slower (70 ms on the test server). False when ffprobe cannot tell."""
    import shutil
    import subprocess

    if not shutil.which("ffprobe"):
        return False
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
           "-show_entries", "stream=color_primaries", "-of", "csv=p=0", str(path)]
    try:
        out = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout_s).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return False
    return out in ("smpte432", "smpte431", "smpte428", "bt2020", "film")


def decodable_copy(path: Path, out_dir: Path, name: str, timeout_s: float = 900.0) -> Path:
    """The video itself when OpenCV can decode it, otherwise an H.264 copy made once with ffmpeg.

    Every frame is kept (`-fps_mode passthrough`), so frame indices and timestamps stay those of the original.
    The copy is out_dir/<name>.mp4 and is reused. Without ffmpeg, or when ffmpeg fails, the original is returned
    and the caller reports that no frames could be extracted.
    """
    import shutil
    import subprocess

    path = Path(path)
    if can_decode(path):
        return path
    out = Path(out_dir) / f"{name}.mp4"
    if out.exists() and can_decode(out):
        return out
    if not shutil.which("ffmpeg"):
        log(logger, logging.WARNING, "OpenCV cannot decode the video and ffmpeg is not installed", video=path.name)
        return path
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.mp4")
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(path), "-map", "0:v:0", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "18", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", "-an", str(tmp)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout_s)
    except (subprocess.SubprocessError, OSError) as e:
        tmp.unlink(missing_ok=True)
        log(logger, logging.WARNING, "ffmpeg could not convert the video", video=path.name, error=type(e).__name__)
        return path
    tmp.replace(out)
    log(logger, logging.INFO, "video converted to H.264 for decoding", video=path.name, copy=out.name)
    return out


def motion_energy(path: Path, fps: float, total_frames: int, scan_interval: float) -> list[tuple[int, float]]:
    """Mean abs difference between consecutive scan frames (32x32 gray). Used only by the experimental mode."""
    idx = uniform_indices(total_frames, fps, scan_interval)
    frames = _read_frames(path, idx)
    energy, prev = [], None
    for i in idx:
        if i not in frames:
            continue
        t = _thumb(frames[i])
        energy.append((i, float(np.abs(t - prev).mean()) if prev is not None else 0.0))
        prev = t
    return energy


def event_focused_indices(path: Path, fps: float, total_frames: int, cfg: SamplingConfig) -> list[int]:
    """EXPERIMENTAL: a coarse uniform baseline plus dense windows around the top motion peaks.

    Peaks come from frame differencing only - they are NOT verified events and may miss shots.
    """
    budget = cfg.max_frames
    baseline = subsample_evenly(uniform_indices(total_frames, fps, max(cfg.interval_seconds, 2.0)), budget // 3)
    energy = motion_energy(path, fps, total_frames, cfg.event_scan_interval_seconds)
    win = int(cfg.event_window_seconds * fps)
    peaks: list[int] = []
    for i, _e in sorted(energy, key=lambda x: (-x[1], x[0])):
        if all(abs(i - p) > win for p in peaks):
            peaks.append(i)
        if len(peaks) >= cfg.event_top_k:
            break
    dense: set[int] = set()
    step = max(1, int(round(cfg.event_dense_interval_seconds * fps)))
    for p in sorted(peaks):
        dense.update(range(max(0, p - win), min(total_frames, p + win + 1), step))
    remaining = budget - len(baseline)
    dense_sorted = subsample_evenly(sorted(dense - set(baseline)), max(0, remaining))
    return sorted(set(baseline) | set(dense_sorted))


def extract_frames(
    video_path: Path,
    video_id: str,
    out_root: Path,
    fps: float,
    total_frames: int,
    cfg: SamplingConfig,
    force: bool = False,
) -> FrameSet:
    """Extract frames for one video into out_root/<video_id>/<config_key>/ and write index.json.

    Re-uses an existing index for the same config unless force=True. One without frames is a failed decode (AV1 on some
    OpenCV builds) and is tried again.
    """
    import cv2

    out_dir = out_root / video_id / cfg.key()
    index_path = out_dir / "index.json"
    if index_path.exists() and not force:
        known = FrameSet.from_json(read_json(index_path))
        if known.frames:
            return known

    if cfg.strategy == "uniform":
        candidates = uniform_indices(total_frames, fps, cfg.interval_seconds)
    elif cfg.strategy == "event_focused":
        candidates = event_focused_indices(video_path, fps, total_frames, cfg)
    else:
        raise ValueError(f"unknown sampling strategy: {cfg.strategy}")

    decoded = _read_frames(video_path, candidates)
    kept: list[int] = []
    prev_thumb = None
    for i in candidates:
        if i not in decoded:
            continue
        th = _thumb(decoded[i])
        if cfg.dedup_threshold > 0 and prev_thumb is not None and float(np.abs(th - prev_thumb).mean()) < cfg.dedup_threshold:
            continue
        kept.append(i)
        prev_thumb = th
    after_dedup = len(kept)
    kept = subsample_evenly(kept, cfg.max_frames)

    out_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for i in kept:
        img = resize_keep_aspect(decoded[i], cfg.max_side)
        ts = round(i / fps, 3)
        name = f"f{i:06d}_t{ts:09.3f}.jpg"
        cv2.imwrite(str(out_dir / name), img, [cv2.IMWRITE_JPEG_QUALITY, cfg.jpeg_quality])
        records.append(FrameRecord(i, ts, name, int(img.shape[1]), int(img.shape[0])))

    fs = FrameSet(
        video_id=video_id, config=asdict(cfg), config_key=cfg.key(), original_total_frames=total_frames,
        fps=fps, duration_seconds=round(total_frames / fps, 4), candidate_frames=len(candidates),
        after_dedup_frames=after_dedup, dropped_near_duplicates=len(candidates) - after_dedup, frames=records,
    )
    write_json_atomic(index_path, fs.to_json())
    log(logger, logging.INFO, "extracted frames", video_id=video_id, config_key=cfg.key(),
        candidates=len(candidates), after_dedup=after_dedup, submitted=len(records))
    return fs


def frame_paths(fs: FrameSet, out_root: Path) -> list[Path]:
    base = out_root / fs.video_id / fs.config_key
    return [base / f.path for f in fs.frames]


def extract_window(video_path: Path, video_id: str, out_root: Path, fps: float, total_frames: int, start_s: float,
                   end_s: float, interval: float, max_side: int, jpeg_quality: int = 85) -> list[FrameRecord]:
    """Frames every `interval` s in [start_s, end_s] (clipped to the video), one seek + sequential decode.

    Files are shared between overlapping windows: out_root/<video_id>/f<frame>_w<max_side>.jpg.
    """
    import cv2

    start_s, end_s = max(0.0, start_s), min(end_s, (total_frames - 1) / fps)
    idx: list[int] = []
    t = start_s
    while t <= end_s + 1e-9:
        i = min(total_frames - 1, int(round(t * fps)))
        if not idx or i != idx[-1]:
            idx.append(i)
        t += interval
    out_dir = out_root / video_id
    out_dir.mkdir(parents=True, exist_ok=True)
    names = {i: f"f{i:06d}_w{max_side}.jpg" for i in idx}
    missing = [i for i in idx if not (out_dir / names[i]).exists()]
    sizes: dict[int, tuple[int, int]] = {}
    if missing:
        cap = cv2.VideoCapture(str(video_path))
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, missing[0])
            want = set(missing)
            for i in range(missing[0], missing[-1] + 1):
                if not cap.grab():
                    break
                if i in want:                       # only these are converted to RGB, which can cost more than decoding
                    ok, frame = cap.retrieve()
                    if not ok:
                        break
                    img = resize_keep_aspect(frame, max_side)
                    # Whole or not at all: overlapping windows are decoded in parallel and share these files.
                    part = out_dir / f"part_{threading.get_ident()}_{names[i]}"
                    cv2.imwrite(str(part), img, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
                    part.replace(out_dir / names[i])
                    sizes[i] = (int(img.shape[1]), int(img.shape[0]))
        finally:
            cap.release()
    records = []
    for i in idx:
        path = out_dir / names[i]
        if not path.exists():
            continue
        if i not in sizes:
            img = cv2.imread(str(path))
            sizes[i] = (int(img.shape[1]), int(img.shape[0]))
        records.append(FrameRecord(i, round(i / fps, 3), names[i], *sizes[i]))
    return records

