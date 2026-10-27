#!/usr/bin/env python3
"""Analyze a basketball/soccer video with the final pipeline and print a readable result.

  python scripts/analyze_video.py path/to/video.mp4                 # asks before sending anything
  python scripts/analyze_video.py path/to/video.mp4 --dry-run       # frames + cost estimate, no API call
  python scripts/analyze_video.py path/to/video.mp4 --yes --no-verify --no-link   # cheapest (detection only)

Sends JPEG frames of the video to the configured provider (default OpenAI gpt-6-luna; keys from .env).
Output: analysis_results/<video>/result.json (+ request/usage logs). Re-running the same file reuses cached answers.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import _bootstrap  # noqa: F401
from bball_bench.analyze import AnalysisError, AnalysisLimits, analyze_video, check_input
from bball_bench.config import PROJECT_ROOT, BenchmarkSettings
from bball_bench.llm.providers import validate_config
from bball_bench.llm.runner import replace_settings
from bball_bench.logging_setup import setup_logging


def fmt_t(x: float | None) -> str:
    return "   –   " if x is None else f"{x:7.2f}s"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--provider", default="openai")
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--interval", type=float, default=0.5, help="stage-1 seconds between frames (default 0.5)")
    ap.add_argument("--no-verify", action="store_true", help="skip stage 2 (cheaper, less accurate made/missed)")
    ap.add_argument("--no-link", action="store_true", help="skip stage 3 (shooter ids not linked across segments)")
    ap.add_argument("--out", type=Path, help="output dir (default analysis_results/<video>)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    ap.add_argument("--max-duration", type=float, help="reject videos longer than this many seconds (default 600)")
    ap.add_argument("--json", action="store_true", help="print the result (or error) as JSON instead of a table")
    args = ap.parse_args()
    setup_logging("WARNING")

    limits = AnalysisLimits.from_env()
    if args.max_duration:
        limits = replace(limits, max_duration_seconds=args.max_duration)

    def fail(e: AnalysisError) -> int:
        print(json.dumps({"status": "error", "error": e.to_json()}, ensure_ascii=False) if args.json
              else f"error [{e.code}]: {e}")
        return 2 if e.category == "input" or e.category == "config" else 3

    try:
        entry = check_input(args.video, limits)
    except AnalysisError as e:
        return fail(e)
    settings = replace_settings(BenchmarkSettings.from_env(), provider=args.provider, model=args.model)
    settings = replace_settings(settings, request_timeout_seconds=max(settings.request_timeout_seconds, 300.0))
    out_dir = args.out or PROJECT_ROOT / "analysis_results" / entry["video_id"]
    if not args.dry_run:
        problems = validate_config(settings)
        if problems:
            print("Configuration error: " + "; ".join(problems))
            return 2

    def confirm(plan: dict) -> bool:
        p = plan["videos"][0]
        c = plan["heuristic_total_cost_usd"]
        print(f"{entry['source_filename']}: {entry['duration_seconds']:.1f} s -> stage 1 sends {p['submitted_frames']} frames "
              f"in {p['requests']} requests to {settings.provider}:{settings.model}"
              + (f" (~${c:.4f})" if c is not None else "")
              + ("" if args.no_verify else "; stage 2 adds ~26 frames per detected attempt (~$0.002-0.003 each)"),
              file=sys.stderr if args.json else sys.stdout)
        if args.yes:
            return True
        if not sys.stdin.isatty():
            print("stdin is not a TTY; re-run with --yes", file=sys.stderr if args.json else sys.stdout)
            return False
        return input("Type 'yes' to send the frames: ").strip().lower() == "yes"

    try:
        res = analyze_video(args.video, settings, out_dir, interval=args.interval, verify=not args.no_verify,
                            link=not args.no_link, confirm=None if args.dry_run else confirm, dry_run=args.dry_run,
                            limits=limits)
    except AnalysisError as e:
        return fail(e)
    if res.get("dry_run"):
        p = res["plan"]["videos"][0]
        print(f"DRY RUN - {entry['source_filename']}: {p['submitted_frames']} frames in {p['requests']} stage-1 requests, "
              f"heuristic stage-1 cost {res['plan']['heuristic_total_cost_usd']}; no API call made.")
        return 0
    if res.get("cancelled"):
        print("cancelled; nothing was sent")
        return 1
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    print(f"\n{res['video']['source_filename']} ({res['video']['duration_seconds']:.1f} s) – sport: {res['sport']}")
    print(f"pipeline: {res['pipeline']['model']} {res['pipeline']['prompt']} ({' -> '.join(res['pipeline']['stages'])})")
    print(f"summary: {res['summary']}\n")
    print(f"{'#':>3}  {'release':>8}  {'person':10s} {'outcome':10s} evidence")
    for a in res["attempts"]:
        print(f"{a['n']:>3}  {fmt_t(a['release_seconds'])}  {str(a['shooter_id'] or '?'):10s} {a['outcome']:10s} "
              f"{(a['evidence'] or '')[:70]}")
    if not res["attempts"]:
        print("  (no scoring attempts found)")
    print("\nscoreboard:")
    for pid, b in res["scoreboard"].items():
        print(f"  {pid:10s} made {b['made']}/{b['attempts']}  (missed {b['missed']}, uncertain {b['uncertain']})  {b['label'][:50]}")
    if res["winner"]:
        print(f"winner: {', '.join(res['winner']['people'])} with {res['winner']['made']} made")
    u = res["usage"]
    cost = u["estimated_cost_usd"]
    print(f"\nusage: {u['requests']} requests, {u['input_tokens']} in / {u['output_tokens']} out tokens, "
          f"est. cost {'n/a' if cost is None else f'${cost:.4f}'}, {u['latency_seconds']} s")
    for w in res["warnings"]:
        print(f"WARNING [{w['code']}]: {w['message']}")
    print(f"saved: {out_dir / 'result.json'}")
    print(f"note: {res['caveats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
