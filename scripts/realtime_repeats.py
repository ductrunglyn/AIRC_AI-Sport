"""How much the real-time measurements change when the same videos are run again.

Each file is one pass of scripts/agonup_realtime_bench.py; only the videos present in every pass are compared. No model is
called. Accuracy uses the labels verified by a person, with the scoring of scripts/build_benchmark.py.

    python scripts/realtime_repeats.py benchmark/v1.0/runs/realtime_aws_2026-12-23{,_run2,_run3}.json
"""
from __future__ import annotations

import argparse
import statistics
from pathlib import Path

from build_benchmark import realtime_records, score
from realtime_start_options import p95

from bball_bench.annotation.core import load_verified
from bball_bench.config import MANIFEST_PATH
from bball_bench.jsonio import read_json


def spread(values: list[float]) -> str:
    return f"{statistics.median(values):.1f} / {p95(values):.1f} / {max(values):.1f} s"


def timing(runs: list[dict]) -> dict:
    paused = [r["play"]["paused_seconds"] for r in runs]
    return {"videos": len(runs), "start": spread([r["play"]["start"] for r in runs]),
            "with_pauses": spread([r["play"]["start"] + r["play"]["paused_seconds"] for r in runs]),
            "finished": spread([r["wall"] for r in runs]),
            "paused": sum(p > 0 for p in paused), "paused_over_2s": sum(p > 2 for p in paused), "longest_pause": max(paused),
            "cost": statistics.mean(r["cost_shots"] + r["cost_modules"] for r in runs), "failed": sum(bool(r["errors"]) for r in runs)}


def between_passes(passes: list[dict[str, dict]]) -> tuple[float, float]:
    """Median and largest difference between the passes in the start delay of the same video."""
    d = [max(s) - min(s) for s in ([p[k]["play"]["start"] for p in passes] for k in passes[0])]
    return statistics.median(d), max(d)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path, nargs="+")
    a = ap.parse_args()
    data = [read_json(p) for p in a.run]
    common = set.intersection(*(set(d) for d in data))
    passes = [{k: d[k] for k in sorted(common)} for d in data]

    manifest = read_json(MANIFEST_PATH)
    ids = {k.lower(): v["video_id"] for v in manifest["videos"]
           for k in (v["video_id"], Path(v["relative_path"]).stem, Path(v["source_filename"]).stem)}
    verified = load_verified(manifest=manifest)[0]
    print("| Pass | Videos | Start delay, median / p95 / max | With the pauses | Finished | Paused (over 2 s, longest) | Cost per video "
          "| F1 | Made/missed | Shooter |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for path, one in [*zip(a.run, passes), (None, None)]:
        t = timing(list(one.values()) if one else [r for p in passes for r in p.values()])
        if one:
            preds = realtime_records(path, manifest, ids)[0]
            s = score(verified, preds, {ids[Path(k).stem.lower()] for k in one})
            accuracy = f"{s['f1']:.3f} | {s['made_missed']:.0%} | {s['shooter']:.0%}"
        else:
            accuracy = "– | – | –"
        print(f"| {path.stem if one else 'all'} | {t['videos']} | {t['start']} | {t['with_pauses']} | {t['finished']} "
              f"| {t['paused']} ({t['paused_over_2s']}, {t['longest_pause']:.1f} s) | ${t['cost']:.4f} | {accuracy} |")
        if t["failed"]:
            print(f"WARNING: {t['failed']} videos with errors")
    if len(passes) > 1:
        m, top = between_passes(passes)
        print(f"\nSame video, start delay between passes: {m:.1f} s apart in the median, at most {top:.1f} s")


if __name__ == "__main__":
    main()
