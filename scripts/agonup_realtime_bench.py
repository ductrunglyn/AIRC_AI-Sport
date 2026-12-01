#!/usr/bin/env python3
"""Measure the real-time path headless (what the demo page does), one video after another.

For each video: wall time, the start delay needed for playback that never pauses (required buffer), cost, and the
attempts found by the chunked pipeline. Paid API calls on the first run (about $0.02-0.06 per video); a video whose
chunks are already cached is replayed for free but its timing is then meaningless, so use --fresh to measure
(it deletes only this video's chunk cache).

  python scripts/agonup_realtime_bench.py --videos ctcr7k
  python scripts/agonup_realtime_bench.py --fresh            # the 9 old evaluation videos
  python scripts/agonup_realtime_bench.py --fresh --batch data15   # the client's 15 labelled Data/ videos
"""

from __future__ import annotations

import argparse
import json
import sys
import time

import _bootstrap  # noqa: F401

from bball_bench.agonup.analyzer import AnalyzerConfig, ModuleAnalyzer
from bball_bench.agonup.evalset import short_id, video_path
from bball_bench.agonup.performance import Rule
from bball_bench.agonup.realtime import Job, Runner, clear_chunk_cache
from bball_bench.config import ANNOTATIONS_DIR, GROUND_TRUTH_DIR, PROJECT_ROOT
from bball_bench.jsonio import read_json, sha256_file, write_json_atomic
from bball_bench.logging_setup import setup_logging

OUT = PROJECT_ROOT / "agonup_results" / "realtime_bench.json"
EVAL_SHORT = ["c5m6nb", "cq65de", "ch0h30", "ci5g55", "cidhbc", "co9tos", "cvg9l7", "ctcr7k", "d61mb0"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--videos", nargs="*", help="short codes (default: the 9 old evaluation videos)")
    ap.add_argument("--batch", help="all videos of this batch in ground_truth/agonup_modules/labels_draft.json")
    ap.add_argument("--parallel", type=int, default=6)
    ap.add_argument("--fresh", action="store_true", help="drop this video's chunk cache first (paid, real timing)")
    args = ap.parse_args()
    setup_logging("WARNING")

    anns = {short_id(a["video_id"]): a for a in map(read_json, ANNOTATIONS_DIR.glob("*.json"))}
    if args.batch:
        labels = read_json(GROUND_TRUTH_DIR / "agonup_modules" / "labels_draft.json")["videos"]
        args.videos = [lab["short"] for lab in labels.values() if lab.get("batch") == args.batch]
    unknown = [s for s in args.videos or [] if s not in anns]
    if unknown:
        print(f"unknown short codes: {unknown}")
        return 2
    runner = Runner(module_analyzer=ModuleAnalyzer(AnalyzerConfig(workers=4)))
    results = read_json(OUT) if OUT.exists() else {}
    for short in args.videos or EVAL_SHORT:
        a = anns[short]
        path = video_path(a["video_id"])
        if args.fresh:
            clear_chunk_cache(sha256_file(path))
        kind = "football_shooting" if a["sport"] == "soccer" else "basketball_shooting"
        job = Job(short, path, kind, [Rule("min_made", {"min": 3}), Rule("result_visible")], parallel=args.parallel)
        t0 = time.monotonic()
        runner.start(job).join()
        ev = job.events
        done = next((e for e in ev if e["type"] == "done"), {})
        chunks = [e for e in ev if e["type"] == "chunk"]
        errors = [e for e in ev if e["type"].endswith("error")]
        perf = job.state.get("performance") or {}
        first_frontier = next((e["wall"] for e in ev if e["type"] == "frontier" and e["seconds"] > 0), None)
        modules_at = next((e["wall"] for e in ev if e["type"] == "modules"), None)
        results[a["video_id"]] = {
            "short": short, "challenge_type": kind, "duration_seconds": a["duration_seconds"],
            "parallel": args.parallel, "wall_seconds": round(time.monotonic() - t0, 1),
            "required_buffer_seconds": done.get("required_buffer_seconds"),
            "first_frontier_seconds": first_frontier, "modules_ready_seconds": modules_at,
            "chunks": [{"i": c["i"], "core": c["core"], "wall": c["wall"], "attempts": c["attempts"],
                        "cached": c["cached"], "cost_usd": c["cost_usd"]} for c in chunks],
            "cost_usd": round(sum(c["cost_usd"] or 0 for c in chunks if not c["cached"]), 4),
            "all_cached": all(c["cached"] for c in chunks),
            "shots": job.state.get("shots", []),
            "performance": {k: perf.get(k) for k in ("status", "reason", "people", "uncertain_share")},
            "errors": [e.get("message") for e in errors],
        }
        r = results[a["video_id"]]
        print(f"{short}: {a['duration_seconds']:.0f} s video, {len(chunks)} chunks, done in {r['wall_seconds']} s, "
              f"buffer needed {r['required_buffer_seconds']} s, first results at {first_frontier} s, "
              f"modules at {modules_at} s, ${r['cost_usd']}{' (cached)' if r['all_cached'] else ''}, "
              f"{len(r['shots'])} attempts" + (f", errors: {r['errors']}" if errors else ""), flush=True)
        write_json_atomic(OUT, results)
    print(f"saved {OUT.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
