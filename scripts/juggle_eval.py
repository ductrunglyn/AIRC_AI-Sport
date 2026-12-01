#!/usr/bin/env python3
"""Compare the juggling counter (juggle_results/<video_id>/result.json) with human labels.

Labels come from scripts/juggle_label.html and live in ground_truth/juggling/<video_id>.json. Only labelled videos
are scored; a label whose video hash differs from the result's is refused.

  python scripts/juggle_eval.py
  python scripts/juggle_eval.py --touch-tol 0.25
"""

from __future__ import annotations

import argparse
import sys

import _bootstrap  # noqa: F401

from bball_bench.config import GROUND_TRUTH_DIR, PROJECT_ROOT
from bball_bench.jsonio import read_json, write_json_atomic
from bball_bench.juggling.evaluate import score_video
from bball_bench.juggling.events import Params

LABELS = GROUND_TRUTH_DIR / "juggling"
RESULTS = PROJECT_ROOT / "juggle_results"


def fmt(v: float | None) -> str:
    return "-" if v is None else f"{v:.2f}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--touch-tol", type=float, default=0.2, help="seconds; a predicted touch this close counts")
    ap.add_argument("--ground-tol", type=float, default=0.3)
    args = ap.parse_args()

    labels = sorted(LABELS.glob("*.json"))
    if not labels:
        print(f"No labels yet in {LABELS}. Label with scripts/juggle_label.html first.", file=sys.stderr)
        return 2
    streak_gap = Params().streak_gap_s
    per_video, totals = {}, {"labelled": 0, "predicted": 0, "matched": 0}
    print(f"{'video':8} {'kind':20} {'labelled':>8} {'predicted':>9} {'P':>5} {'R':>5} {'F1':>5} "
          f"{'streak L/P':>10} {'people (label/pred)'}")
    for path in labels:
        lab = read_json(path)
        vid = lab["video_id"]
        res_path = RESULTS / vid / "result.json"
        if not res_path.exists():
            print(f"{vid}: no result, run scripts/juggle_count.py {vid}", file=sys.stderr)
            continue
        res = read_json(res_path)
        if lab.get("source_sha256") and lab["source_sha256"] != res["video"]["source_sha256"]:
            print(f"{vid}: label and result were made from different files (SHA-256 differs); skipped", file=sys.stderr)
            continue
        s = score_video(res["events"], lab["events"], touch_tol=args.touch_tol, ground_tol=args.ground_tol,
                        streak_gap_s=streak_gap)
        s["challenge_kind"] = lab.get("challenge_kind")
        per_video[vid] = s
        t = s["touch"]
        for k in totals:
            totals[k] += t[k]
        people = ", ".join(f"{p['person']} {p['labelled']}/{p['predicted']}" for p in s["people"])
        print(f"{vid[-20:-14]:8} {str(lab.get('challenge_kind')):20} {t['labelled']:>8} {t['predicted']:>9} "
              f"{fmt(t['precision']):>5} {fmt(t['recall']):>5} {fmt(t['f1']):>5} "
              f"{s['longest_streak']['labelled']:>4}/{s['longest_streak']['predicted']:<5} {people}")

    if per_video:
        p = totals["matched"] / totals["predicted"] if totals["predicted"] else None
        r = totals["matched"] / totals["labelled"] if totals["labelled"] else None
        f1 = None if not p or not r else 2 * p * r / (p + r)
        print(f"{'all':8} {'':20} {totals['labelled']:>8} {totals['predicted']:>9} {fmt(p):>5} {fmt(r):>5} {fmt(f1):>5}")
        write_json_atomic(RESULTS / "eval_summary.json", {
            "touch_tol_s": args.touch_tol, "ground_tol_s": args.ground_tol, "streak_gap_s": streak_gap,
            "overall_touch": {**totals, "precision": p, "recall": r, "f1": f1}, "per_video": per_video,
            "note": "Detector parameters were set while looking at these same videos; there is no held-out set yet.",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
