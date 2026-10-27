#!/usr/bin/env python3
"""Extract deterministic REVIEW frames (for human annotators) plus contact sheets and a timestamp index.

Output: frames/review/<video_id>/<config_key>/{index.json, f<frame>_t<seconds>.jpg, sheet_XX.jpg}
These frames are never sent to any API by this script.
"""

from __future__ import annotations

import argparse

import _bootstrap  # noqa: F401
from bball_bench.config import FRAMES_DIR, MANIFEST_PATH, PROJECT_ROOT
from bball_bench.jsonio import read_json
from bball_bench.logging_setup import setup_logging
from bball_bench.video.frames import SamplingConfig, extract_frames, frame_paths


def contact_sheets(fs, base, cols: int = 6, rows: int = 4) -> int:
    import cv2
    import numpy as np

    paths = frame_paths(fs, FRAMES_DIR / "review")
    per = cols * rows
    n_sheets = 0
    for s in range(0, len(paths), per):
        tiles = []
        for p, f in zip(paths[s:s + per], fs.frames[s:s + per]):
            img = cv2.imread(str(p))
            img = cv2.resize(img, (180, int(180 * img.shape[0] / img.shape[1])))
            cv2.rectangle(img, (0, 0), (img.shape[1], 22), (0, 0, 0), -1)
            cv2.putText(img, f"{f.timestamp_seconds:.2f}s #{f.frame_index}", (4, 16),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
            tiles.append(img)
        h, w = tiles[0].shape[:2]
        while len(tiles) % cols:
            tiles.append(np.zeros((h, w, 3), np.uint8))
        grid = np.vstack([np.hstack(tiles[r:r + cols]) for r in range(0, len(tiles), cols)])
        cv2.imwrite(str(base / f"sheet_{n_sheets:02d}.jpg"), grid, [cv2.IMWRITE_JPEG_QUALITY, 80])
        n_sheets += 1
    return n_sheets


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--interval", type=float, default=0.5, help="seconds between review frames (default 0.5)")
    ap.add_argument("--max-side", type=int, default=1024, help="longest side in pixels (default: native for these videos)")
    ap.add_argument("--videos", nargs="*", help="video_ids to process (default: all)")
    ap.add_argument("--no-sheets", action="store_true")
    ap.add_argument("--force", action="store_true", help="re-extract even if an index exists")
    args = ap.parse_args()
    setup_logging()
    manifest = read_json(MANIFEST_PATH)
    cfg = SamplingConfig(interval_seconds=args.interval, max_frames=100_000, max_side=args.max_side, dedup_threshold=0.0)
    for v in manifest["videos"]:
        if v.get("duplicate_of") or (args.videos and v["video_id"] not in args.videos):
            continue
        fs = extract_frames(PROJECT_ROOT / v["relative_path"], v["video_id"], FRAMES_DIR / "review",
                            v["fps"], v["total_frames"], cfg, force=args.force)
        base = FRAMES_DIR / "review" / v["video_id"] / fs.config_key
        sheets = 0 if args.no_sheets else contact_sheets(fs, base)
        print(f"{v['video_id']}: {fs.submitted_frames} frames, {sheets} contact sheets -> {base.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
