#!/usr/bin/env python3
"""Compact comparison table on the tuning or holdout split (config/split.yaml).

Every configuration choice should be made on --split tuning. Score the final configuration on --split holdout once.
"""

from __future__ import annotations

import argparse

import _bootstrap  # noqa: F401
import yaml

from bball_bench.annotation.core import load_verified
from bball_bench.config import MANIFEST_PATH, PROJECT_ROOT, RESULTS_DIR
from bball_bench.evaluation.metrics import evaluate
from bball_bench.jsonio import read_json, read_jsonl


def fmt(m: dict | None) -> str:
    return "  –  " if not m or m.get("value") is None else f"{m['value']:.2f}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--split", choices=("tuning", "holdout", "all"), default="tuning")
    ap.add_argument("--prompt", nargs="*", help="only these prompt versions")
    ap.add_argument("--models", nargs="*", help="only these provider:model pairs")
    ap.add_argument("--tolerance", type=float, default=1.0)
    args = ap.parse_args()

    holdout = set(yaml.safe_load(open(PROJECT_ROOT / "config" / "split.yaml"))["holdout"])
    verified, _ = load_verified(manifest=read_json(MANIFEST_PATH))
    if args.split == "tuning":
        verified = {k: a for k, a in verified.items() if k not in holdout}
    elif args.split == "holdout":
        verified = {k: a for k, a in verified.items() if k in holdout}

    def keep(r: dict) -> bool:
        return (r["provider"] != "mock" and (not args.models or f"{r['provider']}:{r['model']}" in args.models)
                and (not args.prompt or r["prompt_version"] in args.prompt))

    preds = [r for r in read_jsonl(RESULTS_DIR / "predictions.jsonl") if keep(r)]
    usage = [r for r in read_jsonl(RESULTS_DIR / "usage.jsonl") if keep(r)]
    m = evaluate(verified, {}, preds, usage, args.tolerance)
    n_shots = sum(len(a["shots"]) for a in verified.values())
    print(f"split={args.split}: {len(verified)} videos, {n_shots} attempts, tolerance {args.tolerance}s\n")
    print(f"{'configuration':72s} {'vids':>4s} {'TP/FP/FN':>9s} {'P':>5s} {'R':>5s} {'F1':>5s} {'MM':>5s} {'MMans':>5s} "
          f"{'abst':>5s} {'relMAE':>6s} {'shoot':>5s} {'sport':>5s} {'$/vid':>7s}")
    rows = []
    for g, d in m["groups"].items():
        o = d["overall"]
        if not o or len(d["videos_evaluated"]) < len(verified):
            continue  # only configurations run on the whole split are comparable
        inf = d.get("inference_settings") or {}
        name = (f"{d['model']} {d['prompt_version']} {d['mode']} {d['sampling'].get('interval_seconds')}s"
                + (f" eff={inf['reasoning_effort']}" if inf.get("reasoning_effort") else "")
                + (f" rep{inf['repeat']}" if inf.get("repeat") else "")
                + (f" {d['sampling'].get('verify_tag')}" if d["sampling"].get("verify_tag") else ""))
        det, mm = o["detection"], o["made_missed"]
        c = d["cost_evaluated_videos"]
        cpv = c["total_cost_usd"] / len(d["videos_evaluated"]) if c["total_cost_usd"] is not None else None
        rows.append((name, len(d["videos_evaluated"]), f"{det['tp']}/{det['fp']}/{det['fn']}", fmt(det["precision"]),
                     fmt(det["recall"]), fmt(det["f1"]), fmt(mm["accuracy"]), fmt(mm["accuracy_on_answered"]),
                     fmt(mm["prediction_abstention_rate"]), fmt(o["timing"]["release_mae_seconds"]),
                     fmt(o["shooter"]["accuracy"]), fmt(d["sport_identification"]["accuracy"]),
                     "  –  " if cpv is None else f"{cpv:.4f}"))
    for r in sorted(rows):
        print(f"{r[0][:72]:72s} {r[1]:>4d} {r[2]:>9s} {r[3]:>5s} {r[4]:>5s} {r[5]:>5s} {r[6]:>5s} {r[7]:>5s} {r[8]:>5s} "
              f"{r[9]:>6s} {r[10]:>5s} {r[11]:>5s} {r[12]:>7s}")


if __name__ == "__main__":
    main()
