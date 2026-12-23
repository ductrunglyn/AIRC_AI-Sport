"""Ball and person detection for juggling videos, with a pretrained COCO detector used as is (no training).

`detect_video` runs the detector once and keeps every raw box (cached by the script), so the cheaper steps below
can be re-tuned without detecting again. `build_track` then picks the juggled ball, the one that MOVES: balls lying
on the ground and ball icons printed on the video stay in place, so a candidate that has a detection at about the
same spot in most frames of the surrounding second is dropped. Among moving candidates the one closest to the
previous position is kept, within a speed limit, so the pick does not jump between balls. Scene cuts (edited clips)
are found by a colour-histogram jump.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from .events import PersonTracker

COCO_PERSON, COCO_BALL = 0, 32


def is_cut(prev_hist: np.ndarray | None, frame: np.ndarray, threshold: float) -> tuple[bool, np.ndarray]:
    small = cv2.resize(frame, (64, 112))
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    if prev_hist is None:
        return False, hist
    return cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL) < threshold, hist


def mark_static(cands: list[np.ndarray], fps: float, window_s: float = 0.5, tol_ball: float = 0.5,
                share: float = 0.5) -> list[np.ndarray]:
    """For each frame, a boolean per candidate: True when a ball sits at about the same spot in at least `share` of
    the frames within +-`window_s` (a resting ball or a printed icon, not the juggled one)."""
    k = max(1, int(round(window_s * fps)))
    out: list[np.ndarray] = []
    for i, c in enumerate(cands):
        if len(c) == 0:
            out.append(np.zeros(0, dtype=bool))
            continue
        lo, hi = max(0, i - k), min(len(cands), i + k + 1)
        hits = np.zeros(len(c), dtype=int)
        for j in range(lo, hi):
            o = cands[j]
            if j == i or len(o) == 0:
                continue
            d = np.hypot(c[:, None, 0] - o[None, :, 0], c[:, None, 1] - o[None, :, 1])
            tol = np.maximum(tol_ball * np.maximum(c[:, 2], c[:, 3]), 4.0)[:, None]
            hits += np.any(d <= tol, axis=1)
        out.append(hits >= share * (hi - lo - 1))
    return out


def select_ball(cands: list[np.ndarray], static: list[np.ndarray], fps: float, frame_h: float,
                keep_s: float = 0.3, step_ball: float = 1.5, step_frac: float = 0.06) -> np.ndarray:
    """One ball per frame (cx, cy, w, h, conf) or NaN.

    While the ball was seen less than `keep_s` ago, only a moving candidate within a per-frame step of
    max(`step_ball` diameters, `step_frac` of the frame height) of the last pick is accepted; otherwise the frame
    stays empty rather than jumping to another ball. After `keep_s` without the ball, the most confident moving
    candidate is taken again.
    """
    out = np.full((len(cands), 5), np.nan)
    last, last_f = None, -10**9
    keep = int(round(keep_s * fps))
    for i, (c, st) in enumerate(zip(cands, static)):
        moving = c[~st] if len(c) else c
        if len(moving) == 0:
            continue
        if last is not None and i - last_f <= keep:
            d = np.hypot(moving[:, 0] - last[0], moving[:, 1] - last[1])
            step = max(step_ball * max(last[2], last[3]), step_frac * frame_h) * (i - last_f)
            if d.min() > step:
                continue
            pick = moving[int(d.argmin())]
        else:
            pick = moving[int(moving[:, 4].argmax())]
        out[i] = pick
        last, last_f = pick, i
    return out


def detect_video(path: Path, weights: Path, imgsz: int = 1024, conf: float = 0.1, cut_threshold: float = 0.5,
                 progress: Callable[[int, int], None] | None = None,
                 partial: Callable[[dict[str, Any]], None] | None = None, partial_every: int = 15) -> dict[str, Any]:
    """Runs the detector on every frame and returns the raw boxes (cached by the caller).

    `partial`, if given, is called every `partial_every` frames with the detections so far (same keys as the
    result, lists shared, not copied), so a caller can count touches while detection is still running."""
    from ultralytics import YOLO  # heavy import, only when detection actually runs

    model = YOLO(str(weights))
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    balls: list[list[list[float]]] = []
    persons: list[list[list[float]]] = []
    cuts: list[bool] = []
    hist = None
    t0 = time.perf_counter()
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        cut, hist = is_cut(hist, frame, cut_threshold)
        cuts.append(bool(cut))
        r = model.predict(frame, imgsz=imgsz, conf=conf, classes=[COCO_PERSON, COCO_BALL], verbose=False)[0]
        cls = r.boxes.cls.cpu().numpy().astype(int)
        xywh, xyxy, sc = r.boxes.xywh.cpu().numpy(), r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()
        balls.append([[round(float(v), 1) for v in (*xywh[k], sc[k])] for k in np.flatnonzero(cls == COCO_BALL)])
        persons.append([[round(float(v), 1) for v in xyxy[k]]
                        for k in np.flatnonzero((cls == COCO_PERSON) & (sc >= max(conf, 0.3)))])
        if progress and len(cuts) % 100 == 0:
            progress(len(cuts), total)
        if partial and len(cuts) % partial_every == 0:
            partial({"fps": fps, "frames": len(cuts), "width": width, "height": height, "balls": balls,
                     "persons": persons, "cuts": cuts})
    cap.release()
    if not cuts:                                    # otherwise the count would be 0, as if nobody had touched the ball
        raise RuntimeError(f"No frame could be decoded: {path}")
    elapsed = time.perf_counter() - t0
    n = len(cuts)
    return {
        "fps": fps, "frames": n, "width": width, "height": height,
        "balls": balls, "persons": persons, "cuts": cuts,
        "timing": {"detect_seconds": round(elapsed, 2), "video_seconds": round(n / fps, 2),
                   "speed_x": round((n / fps) / elapsed, 2) if elapsed > 0 else None},
        "detector": {"weights": Path(weights).name, "imgsz": imgsz, "conf": conf, "classes": ["person", "sports ball"]},
    }


def build_track(det: dict[str, Any]) -> dict[str, Any]:
    """From raw detections to the track used by `events.detect_events`: one ball per frame, person ids."""
    fps, height = float(det["fps"]), float(det["height"])
    cands = [np.asarray(b, dtype=float).reshape(-1, 5) for b in det["balls"]]
    static = mark_static(cands, fps)
    ball = select_ball(cands, static, fps, height)
    tracker = PersonTracker(max_age=int(fps))
    persons: list[list[list[float]]] = []
    for f, boxes in enumerate(det["persons"]):
        if det["cuts"][f]:
            tracker.reset()
        ids = tracker.update(f, boxes)
        persons.append([[pid, *box] for pid, box in zip(ids, boxes)])

    col = lambda k: [None if np.isnan(v) else round(float(v), 2) for v in ball[:, k]]  # noqa: E731
    return {
        "fps": det["fps"], "frames": det["frames"], "width": det["width"], "height": det["height"],
        "cx": col(0), "cy": col(1), "bw": col(2), "bh": col(3), "conf": col(4),
        "cuts": det["cuts"], "persons": persons,
        "coverage": {
            "frames_with_any_ball": int(sum(len(c) > 0 for c in cands)),
            "frames_with_moving_ball": int(np.sum(~np.isnan(ball[:, 0]))),
            "frames": det["frames"],
            "scene_cuts": int(sum(det["cuts"])),
        },
    }
