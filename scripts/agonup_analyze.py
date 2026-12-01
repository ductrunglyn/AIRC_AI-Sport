#!/usr/bin/env python3
"""Run the four AgonUp modules on local video files (no database), and print what would be stored.

Paid API calls (gpt-6-luna, about $0.003-0.01 per video); answers are cached in agonup_results/cache/, so running
the same file again is free. Results go to agonup_results/<video_id>/modules.json.

  python scripts/agonup_analyze.py videos/v24044gl0000ctcr7kfog65sa9b0c0n0.MP4
  python scripts/agonup_analyze.py videos/*.MP4 --workers 6
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import _bootstrap  # noqa: F401

from bball_bench.agonup.analyzer import AnalyzerConfig, ModuleAnalyzer
from bball_bench.analyze import AnalysisError
from bball_bench.config import PROJECT_ROOT
from bball_bench.jsonio import write_json_atomic
from bball_bench.logging_setup import setup_logging

OUT = PROJECT_ROOT / "agonup_results"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("videos", nargs="+", type=Path)
    ap.add_argument("--workers", type=int, default=4, help="parallel requests per video")
    ap.add_argument("--model", default="gpt-6-luna")
    args = ap.parse_args()
    setup_logging("WARNING")

    analyzer = ModuleAnalyzer(AnalyzerConfig(workers=args.workers, model=args.model))
    failed = 0
    for path in args.videos:
        try:
            res = analyzer.analyze(path)
        except AnalysisError as e:
            print(f"{path.name}: not analyzable ({e.code}: {e})")
            failed += 1
            continue
        write_json_atomic(OUT / res["video"]["video_id"] / "modules.json", res)
        u = res["usage"]
        print(f"{path.name}  ({res['video']['duration_seconds']:.0f} s, {u['requests']} requests, "
              f"{u['cached_requests']} cached, ${u['cost_usd']:.4f}, {u['wall_seconds']:.0f} s)")
        for m, r in res["modules"].items():
            print(f"  {m:16s} {json.dumps(r['attributes'], ensure_ascii=False)}  conf {json.dumps(r['confidence'])}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
