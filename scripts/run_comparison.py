#!/usr/bin/env python3
"""Run several provider:model configs on the SAME videos and SAME frames, then build the comparison report.

Example:
  python scripts/run_comparison.py --models openai:gpt-5-mini gemini:gemini-2.5-flash-lite --dry-run
  python scripts/run_comparison.py --models openai:gpt-5-mini gemini:gemini-2.5-flash-lite --videos <id>

All configs share one sampling config (interval / max frames / max side), so frame-based modes send
byte-identical frames to every model. Keys for every provider are checked before any request is made.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import _bootstrap  # noqa: F401
from bball_bench.annotation.core import load_verified
from bball_bench.config import MANIFEST_PATH, BenchmarkSettings
from bball_bench.jsonio import read_json
from bball_bench.llm.providers import validate_config
from bball_bench.llm.runner import MODES, RunOptions, replace_settings, run_benchmark
from bball_bench.logging_setup import setup_logging


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", required=True, help="provider:model pairs")
    ap.add_argument("--mode", choices=MODES, default="sampled_frames")
    ap.add_argument("--dry-run", action="store_true", help="plans only; no API calls")
    ap.add_argument("--videos", nargs="*", help="video_ids (default: all non-duplicate videos)")
    ap.add_argument("--verified-only", action="store_true")
    ap.add_argument("--max-frames", type=int)
    ap.add_argument("--interval", type=float)
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--repeat", type=int, default=0, help="repeat index (>0) for an independent re-run of the same config")
    ap.add_argument("--yes", action="store_true", help="skip the combined confirmation")
    args = ap.parse_args()
    setup_logging("WARNING")

    base = replace_settings(BenchmarkSettings.from_env(), max_frames=args.max_frames, frame_interval_seconds=args.interval)
    configs = []
    for spec in args.models:
        if ":" not in spec:
            print(f"bad --models entry {spec!r}; expected provider:model")
            return 2
        prov, model = spec.split(":", 1)
        configs.append(replace_settings(base, provider=prov.strip().lower(), model=model.strip()))

    problems = {f"{s.provider}:{s.model}": validate_config(s, require_key=not args.dry_run) for s in configs}
    problems = {k: v for k, v in problems.items() if v}
    if problems:
        for k, v in problems.items():
            print(f"{k}: {'; '.join(v)}")
        if not args.dry_run:
            print("Fix the configuration above; nothing was sent.")
            return 2

    manifest = read_json(MANIFEST_PATH)
    verified, _ = load_verified(manifest=manifest)
    videos = [v for v in manifest["videos"] if not v.get("duplicate_of") and v.get("readable", True)]
    if args.videos:
        videos = [v for v in videos if v["video_id"] in set(args.videos)]
    if args.verified_only:
        videos = [v for v in videos if v["video_id"] in verified]
    if not videos:
        print("no videos selected")
        return 1
    if not verified:
        print("NOTE: no verified ground truth yet -> the report compares predictions, cost and agreement, not accuracy.")

    plans = [run_benchmark(videos, s, RunOptions(mode=args.mode, dry_run=True, fallback_to_frames=True),
                           verified_ids=set(verified)) for s in configs]
    keys = {json.dumps(p["sampling"], sort_keys=True) for p in plans}
    print(f"\n{len(videos)} videos, mode={args.mode}; identical sampling for all models: {len(keys) == 1}")
    print(f"{'provider:model':45s} {'mode':15s} {'frames':>7s} {'~cost (heuristic)':>18s}  uploads")
    for p in plans:
        c = p["heuristic_total_cost_usd"]
        print(f"{p['provider'] + ':' + p['model']:45s} {p['mode']:15s} {p['total_submitted_frames']:7d} "
              f"{'n/a' if c is None else f'${c:.4f}':>18s}  {p['uploads']}")
    total = [p["heuristic_total_cost_usd"] for p in plans]
    if all(t is not None for t in total):
        print(f"{'TOTAL':45s} {'':15s} {'':7s} {f'${sum(total):.4f}':>18s}")
    if args.dry_run:
        print("\nDRY RUN - no API requests were made.")
        return 0

    if not args.yes:
        if not sys.stdin.isatty():
            print("stdin is not a TTY; re-run with --yes to confirm")
            return 1
        if input("\nThis sends the data above to each provider and is billed. Type 'yes' to proceed: ").strip().lower() != "yes":
            print("cancelled; nothing was sent")
            return 1

    for s in configs:
        print(f"\n=== {s.provider}:{s.model} ===")
        out = run_benchmark(videos, s, RunOptions(mode=args.mode, dry_run=False, use_cache=not args.no_cache, repeat=args.repeat,
                                                  fallback_to_frames=True), verified_ids=set(verified))
        print(out.get("summary"))

    script = Path(__file__).with_name("generate_report.py")
    return subprocess.call([sys.executable, str(script), "--models", *[f"{s.provider}:{s.model}" for s in configs]])


if __name__ == "__main__":
    sys.exit(main())
