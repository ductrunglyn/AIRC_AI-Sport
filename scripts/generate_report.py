#!/usr/bin/env python3
"""Evaluate predictions against VERIFIED ground truth and write metrics.json, report.md, cost_comparison.csv."""

from __future__ import annotations

import argparse
from collections import Counter

import _bootstrap  # noqa: F401
from bball_bench.annotation.core import load_annotations, load_verified
from bball_bench.config import ANNOTATIONS_DIR, MANIFEST_PATH, RESULTS_DIR
from bball_bench.evaluation.metrics import evaluate
from bball_bench.jsonio import read_json, read_jsonl
from bball_bench.logging_setup import setup_logging
from bball_bench.reporting.report import write_reports


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tolerance", type=float, default=1.0, help="event matching tolerance in seconds (default 1.0)")
    ap.add_argument("--require-shooter-label-match", action="store_true",
                    help="forbid matches whose known shooter_label values differ")
    ap.add_argument("--include-mock", action="store_true", help="include mock-provider records (testing only)")
    ap.add_argument("--models", nargs="*", help="only these provider:model pairs (default: everything in the logs)")
    args = ap.parse_args()
    setup_logging()

    manifest = read_json(MANIFEST_PATH)
    verified, excluded = load_verified(manifest=manifest)
    wanted = {m.lower() for m in args.models} if args.models else None

    def keep(r: dict) -> bool:
        if r["provider"] == "mock" and not args.include_mock:
            return False
        return wanted is None or f"{r['provider']}:{r['model']}".lower() in wanted

    preds = [r for r in read_jsonl(RESULTS_DIR / "predictions.jsonl") if keep(r)]
    usage = [r for r in read_jsonl(RESULTS_DIR / "usage.jsonl") if keep(r)]
    metrics = evaluate(verified, excluded, preds, usage, args.tolerance, args.require_shooter_label_match)
    anns = load_annotations(ANNOTATIONS_DIR)
    gt_summary = {
        "manifest_videos": manifest["video_count"],
        "annotation_files": len(anns),
        "status_counts": dict(Counter(a.get("annotation_status") for a in anns.values())),
        "verified_shots": sum(len(a["shots"]) for a in verified.values()),
    }
    write_reports(metrics, gt_summary, RESULTS_DIR)
    print(f"Wrote {RESULTS_DIR}/metrics.json, report.md, cost_comparison.csv")
    if metrics["evaluation_blocked"]:
        print("Evaluation BLOCKED: no verified ground truth. The report lists next steps; no accuracy was computed.")
    for g, d in metrics["groups"].items():
        o = d["overall"]
        f1 = o["detection"]["f1"] if o else None
        print(f"  {g}: videos={d['videos_with_predictions']} evaluated={len(d['videos_evaluated'])} "
              f"det_F1={f1} est_cost={d['cost_all_requests']['total_cost_usd']}")


if __name__ == "__main__":
    main()
