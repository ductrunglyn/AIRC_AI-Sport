#!/usr/bin/env python3
"""Stage-2 verification of a finished stage-1 run (see src/bball_bench/llm/verify.py).

Example (stage 1 = gpt-6-luna, prompt v1.3, segmented, 2 fps):
  python scripts/run_verification.py --model gpt-6-luna --source-prompt v1.3 --source-interval 0.5 --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys

import _bootstrap  # noqa: F401
from bball_bench.config import MANIFEST_PATH, RESULTS_DIR, BenchmarkSettings
from bball_bench.evaluation.matching import anchor
from bball_bench.jsonio import read_json
from bball_bench.llm.providers import get_provider, validate_config
from bball_bench.llm.runner import replace_settings
from bball_bench.jsonio import read_jsonl
from bball_bench.llm.verify import MERGE_POLICY, VERIFY_VERSION, VerifyConfig, run_linking, run_verification, select_stage1
from bball_bench.logging_setup import setup_logging


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default="openai")
    ap.add_argument("--model", required=True)
    ap.add_argument("--source-prompt", default="v1.3")
    ap.add_argument("--source-mode", default="segmented_frames")
    ap.add_argument("--source-interval", type=float, default=0.5)
    ap.add_argument("--source-repeat", type=int, default=0)
    ap.add_argument("--pre", type=float, default=0.8)
    ap.add_argument("--post", type=float, default=3.0)
    ap.add_argument("--interval", type=float, default=0.15)
    ap.add_argument("--max-side", type=int, default=768)
    ap.add_argument("--videos", nargs="*")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--link", action="store_true", help="also run stage 3 (link shooter identities across segments)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true")
    args = ap.parse_args()
    setup_logging("WARNING")

    manifest = read_json(MANIFEST_PATH)
    videos = [v for v in manifest["videos"] if not v.get("duplicate_of") and (not args.videos or v["video_id"] in args.videos)]
    stage1 = select_stage1(RESULTS_DIR, args.provider, args.model, args.source_prompt, args.source_mode,
                           args.source_interval, args.source_repeat)
    cfg = VerifyConfig(args.pre, args.post, args.interval, args.max_side)
    n_cand = sum(len(stage1[v["video_id"]]["prediction"]["shots"]) for v in videos if v["video_id"] in stage1)
    frames_per = int((args.pre + args.post) / args.interval) + 1
    print(f"stage-1 predictions found for {sum(v['video_id'] in stage1 for v in videos)}/{len(videos)} videos; "
          f"{n_cand} candidate attempts; ~{frames_per} frames per verification request; config {json.dumps(cfg.__dict__)}")
    if args.dry_run:
        print("DRY RUN - no API requests were made.")
        return 0
    settings = replace_settings(BenchmarkSettings.from_env(), provider=args.provider, model=args.model)
    problems = validate_config(settings)
    if problems:
        print("Configuration error: " + "; ".join(problems))
        return 2
    if not args.yes:
        if not sys.stdin.isatty() or input(f"Send {n_cand} verification requests (frames) to {args.provider}? Type 'yes': ").strip() != "yes":
            print("cancelled")
            return 1
    provider = get_provider(settings)
    summary = run_verification(videos, stage1, provider, cfg, settings.max_retries, workers=args.workers)
    print(summary)
    if args.link:
        want = f"{args.source_prompt}+{VERIFY_VERSION}"
        source: dict = {}
        for r in read_jsonl(RESULTS_DIR / "predictions.jsonl"):
            if (r["mode"] == "two_stage" and r["model"] == args.model and r["prompt_version"] == want
                    and r["sampling"].get("verify_merge") == MERGE_POLICY and r["sampling"].get("verify") == cfg.__dict__
                    and (r.get("inference_settings") or {}).get("repeat", 0) == args.source_repeat):
                if r["video_id"] not in source or r["created_at"] >= source[r["video_id"]]["created_at"]:
                    source[r["video_id"]] = r
        print(run_linking(videos, source, provider, settings.max_retries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
