"""What a viewer would get if playback started after a fixed delay and the points appeared when they are ready.

The page as deployed waits until the analysis will stay ahead of the video, so a point is never late. This computes the
alternative from a recorded real-time run (scripts/agonup_realtime_bench.py): no model is called, accuracy and cost are
those of the run. A chunk's points count as ready when it and every chunk before it are verified, as on the page.

    python scripts/realtime_start_options.py benchmark/v1.0/runs/realtime_aws_2026-12-23*.json --only Data
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

ON_TIME = 1.5       # s after the release: about when the ball reaches the rim


def ready_at(frontier: list, second: float) -> float | None:
    """Wall second at which the analysis had passed `second` of the video."""
    return next((wall for wall, reached, *_ in frontier if reached >= second), None)


def p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def option(runs: list[dict], delay: float) -> dict:
    late, unfinished = [], []
    for r in runs:
        for shot in r["shots"]:
            ready = ready_at(r["frontier"], shot["t"])
            if ready is None:
                raise SystemExit(f"an attempt at {shot['t']} s was never verified in this run")
            late.append(max(0.0, ready - (delay + shot["t"])))
        complete = ready_at(r["frontier"], r["duration"] - 0.05)
        unfinished.append(max(0.0, (complete if complete is not None else r["wall"]) - (delay + r["duration"])))
    return {"delay": delay, "attempts": len(late), "on_time": sum(x <= ON_TIME for x in late) / len(late),
            "late_median": statistics.median(late), "late_p95": p95(late), "late_max": max(late),
            "videos": len(runs), "videos_ending_first": sum(x > ON_TIME for x in unfinished), "wait_at_end_max": max(unfinished)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path, nargs="+", help="one or more passes")
    ap.add_argument("--only", help="only the videos in this folder of videos/ (Data = the client's clips)")
    ap.add_argument("--delays", type=float, nargs="+", default=[5, 10, 15, 20, 25])
    a = ap.parse_args()
    folder = Path(__file__).resolve().parents[1] / "videos" / (a.only or "")
    runs = [r for path in a.run for k, r in json.loads(path.read_text()).items()
            if r["frontier"] and (not a.only or (folder / k).exists())]
    if not runs:
        raise SystemExit("no analysed video in this run")
    print(f"{len(runs)} videos in {len(a.run)} pass(es), {sum(len(r['shots']) for r in runs)} attempts")
    print("| Start after | Points on time | Late by, median / p95 / max | Videos that end before all points |")
    print("|---|---|---|---|")
    for d in a.delays:
        o = option(runs, d)
        print(f"| {d:g} s | {o['on_time']:.0%} | {o['late_median']:.0f} / {o['late_p95']:.0f} / {o['late_max']:.0f} s "
              f"| {o['videos_ending_first']} of {o['videos']}, up to {o['wait_at_end_max']:.0f} s |")


if __name__ == "__main__":
    main()
