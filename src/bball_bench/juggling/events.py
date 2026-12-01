"""From a per-frame ball position to juggling events.

Image y grows downwards, so the moment a falling ball is struck and starts rising is a local MAXIMUM of the ball's
y. Every such reversal is either a touch (foot, knee, head...) or a ground bounce; the two are told apart by
comparing the bottom of the ball with the feet line of the nearest person. Streaks are runs of touches that end at a
ground contact, an explicit end mark, a scene cut, or a long pause without touches.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Sequence

import numpy as np

TOUCH, GROUND, END = "touch", "ground", "end"


@dataclass(frozen=True)
class Params:
    max_interp_gap_s: float = 0.15  # detector misses shorter than this are filled by linear interpolation
    peak_window_s: float = 0.4  # how far before/after a reversal the ball must have fallen/risen
    min_amp_ball: float = 0.6  # ... by at least this many ball diameters
    min_amp_frac: float = 0.01  # ... and at least this fraction of the frame height
    min_sep_s: float = 0.15  # two reversals closer than this are one event
    ground_tol_ball: float = 0.5  # ball bottom within this many diameters of the feet line can be ground...
    ground_rebound_max: float = 0.45  # ...and is ground only if it rises back less than this share of its fall
    # (a football on grass regains about 0.3-0.45; a low toe touch on a tennis ball regained 0.53 in d4afq9)
    rebound_window_s: float = 1.0  # how far before/after a reversal to look for the apexes
    flight_slack: float = 0.5  # a fall/rise faster than this share of free-fall time is detector jitter, not flight
    person_height_m: float = 1.7  # image scale from the nearest person's box height...
    ball_diameter_m: float = 0.22  # ...or, with nobody visible, from the ball size (football)
    streak_gap_s: float = 1.5  # no touch for this long ends a streak

    def to_dict(self) -> dict[str, float]:
        return asdict(self)


def fill_gaps(y: np.ndarray, max_gap: int) -> np.ndarray:
    """Linearly interpolates NaN runs of at most `max_gap` samples that have a valid sample on both sides."""
    y = np.asarray(y, dtype=float).copy()
    n = len(y)
    i = 0
    while i < n:
        if not np.isnan(y[i]):
            i += 1
            continue
        j = i
        while j < n and np.isnan(y[j]):
            j += 1
        if 0 < i and j < n and (j - i) <= max_gap:
            y[i:j] = np.interp(np.arange(i, j), [i - 1, j], [y[i - 1], y[j]])
        i = j
    return y


def valid_runs(valid: np.ndarray, cuts: np.ndarray | None = None) -> list[tuple[int, int]]:
    """Continuous [start, end) ranges of valid samples; a scene cut at frame i starts a new range at i."""
    valid = np.asarray(valid, dtype=bool)
    cut = np.zeros(len(valid), dtype=bool) if cuts is None else np.asarray(cuts, dtype=bool)
    out: list[tuple[int, int]] = []
    start = None
    for i, ok in enumerate(valid):
        if start is not None and (not ok or cut[i]):
            out.append((start, i))
            start = None
        if ok and start is None:
            start = i
    if start is not None:
        out.append((start, len(valid)))
    return out


def _smooth(seg: np.ndarray) -> np.ndarray:
    if len(seg) < 3:
        return seg
    padded = np.concatenate([seg[:1], seg, seg[-1:]])
    return (padded[:-2] + padded[1:-1] + padded[2:]) / 3.0


def find_reversals(cy: np.ndarray, fps: float, ball_px: float, frame_h: float, p: Params,
                   cuts: np.ndarray | None = None) -> list[int]:
    """Frames where the ball stops falling and starts rising (local maxima of image y with enough travel)."""
    k = max(2, int(round(p.peak_window_s * fps)))
    amp = max(p.min_amp_ball * ball_px, p.min_amp_frac * frame_h)
    found: list[int] = []
    for s, e in valid_runs(~np.isnan(cy), cuts):
        seg = _smooth(np.asarray(cy[s:e], dtype=float))
        for i in range(1, len(seg) - 1):
            if not (seg[i] >= seg[i - 1] and seg[i] > seg[i + 1]):
                continue
            fell = seg[i] - np.min(seg[max(0, i - k): i + 1])
            rose = seg[i] - np.min(seg[i: i + k + 1])
            if fell >= amp and rose >= amp:
                found.append(s + i)
    min_sep = max(1, int(round(p.min_sep_s * fps)))
    merged: list[int] = []
    for f in found:
        if merged and f - merged[-1] < min_sep:
            if cy[f] > cy[merged[-1]]:
                merged[-1] = f
            continue
        merged.append(f)
    return merged


def box_distance(px: float, py: float, box: Sequence[float]) -> float:
    """Distance from a point to an axis-aligned box (0 inside)."""
    x1, y1, x2, y2 = box[:4]
    dx = max(x1 - px, 0.0, px - x2)
    dy = max(y1 - py, 0.0, py - y2)
    return float(np.hypot(dx, dy))


def nearest_person(px: float, py: float, persons: Sequence[tuple[int, Sequence[float]]]) -> tuple[int, Sequence[float]] | None:
    """(track id, box) of the person closest to the point, or None when nobody is visible."""
    best = None
    for pid, box in persons:
        d = box_distance(px, py, box)
        if best is None or d < best[0]:
            best = (d, pid, box)
    return None if best is None else (best[1], best[2])


def rebound_ratio(cy: np.ndarray, f: int, prev_f: int | None, next_f: int | None, window: int) -> float | None:
    """Height regained after the reversal at f divided by the height fallen before it (apex to apex).

    A ball dropped on the ground loses height on each bounce (about 0.3-0.6 of the fall); a struck ball keeps
    or gains height. None when the track does not cover the previous apex.
    """
    lo = max(0, f - window) if prev_f is None else max(prev_f, f - window)
    hi = min(len(cy), f + window + 1) if next_f is None else min(next_f + 1, f + window + 1)
    before, after = cy[lo: f + 1], cy[f:hi]
    if np.all(np.isnan(before)) or np.all(np.isnan(after)):
        return None
    fell = cy[f] - np.nanmin(before)
    rose = cy[f] - np.nanmin(after)
    return None if fell <= 0 else float(rose / fell)


def is_physical(cy: np.ndarray, f: int, prev_f: int | None, next_f: int | None, window: int, fps: float,
                g_px: float, slack: float) -> bool:
    """True when the fall into f and the rise out of it take at least `slack` of the free-fall time for their height.

    A ball in flight needs about sqrt(2h/g) to fall h; a box that jumps between the ball and a shoe can 'fall'
    the same height in two frames. Missing apexes (track gaps) are not held against the reversal.
    """
    lo = max(0, f - window) if prev_f is None else max(prev_f, f - window)
    hi = min(len(cy), f + window + 1) if next_f is None else min(next_f + 1, f + window + 1)
    for part, apex_side in ((cy[lo: f + 1], "before"), (cy[f:hi], "after")):
        if np.all(np.isnan(part)):
            continue
        a = int(np.nanargmin(part))
        height = cy[f] - part[a]
        frames = (len(part) - 1 - a) if apex_side == "before" else a
        if height > 0 and frames / fps < slack * np.sqrt(2 * height / g_px):
            return False
    return True


def is_ground(ball_bottom: float, feet_y: float | None, ball_px: float, rebound: float | None, p: Params) -> bool:
    """Ground contact = the ball is down at the feet line AND it bounces back clearly lower than it fell.

    Position alone is not enough: a ball between the camera and the player looks lower than the feet in the image
    even when it is struck by the foot.
    """
    near_ground = feet_y is not None and ball_bottom >= feet_y - p.ground_tol_ball * ball_px
    return near_ground and rebound is not None and rebound < p.ground_rebound_max


class PersonTracker:
    """Greedy tracker: keeps a stable id for each person box between frames; `reset()` at scene cuts.

    Boxes are matched by overlap first; a box left over is matched to a free track whose centre is within
    `center_frac` of the track's box height (a juggler's box changes shape quickly as the legs move).
    """

    def __init__(self, iou_min: float = 0.15, max_age: int = 30, center_frac: float = 0.35):
        self.iou_min, self.max_age, self.center_frac = iou_min, max_age, center_frac
        self.tracks: dict[int, tuple[np.ndarray, int]] = {}
        self.next_id = 1

    @staticmethod
    def iou(a: np.ndarray, b: np.ndarray) -> float:
        ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
        inter = ix * iy
        union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
        return inter / union if union > 0 else 0.0

    def reset(self) -> None:
        self.tracks.clear()

    def update(self, frame: int, boxes: Sequence[Sequence[float]]) -> list[int]:
        boxes = [np.asarray(b[:4], dtype=float) for b in boxes]
        pairs = sorted(((self.iou(t, b), tid, bi) for tid, (t, _) in self.tracks.items() for bi, b in enumerate(boxes)),
                       reverse=True)
        ids: list[int | None] = [None] * len(boxes)
        used: set[int] = set()
        for score, tid, bi in pairs:
            if score < self.iou_min:
                break
            if tid in used or ids[bi] is not None:
                continue
            ids[bi] = tid
            used.add(tid)
        center = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)  # noqa: E731
        for bi, b in enumerate(boxes):
            if ids[bi] is not None:
                continue
            best = None
            for tid, (t, _) in self.tracks.items():
                if tid in used:
                    continue
                d = float(np.hypot(*np.subtract(center(t), center(b))))
                if d <= self.center_frac * (t[3] - t[1]) and (best is None or d < best[0]):
                    best = (d, tid)
            if best is not None:
                ids[bi] = best[1]
                used.add(best[1])
        for bi, b in enumerate(boxes):
            if ids[bi] is None:
                ids[bi] = self.next_id
                self.next_id += 1
            self.tracks[ids[bi]] = (b, frame)
        self.tracks = {tid: v for tid, v in self.tracks.items() if frame - v[1] <= self.max_age}
        return [int(i) for i in ids]


def build_streaks(events: Sequence[dict[str, Any]], streak_gap_s: float) -> list[dict[str, Any]]:
    """Groups time-ordered events into streaks of touches.

    A streak ends at a ground contact, an explicit end mark, or a pause longer than `streak_gap_s`; the last one
    ends with the video. Works the same for model output and for human labels, so both are scored alike.
    """
    streaks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None

    def close(reason: str) -> None:
        nonlocal cur
        if cur is not None:
            cur["ended_by"] = reason
            cur["seconds"] = round(cur["end"] - cur["start"], 3)
            streaks.append(cur)
            cur = None

    for ev in sorted(events, key=lambda e: e["t"]):
        if ev["type"] == TOUCH:
            if cur is not None and ev["t"] - cur["end"] > streak_gap_s:
                close("pause")
            if cur is None:
                cur = {"start": ev["t"], "end": ev["t"], "touches": 0, "people": []}
            cur["end"] = ev["t"]
            cur["touches"] += 1
            cur["people"].append(ev.get("person"))
        else:
            close(ev["type"])
    close("video_end")
    return streaks


def person_stats(events: Sequence[dict[str, Any]], streaks: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per person: total touches (the running score) and the longest run of their own consecutive touches."""
    totals: dict[Any, int] = {}
    longest: dict[Any, int] = {}
    for ev in events:
        if ev["type"] == TOUCH:
            totals[ev.get("person")] = totals.get(ev.get("person"), 0) + 1
    for st in streaks:
        run_person, run = None, 0
        for person in st["people"]:
            run = run + 1 if person == run_person else 1
            run_person = person
            longest[person] = max(longest.get(person, 0), run)
    return [{"person": p, "touches": totals[p], "score_total": totals[p], "longest_streak": longest.get(p, 0)}
            for p in sorted(totals, key=lambda x: (x is None, str(x)))]


def summarize(events: Sequence[dict[str, Any]], streak_gap_s: float) -> dict[str, Any]:
    streaks = build_streaks(events, streak_gap_s)
    return {
        "total_touches": sum(1 for e in events if e["type"] == TOUCH),
        "ground_contacts": sum(1 for e in events if e["type"] == GROUND),
        "longest_streak": max((s["touches"] for s in streaks), default=0),
        "longest_streak_seconds": max((s["seconds"] for s in streaks), default=0.0),
        "people": person_stats(events, streaks),
        "streaks": streaks,
    }


def detect_events(track: dict[str, Any], p: Params) -> list[dict[str, Any]]:
    """Touch / ground events from a ball track.

    `track` holds fps, height, per-frame lists `cx`, `cy`, `bw`, `bh` (None when no ball), `cuts` (bool) and
    `persons` (per frame, a list of [track_id, x1, y1, x2, y2]).
    """
    fps, frame_h = float(track["fps"]), float(track["height"])
    as_arr = lambda key: np.array([np.nan if v is None else v for v in track[key]], dtype=float)  # noqa: E731
    cx, cy, bw, bh = (as_arr(k) for k in ("cx", "cy", "bw", "bh"))
    cuts = np.asarray(track["cuts"], dtype=bool)
    gap = int(round(p.max_interp_gap_s * fps))
    cx, cy, bw, bh = (fill_gaps(a, gap) for a in (cx, cy, bw, bh))
    sizes = np.fmax(bw, bh)  # NaN only where both are missing, without the all-NaN warning of nanmax
    ball_px = float(np.nanmedian(sizes)) if np.any(~np.isnan(sizes)) else 20.0

    events: list[dict[str, Any]] = []
    n = len(cy)

    def near_person(f: int):
        # The person detector can miss the exact frame; borrow the closest frame within 5 frames.
        for off in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5):
            g = f + off
            if 0 <= g < n and track["persons"][g]:
                return nearest_person(cx[f], cy[f], [(int(r[0]), r[1:5]) for r in track["persons"][g]])
        return None

    def gravity_px(f: int) -> float:
        near = near_person(f)
        if near is not None:
            px_per_m = (near[1][3] - near[1][1]) / p.person_height_m
        else:
            px_per_m = (sizes[f] if not np.isnan(sizes[f]) else ball_px) / p.ball_diameter_m
        return 9.81 * max(px_per_m, 1.0)

    window = int(round(p.rebound_window_s * fps))
    candidates = find_reversals(cy, fps, ball_px, frame_h, p, cuts)
    reversals = [f for i, f in enumerate(candidates)
                 if is_physical(cy, f, candidates[i - 1] if i > 0 else None,
                                candidates[i + 1] if i + 1 < len(candidates) else None,
                                window, fps, gravity_px(f), p.flight_slack)]
    for idx, f in enumerate(reversals):
        prev_f = reversals[idx - 1] if idx > 0 else None
        next_f = reversals[idx + 1] if idx + 1 < len(reversals) else None
        rebound = rebound_ratio(cy, f, prev_f, next_f, window)
        near = near_person(f)
        size = sizes[f] if not np.isnan(sizes[f]) else ball_px
        feet = None if near is None else float(near[1][3])
        # At 30 fps the sampled lowest point can sit up to one frame of travel above the real contact.
        step = np.nanmax([abs(cy[f] - cy[g]) for g in (f - 1, f + 1) if 0 <= g < n] or [0.0])
        step = 0.0 if np.isnan(step) else float(step)
        kind = GROUND if is_ground(cy[f] + size / 2 + step, feet, size, rebound, p) else TOUCH
        ev = {"t": round(f / fps, 3), "frame": int(f), "type": kind,
              "rebound": None if rebound is None else round(rebound, 2)}
        if kind == TOUCH:
            ev["person_track"] = None if near is None else near[0]
        events.append(ev)

    # A scene cut also ends a streak, like the human "end" mark.
    for f in np.flatnonzero(cuts):
        events.append({"t": round(f / fps, 3), "frame": int(f), "type": END, "reason": "scene_cut"})
    events.sort(key=lambda e: (e["t"], e["type"] != END))

    # Person labels P1, P2... in order of first touch; tracker ids are internal.
    names: dict[int, str] = {}
    for ev in events:
        if ev["type"] == TOUCH:
            tid = ev.pop("person_track")
            if tid is None:
                ev["person"] = None
                continue
            names.setdefault(tid, f"P{len(names) + 1}")
            ev["person"] = names[tid]
    return events
