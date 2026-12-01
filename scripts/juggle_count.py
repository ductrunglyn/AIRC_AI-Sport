#!/usr/bin/env python3
"""Count juggling touches with a pretrained ball/person detector (no API call, no training).

For each video: detect the ball and people on every frame (cached in juggle_results/<video_id>/track.json), turn
the ball's path into touch / ground events, group them into streaks and score each person (total touches = the
running score; longest streak). Output is model prediction, not ground truth.

  python scripts/juggle_count.py                         # the 4 soccer juggling videos of the ground truth
  python scripts/juggle_count.py videos/<file>.MP4 --overlay
  python scripts/juggle_count.py --redetect              # ignore the cached detections

Needs `ultralytics` (env Soccer has it) and COCO weights, by default weights/yolo11m.pt.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import _bootstrap  # noqa: F401
import cv2

from bball_bench.config import ANNOTATIONS_DIR, MANIFEST_PATH, PROJECT_ROOT
from bball_bench.jsonio import read_json, sha256_file, write_json_atomic
from bball_bench.juggling.events import GROUND, TOUCH, Params, detect_events, summarize

OUT = PROJECT_ROOT / "juggle_results"
DEFAULT_WEIGHTS = PROJECT_ROOT / "weights" / "yolo11m.pt"
SCHEMA_VERSION = "juggling-result-1.0"


def juggling_video_ids() -> list[str]:
    """Videos labelled as soccer skill challenges (juggling) in the verified ground truth."""
    ids = []
    for f in sorted(ANNOTATIONS_DIR.glob("*.json")):
        a = read_json(f)
        if a.get("sport") == "soccer" and a.get("context") == "skill_challenge":
            ids.append(a["video_id"])
    return ids


def resolve(arg: str) -> Path:
    p = Path(arg)
    if p.exists():
        return p
    for v in read_json(MANIFEST_PATH)["videos"]:
        if arg in (v["video_id"], Path(v["source_filename"]).stem) or v["video_id"].endswith(arg):
            return PROJECT_ROOT / v["relative_path"]
    raise SystemExit(f"Video not found: {arg}")


def plot(track: dict, events: list[dict], out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fps = track["fps"]
    t = [i / fps for i in range(track["frames"])]
    y = [None if v is None else track["height"] - v for v in track["cy"]]  # flip: up is up
    fig, ax = plt.subplots(figsize=(16, 4))
    ax.plot(t, y, lw=0.8, color="#3b6ea5")
    for e in events:
        if e["type"] == TOUCH:
            ax.axvline(e["t"], color="#1f9d55", lw=1.0)
        elif e["type"] == GROUND:
            ax.axvline(e["t"], color="#d1495b", lw=1.2)
        else:
            ax.axvline(e["t"], color="#888888", lw=1.0, ls="--")
    ax.set_xlabel("seconds")
    ax.set_ylabel("ball height (px)")
    ax.set_title(f"{out.parent.name}: touches (green), ground (red), cut/end (grey)")
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)


def overlay(video: Path, track: dict, events: list[dict], out: Path) -> None:
    """Annotated copy for checking by eye: ball box, live touch counters per person, events."""
    cap = cv2.VideoCapture(str(video))
    fps = track["fps"]
    writer = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (track["width"], track["height"]))
    by_frame: dict[int, list[dict]] = {}
    for e in events:
        by_frame.setdefault(e["frame"], []).append(e)
    counts: dict[str, int] = {}
    flash, flash_text = 0, ""
    f = 0
    while True:
        ok, img = cap.read()
        if not ok or f >= track["frames"]:
            break
        for e in by_frame.get(f, []):
            if e["type"] == TOUCH:
                key = e.get("person") or "?"
                counts[key] = counts.get(key, 0) + 1
                flash_text = f"+1 {key}"
            else:
                flash_text = "GROUND" if e["type"] == GROUND else "END"
            flash = int(fps * 0.4)
        if track["cx"][f] is not None:
            cx, cy, w, h = track["cx"][f], track["cy"][f], track["bw"][f], track["bh"][f]
            cv2.rectangle(img, (int(cx - w / 2), int(cy - h / 2)), (int(cx + w / 2), int(cy + h / 2)), (0, 255, 255), 2)
        y = 40
        for person, n in sorted(counts.items()):
            cv2.putText(img, f"{person}: {n}", (12, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 5)
            cv2.putText(img, f"{person}: {n}", (12, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
            y += 36
        if flash > 0:
            cv2.putText(img, flash_text, (12, track["height"] - 30), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 200, 255), 3)
            flash -= 1
        writer.write(img)
        f += 1
    cap.release()
    writer.release()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("videos", nargs="*", help="video paths or ids (default: the juggling videos of the ground truth)")
    ap.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS)
    ap.add_argument("--imgsz", type=int, default=1024)
    ap.add_argument("--conf", type=float, default=0.1)
    ap.add_argument("--redetect", action="store_true", help="run the detector again even if track.json exists")
    ap.add_argument("--overlay", action="store_true", help="also write an annotated overlay.mp4")
    args = ap.parse_args()

    ids = args.videos or juggling_video_ids()
    if not ids:
        print("No videos given and no juggling videos found in the ground truth.", file=sys.stderr)
        return 2
    params = Params()
    for arg in ids:
        video = resolve(arg)
        video_id = video.stem
        out_dir = OUT / video_id
        out_dir.mkdir(parents=True, exist_ok=True)
        det_path = out_dir / "detections.json"
        sha = sha256_file(video)

        cached = read_json(det_path) if det_path.exists() and not args.redetect else None
        if cached and cached.get("source_sha256") == sha and cached["detector"]["imgsz"] == args.imgsz \
                and cached["detector"]["conf"] == args.conf and cached["detector"]["weights"] == args.weights.name:
            det = cached
        else:
            if not args.weights.exists():
                raise SystemExit(f"Weights not found: {args.weights} (copy a COCO-pretrained yolo11 .pt there)")
            from bball_bench.juggling.tracking import detect_video

            print(f"{video_id}: detecting...", flush=True)
            det = detect_video(video, args.weights, imgsz=args.imgsz, conf=args.conf,
                               progress=lambda i, n: print(f"  {i}/{n} frames", end="\r", flush=True))
            det["source_sha256"] = sha
            write_json_atomic(det_path, det)

        from bball_bench.juggling.tracking import build_track

        track = build_track(det)
        track["detector"], track["timing"] = det["detector"], det["timing"]
        write_json_atomic(out_dir / "track.json", track)
        events = detect_events(track, params)
        summary = summarize(events, params.streak_gap_s)
        result = {
            "schema_version": SCHEMA_VERSION,
            "status": "ok",
            "analyzed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "video": {"video_id": video_id, "source_filename": video.name, "source_sha256": sha,
                      "fps": track["fps"], "frames": track["frames"],
                      "duration_seconds": round(track["frames"] / track["fps"], 3)},
            "pipeline": {"method": "pretrained detector + ball path (no API, no training)",
                         "detector": track["detector"], "params": params.to_dict()},
            "performance": {k: summary[k] for k in ("total_touches", "ground_contacts", "longest_streak",
                                                    "longest_streak_seconds", "people")},
            "streaks": summary["streaks"],
            "events": events,
            "coverage": track["coverage"],
            "timing": track["timing"],
            "caveats": "Model output, not ground truth. Person labels P1, P2... are per video only.",
        }
        write_json_atomic(out_dir / "result.json", result)
        plot(track, events, out_dir / "ball_path.png")
        if args.overlay:
            overlay(video, track, events, out_dir / "overlay.mp4")

        perf, cov, tim = result["performance"], track["coverage"], track["timing"]
        people = ", ".join(f"{p['person']}={p['touches']} (dài nhất {p['longest_streak']})" for p in perf["people"])
        print(f"{video_id}: {perf['total_touches']} chạm, {perf['ground_contacts']} lần rơi, chuỗi dài nhất "
              f"{perf['longest_streak']} ({perf['longest_streak_seconds']} s) | {people or 'không có'} | "
              f"bóng {cov['frames_with_moving_ball']}/{cov['frames']} khung, cắt cảnh {cov['scene_cuts']} | "
              f"tốc độ ×{tim['speed_x']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
