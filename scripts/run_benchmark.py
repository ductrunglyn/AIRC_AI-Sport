#!/usr/bin/env python3
"""Run LLM predictions on the videos (or a --dry-run that makes NO API requests).

A real run sends frames (or, for native_video, the whole video file) to the configured provider and incurs
cost. It asks for confirmation unless --yes is given. Results append to benchmark_results/{predictions,usage}.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys

import _bootstrap  # noqa: F401
from bball_bench.annotation.core import load_verified
from bball_bench.config import MANIFEST_PATH, BenchmarkSettings
from bball_bench.jsonio import read_json
from bball_bench.llm.providers import validate_config
from bball_bench.llm.runner import MODES, RunOptions, replace_settings, run_benchmark
from bball_bench.llm.types import ConfigurationError
from bball_bench.logging_setup import setup_logging


def confirm_interactive(plan: dict) -> bool:
    print("\n=== PAID API RUN ===")
    print(f"Provider/model: {plan['provider']} / {plan['model']}   mode: {plan['mode']}")
    print(f"Videos: {plan['video_count']}   submitted frames: {plan['total_submitted_frames']}")
    print(f"Data uploaded: {plan['uploads']}")
    cost = plan["heuristic_total_cost_usd"]
    print(f"Rough pre-run cost estimate (heuristic, not a quote): {'unknown' if cost is None else f'${cost:.4f}'}")
    if not sys.stdin.isatty():
        print("stdin is not a TTY; re-run with --yes to confirm")
        return False
    return input("Type 'yes' to proceed: ").strip().lower() == "yes"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=MODES, default="sampled_frames",
                    help="sampled_frames | native_video (Gemini only) | event_focused (EXPERIMENTAL)")
    ap.add_argument("--dry-run", action="store_true", help="prepare frames and a cost plan; no API calls")
    ap.add_argument("--provider", help="override LLM_PROVIDER")
    ap.add_argument("--model", help="override LLM_MODEL")
    ap.add_argument("--max-frames", type=int, help="override BENCHMARK_MAX_FRAMES")
    ap.add_argument("--interval", type=float, help="override BENCHMARK_FRAME_INTERVAL_SECONDS")
    ap.add_argument("--videos", nargs="*", help="video_ids (default: all non-duplicate videos)")
    ap.add_argument("--verified-only", action="store_true", help="only videos with verified ground truth")
    ap.add_argument("--no-cache", action="store_true", help="ignore cached responses (will re-bill)")
    ap.add_argument("--retry-on-timeout", action="store_true",
                    help="also retry requests whose outcome is unknown (may cause duplicate charges)")
    ap.add_argument("--fallback-to-frames", action="store_true",
                    help="if native_video is unsupported by the provider, use sampled_frames instead")
    ap.add_argument("--yes", action="store_true", help="skip the cost/upload confirmation")
    args = ap.parse_args()
    setup_logging()

    settings = replace_settings(BenchmarkSettings.from_env(), provider=args.provider and args.provider.lower(),
                                model=args.model, max_frames=args.max_frames, frame_interval_seconds=args.interval)
    manifest = read_json(MANIFEST_PATH)
    verified, _excluded = load_verified(manifest=manifest)
    videos = [v for v in manifest["videos"] if not v.get("duplicate_of") and v.get("readable", True)]
    if args.videos:
        videos = [v for v in videos if v["video_id"] in set(args.videos)]
    if args.verified_only:
        videos = [v for v in videos if v["video_id"] in verified]
    if not videos:
        print("no videos selected")
        return 1

    problems = validate_config(settings, require_key=not args.dry_run)
    if problems and not args.dry_run:
        print("Configuration error:\n  " + "\n  ".join(problems))
        return 2
    if problems:
        print("Note (dry-run continues): " + "; ".join(problems))
    if not verified:
        print("WARNING: no verified ground truth exists. Predictions can be collected, but no accuracy can be "
              "reported until annotations are human-verified.")

    try:
        result = run_benchmark(videos, settings, RunOptions(
            mode=args.mode, dry_run=args.dry_run, use_cache=not args.no_cache,
            allow_unknown_retry=args.retry_on_timeout, fallback_to_frames=args.fallback_to_frames),
            confirm=None if args.yes else confirm_interactive, verified_ids=set(verified))
    except ConfigurationError as e:
        print(f"Configuration error: {e}")
        return 2

    if args.dry_run:
        print(f"\nDRY RUN - no API requests were made. Plan: benchmark_results/dry_run_plan_{result['mode']}.json")
        print(f"provider={result['provider'] or '(unset)'} model={result['model'] or '(unset)'} mode={result['mode']} "
              f"pricing_entry={result['pricing_entry']}")
        print(f"{'video_id':40s} {'dur(s)':>7s} {'orig':>6s} {'cand':>5s} {'uniq':>5s} {'sent':>5s} {'~in_tok':>8s} {'~cost$':>9s}")
        for p in result["videos"]:
            c = p["heuristic_cost"]["total_cost_usd"]
            print(f"{p['video_id']:40s} {p['duration_seconds']:7.1f} {p['original_total_frames']:6d} "
                  f"{p['candidate_frames'] if p['candidate_frames'] is not None else '-':>5} "
                  f"{p['unique_extracted_frames'] if p['unique_extracted_frames'] is not None else '-':>5} "
                  f"{p['submitted_frames'] if p['submitted_frames'] is not None else '-':>5} "
                  f"{p['heuristic_input_tokens']:8d} {'n/a' if c is None else f'{c:.5f}':>9s}")
        tc = result["heuristic_total_cost_usd"]
        print(f"TOTAL submitted frames: {result['total_submitted_frames']}; heuristic cost: "
              f"{'n/a (no pricing entry)' if tc is None else f'${tc:.4f}'}  (pre-run heuristic, not provider-reported)")
        return 0
    if result.get("cancelled"):
        return 1
    print(json.dumps(result.get("summary", {}), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
