#!/usr/bin/env python3
"""Regression test of the product path: run analyze_video on every verified video and score result.json vs GT.

Unlike run_benchmark/run_verification, this exercises exactly what an app would call (bball_bench.analyze) and scores
only the fields it returns. Re-runs reuse the per-video caches in analysis_results/, so they cost nothing.

  python scripts/eval_analyze.py --dry-run          # frames + heuristic cost, no API call
  python scripts/eval_analyze.py --yes              # paid run on all verified videos
  python scripts/eval_analyze.py --yes --split holdout
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import _bootstrap  # noqa: F401
import yaml

from bball_bench.analyze import analyze_video, video_entry
from bball_bench.annotation.core import load_verified
from bball_bench.config import MANIFEST_PATH, PROJECT_ROOT, BenchmarkSettings
from bball_bench.evaluation.metrics import evaluate
from bball_bench.jsonio import read_json, write_json_atomic
from bball_bench.llm.providers import validate_config
from bball_bench.llm.runner import replace_settings
from bball_bench.logging_setup import setup_logging

VIDEO_DIRS = (PROJECT_ROOT, PROJECT_ROOT / "videos")
OUT_ROOT = PROJECT_ROOT / "analysis_results"


def find_video(v: dict) -> Path | None:
    for d in VIDEO_DIRS:
        p = d / v["relative_path"]
        if not p.exists():
            p = d / v["source_filename"]
        if p.exists():
            return p
    return None


def as_prediction(video_id: str, res: dict) -> dict:
    """Wrap a result.json as a predictions.jsonl-style record so evaluation.metrics can score it."""
    shots = [{"release_seconds": a["release_seconds"], "made_missed": a["outcome"], "shooter_id": a["shooter_id"],
              "shooter_label": a["shooter_label"], "first_ground_contact_seconds": a["first_ground_contact_seconds"]}
             for a in res["attempts"]]
    p = res["pipeline"]
    return {"run_id": "eval_analyze", "video_id": video_id, "cache_key": video_id, "status": "ok",
            "created_at": res["analyzed_at"], "provider": p["provider"], "model": p["model"], "mode": "analyze_video",
            "prompt_version": p["prompt"], "sampling_key": f"{p['frame_interval_seconds']}s", "inference_settings": {},
            "sampling": {"interval_seconds": p["frame_interval_seconds"]},
            "prediction": {"sport": res["sport"], "shots": shots}}


def fmt(m: dict | None) -> str:
    return "  –  " if not m or m.get("value") is None else f"{m['value']:.2f}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default="openai")
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--split", choices=("all", "tuning", "holdout"), default="all")
    ap.add_argument("--videos", nargs="*", help="only these video_ids")
    ap.add_argument("--tolerance", type=float, default=1.0)
    ap.add_argument("--jobs", type=int, default=3, help="videos analyzed in parallel")
    ap.add_argument("--out-root", type=Path, default=OUT_ROOT,
                    help="where per-video results and the summary go (use a separate folder per model)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    args = ap.parse_args()
    setup_logging("WARNING")

    manifest = read_json(MANIFEST_PATH)
    verified, _ = load_verified(manifest=manifest)
    holdout = set(yaml.safe_load(open(PROJECT_ROOT / "config" / "split.yaml"))["holdout"])
    videos = [v for v in manifest["videos"] if v["video_id"] in verified and not v.get("duplicate_of")
              and (args.split == "all" or (v["video_id"] in holdout) == (args.split == "holdout"))
              and (not args.videos or v["video_id"] in args.videos)]
    paths = {v["video_id"]: find_video(v) for v in videos}
    missing = [vid for vid, p in paths.items() if p is None]
    if missing:
        print(f"video files not found in {[str(d) for d in VIDEO_DIRS]}: {missing}")
        return 2
    if not videos:
        print("no videos selected")
        return 1

    settings = replace_settings(BenchmarkSettings.from_env(), provider=args.provider, model=args.model)
    settings = replace_settings(settings, request_timeout_seconds=max(settings.request_timeout_seconds, 300.0))
    if not args.dry_run:
        problems = validate_config(settings)
        if problems:
            print("Configuration error: " + "; ".join(problems))
            return 2

    out_dirs = {vid: args.out_root / video_entry(p)["video_id"] for vid, p in paths.items()}
    plans = {vid: analyze_video(paths[vid], settings, out_dirs[vid], interval=args.interval, dry_run=True)["plan"]
             for vid in paths}
    est = sum(p["heuristic_total_cost_usd"] or 0 for p in plans.values())
    gt_shots = sum(len(verified[vid]["shots"]) for vid in paths)
    print(f"{len(videos)} videos ({args.split}), {gt_shots} GT attempts; {args.provider}:{args.model} @ {args.interval}s; "
          f"stage-1 heuristic ~${est:.3f} + stage 2 ~$0.002-0.003 per detected attempt (cached videos cost nothing)")
    if args.dry_run:
        print("DRY RUN - no API requests were made.")
        return 0
    if not args.yes:
        if not sys.stdin.isatty() or input("Type 'yes' to send the frames: ").strip().lower() != "yes":
            print("cancelled; nothing was sent")
            return 1

    def run(vid: str) -> tuple[str, dict | None, str | None, float]:
        t0 = time.monotonic()
        try:
            res = analyze_video(paths[vid], settings, out_dirs[vid], interval=args.interval)
            return vid, res, None, time.monotonic() - t0
        except Exception as e:  # one failed video must not stop the run
            return vid, None, f"{type(e).__name__}: {e}"[:300], time.monotonic() - t0

    results, errors, wall = {}, {}, {}
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for vid, res, err, dt in ex.map(run, paths):
            wall[vid] = round(dt, 1)
            if err:
                errors[vid] = err
                print(f"  FAIL {vid} ({dt:.0f}s): {err}")
            else:
                results[vid] = res
                print(f"  ok   {vid} ({dt:.0f}s): {len(res['attempts'])} attempts, "
                      f"${res['usage']['estimated_cost_usd'] or 0:.4f}")

    preds = [as_prediction(vid, r) for vid, r in results.items()]
    m = evaluate({vid: verified[vid] for vid in paths}, {}, preds, [], args.tolerance)
    if not m["groups"]:
        print("no successful analyses to score")
        return 1
    d = next(iter(m["groups"].values()))
    o = d["overall"]
    det, mm = o["detection"], o["made_missed"]
    costs = [r["usage"]["estimated_cost_usd"] for r in results.values()]
    total_cost = None if any(c is None for c in costs) else round(sum(costs), 4)
    durations = sum(r["video"]["duration_seconds"] for r in results.values())

    print(f"\n{'video':34s} {'GT':>3s} {'pred':>4s} {'F1':>5s} {'MM':>5s} {'relMAE':>6s} {'shoot':>5s} {'sport':>10s} {'$':>7s} {'time':>6s}")
    for vid in paths:
        if vid not in results:
            print(f"{vid:34s} {'error':>10s}")
            continue
        vd, r = d["per_video"][vid], results[vid]
        sport_ok = "ok" if r["sport"] == verified[vid]["sport"] else f"!{r['sport']}"
        print(f"{vid:34s} {vd['n_gt_shots']:3d} {len(r['attempts']):4d} {fmt(vd['detection']['f1']):>5s} "
              f"{fmt(vd['made_missed']['accuracy']):>5s} {fmt(vd['timing']['release_mae_seconds']):>6s} "
              f"{fmt(vd['shooter']['accuracy']):>5s} {sport_ok:>10s} {r['usage']['estimated_cost_usd'] or 0:7.4f} {wall[vid]:5.0f}s")
    print(f"\nOVERALL ({len(results)}/{len(paths)} videos ok): TP/FP/FN {det['tp']}/{det['fp']}/{det['fn']}  "
          f"P {fmt(det['precision'])}  R {fmt(det['recall'])}  F1 {fmt(det['f1'])}  made/missed {fmt(mm['accuracy'])}  "
          f"release MAE {fmt(o['timing']['release_mae_seconds'])}s  shooter {fmt(o['shooter']['accuracy'])}  "
          f"sport {fmt(d['sport_identification']['accuracy'])}  winner {fmt(d['per_person_summary']['winner_accuracy'])}")
    print(f"cost {'n/a' if total_cost is None else f'${total_cost:.4f}'} for {durations:.0f} s of video; "
          f"slowest video {max(wall.values()):.0f}s")

    summary = {"split": args.split, "provider": args.provider, "model": args.model, "interval": args.interval,
               "tolerance": args.tolerance, "videos_ok": sorted(results), "errors": errors, "wall_seconds": wall,
               "total_cost_usd": total_cost, "overall": o, "per_video": d["per_video"],
               "sport_identification": d["sport_identification"], "per_person_summary": d["per_person_summary"]}
    write_json_atomic(args.out_root / f"eval_summary_{args.split}.json", summary)
    print(f"saved: {args.out_root / f'eval_summary_{args.split}.json'}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
