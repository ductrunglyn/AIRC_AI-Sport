#!/usr/bin/env python3
"""Evaluate the AgonUp service on the labelled videos. No API calls.

Videos: the 9 old ones (7 basketball, 2 football shooting; batch old9) and the client's 15 basketball videos from
Data/ (batch data15, shot labels from the team's sport-project repo). Tables are printed per batch and overall.

Reads what earlier runs produced: the four modules (agonup_results/cache, from agonup_worker.py or
agonup_analyze.py), the full shot pipeline (analysis_results/), and the real-time path
(agonup_results/realtime_bench.json). Labels: ground_truth/annotations (shots, verified) and
ground_truth/agonup_modules/labels_draft.json (module labels; context and activity are a DRAFT until checked).

  python scripts/agonup_eval.py                  # all labelled videos, writes agonup_results/eval_<n>.json
  python scripts/agonup_eval.py --batch old9     # only one batch
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import _bootstrap  # noqa: F401

from bball_bench.agonup.analyzer import AnalyzerConfig, ModuleAnalyzer
from bball_bench.agonup.evalset import video_path
from bball_bench.agonup.performance import Rule, check_rules, score_shots
from bball_bench.config import ANNOTATIONS_DIR, GROUND_TRUTH_DIR, PROJECT_ROOT
from bball_bench.jsonio import read_json, write_json_atomic
from bball_bench.logging_setup import setup_logging

LABELS = GROUND_TRUTH_DIR / "agonup_modules" / "labels_draft.json"
MATCH_TOL = 1.0


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower().replace("ü", "u"))


def gt_shots(ann: dict) -> list[dict]:
    return [{"t": s["release_seconds"], "person": s.get("shooter_id") or "?", "outcome": s.get("made_missed")}
            for s in ann["shots"] if s.get("release_seconds") is not None]


def match(pred: list[dict], gt: list[dict], tol: float = MATCH_TOL) -> list[tuple[int, int]]:
    pairs = sorted((abs(p["t"] - g["t"]), i, j) for i, p in enumerate(pred) for j, g in enumerate(gt)
                   if abs(p["t"] - g["t"]) <= tol)
    used_p, used_g, out = set(), set(), []
    for _, i, j in pairs:
        if i not in used_p and j not in used_g:
            used_p.add(i), used_g.add(j)
            out.append((i, j))
    return out


def per_person(pred: list[dict], gt: list[dict]) -> list[dict]:
    """GT person -> predicted person by majority of matched attempts; compare counts and scores."""
    pairs = match(pred, gt)
    votes: dict[str, Counter] = defaultdict(Counter)
    for i, j in pairs:
        votes[gt[j]["person"]][pred[i]["person"]] += 1
    rows = []
    taken: set[str] = set()
    for g in sorted({x["person"] for x in gt}, key=lambda p: -sum(votes[p].values())):
        cand = [p for p, _ in votes[g].most_common() if p not in taken]
        pp = cand[0] if cand else None
        if pp:
            taken.add(pp)
        ga = [x for x in gt if x["person"] == g]
        pa = [x for x in pred if pp and x["person"] == pp]
        gm, pm = sum(x["outcome"] == "made" for x in ga), sum(x["outcome"] == "made" for x in pa)
        rows.append({"gt_person": g, "pred_person": pp, "gt_attempts": len(ga), "pred_attempts": len(pa),
                     "gt_made": gm, "pred_made": pm,
                     "gt_score": round(100 * gm / len(ga)) if ga else None,
                     "pred_score": round(100 * pm / len(pa)) if pa else None})
    return rows


def rule_sweep(rows: list[tuple[list[dict], list[dict], str]]) -> dict[str, dict[str, float]]:
    """rows = (label shots, model shots, challenge type) per video. The label verdict uses no error band; the model
    verdict is what the service would show (grey zone +-1, "unknown" when the score is not reliable)."""
    out = {}
    for name, rule, rng in (("min_made", "min_made", range(1, 21)), ("min_attempts", "attempts", range(1, 26))):
        n = unknown = wrong = 0
        for g, p, kind in rows:
            gp, pp = score_shots(g, "basketball_shooting"), score_shots(p, kind)
            for k in rng:
                truth = check_rules([Rule(rule, {"min": k})], performance=gp, from_labels=True)[0]["verdict"]
                got = check_rules([Rule(rule, {"min": k})], performance=pp)[0]["verdict"]
                n += 1
                unknown += got == "unknown"
                wrong += got != "unknown" and got != truth
        out[name] = {"cases": n, "unknown_rate": round(unknown / n, 3), "wrong_rate": round(wrong / n, 3)}
    return out


def module_summary(rows: list[dict]) -> dict:
    """rows = per-video module results; a label set to null (not decided) is left out of that field's count."""
    out = {}
    for k in ("setting", "context", "participation", "count", "activity"):
        vals = [r["ok"][k] for r in rows if r["ok"][k] is not None]
        out[k] = f"{sum(vals)}/{len(vals)}"
    out["count_given"] = f"{sum(r['count_given'] for r in rows)}/{len(rows)}"
    checked = [r["brands"] for r in rows if r["brands"]["checked"]]
    ref = sum(len(b["reference"]) for b in checked)
    tp = sum(b["matched"] for b in checked)
    out |= {"brand_videos_checked": len(checked),
            "brand_recall_vs_reference": round(tp / ref, 3) if ref else None,
            "brands_found": sum(len(r["brands"]["found"]) for r in rows), "brands_matched": tp,
            "brands_known_wrong": sum(len(b["known_wrong"]) for b in checked),
            "brands_not_checked": sum(len(r["brands"]["not_in_reference"]) for r in rows)}
    return out


def score_summary(items: list[dict]) -> dict:
    rows = [x["row"] for x in items]
    people = [r for x in rows for r in x["people"]]
    errs = [abs(r["gt_score"] - r["pred_score"]) for r in people
            if r["gt_score"] is not None and r["pred_score"] is not None]
    by_sport: dict[str, list] = defaultdict(list)
    for x in items:
        by_sport[x["sport"]].append((x["g"], x["p"], x["kind"]))
    return {
        "videos": len(items),
        "attempts_gt_pred": [sum(r["gt_attempts"] for r in rows), sum(r["pred_attempts"] for r in rows)],
        "made_gt_pred": [sum(r["gt_made"] for r in rows), sum(r["pred_made"] for r in rows)],
        "attempts_abs_err_max": max(abs(r["gt_attempts"] - r["pred_attempts"]) for r in rows),
        "made_abs_err_max": max(abs(r["gt_made"] - r["pred_made"]) for r in rows),
        "videos_exact_made": f"{sum(r['gt_made'] == r['pred_made'] for r in rows)}/{len(rows)}",
        "person_score_mae": round(sum(errs) / len(errs), 1) if errs else None,
        "person_score_within_10": f"{sum(e <= 10 for e in errs)}/{len(errs)}",
        "gt_people_without_match": f"{sum(r['pred_person'] is None for r in people)}/{len(people)}",
        "rules_all": rule_sweep([(x["g"], x["p"], x["kind"]) for x in items]),
        "rules_by_sport": {s: rule_sweep(r) for s, r in by_sport.items()},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--batch", help="only this batch of labels_draft.json (old9 or data15); default: all")
    args = ap.parse_args()
    setup_logging("WARNING")
    labels = read_json(LABELS)
    anns = {read_json(p)["video_id"]: read_json(p) for p in ANNOTATIONS_DIR.glob("*.json")}
    vids = [v for v, lab in labels["videos"].items() if not args.batch or lab.get("batch") == args.batch]
    if not vids:
        print(f"no labelled videos in batch {args.batch!r}")
        return 1
    batches: dict[str, list[str]] = defaultdict(list)
    for v in vids:
        batches[labels["videos"][v].get("batch", "old9")].append(v)
    groups = {**batches, "all": vids} if len(batches) > 1 else dict(batches)
    short = {v: labels["videos"][v]["short"] for v in vids}
    report: dict = {"labels_status": labels["status"], "batches": {b: len(x) for b, x in batches.items()},
                    "videos": {}}
    mark = lambda ok: "·" if ok is None else ("✓" if ok else "✗")  # noqa: E731

    # -- A. four modules ---------------------------------------------------------------------------------------------
    analyzer = ModuleAnalyzer(AnalyzerConfig())
    mod_rows: dict[str, dict] = {}
    print(f"A. Bốn module (nhãn: {labels['status']}; context/activity là nháp; · = nhãn chưa chấm)")
    print(f"{'video':7s} {'setting':16s} {'context':16s} {'người':22s} {'activity':40s} brands")
    for vid in vids:
        lab = labels["videos"][vid]
        res = analyzer.analyze(video_path(vid))
        if res["usage"]["cached_requests"] != res["usage"]["requests"]:
            print(f"  note: {lab['short']} made {res['usage']['requests'] - res['usage']['cached_requests']} new requests")
        m = {k: v["attributes"] for k, v in res["modules"].items()}
        cnt = m["people"]["count"]
        ok = {"setting": m["environment"]["setting"] == lab["environment"]["setting"],
              "context": m["environment"]["context"] == lab["environment"]["context"],
              "participation": None if lab["people"]["participation"] is None
              else m["people"]["participation"] == lab["people"]["participation"],
              "count": None if lab["people"]["count"] is None else cnt == lab["people"]["count"],
              "activity": m["activity"]["activity"] in [lab["activity"]["activity"], *lab["activity"]["acceptable"]]}
        found = {norm(b): b for b in m["products_brands"]["brands"]}
        checked = lab.get("brands_checked", True)
        ref = {norm(b) for b in lab["brands_reference"]}
        wrong_ref = {norm(b) for b in lab.get("brands_known_wrong", [])}
        brands = {"checked": checked, "reference": lab["brands_reference"], "found": sorted(found.values()),
                  "matched": len(ref & set(found)) if checked else None,
                  "known_wrong": sorted(b for k, b in found.items() if k in wrong_ref),
                  "not_in_reference": sorted(b for k, b in found.items() if k not in ref and k not in wrong_ref)}
        mod_rows[vid] = {"ok": ok, "count_given": cnt is not None, "brands": brands}
        report["videos"].setdefault(vid, {})["modules"] = {
            "pred": m, "label": {k: lab[k] for k in ("environment", "people", "activity")}, "ok": ok, "brands": brands}
        lc = lab["people"]["count"]
        btxt = (f"{brands['matched']}/{len(ref)} ref, {len(brands['known_wrong'])} sai, "
                f"+{len(brands['not_in_reference'])} chưa kiểm" if checked else f"{len(found)} tìm thấy, chưa có nhãn")
        print(f"{lab['short']:7s} {mark(ok['setting'])} {m['environment']['setting']:14s} {mark(ok['context'])} "
              f"{m['environment']['context']:14s} {mark(ok['participation'])} {m['people']['participation']:8s} "
              f"{mark(ok['count'])} {str(cnt):4s}({'–' if lc is None else lc})   {mark(ok['activity'])} "
              f"{m['activity']['activity']:22s}({lab['activity']['activity']:18s}) {btxt}")
    report["modules_summary"] = {g: module_summary([mod_rows[v] for v in vs]) for g, vs in groups.items()}
    for g, summ in report["modules_summary"].items():
        print(f"   {g}: " + json.dumps(summ, ensure_ascii=False))

    # -- B/C. scores: full pipeline and real-time path -----------------------------------------------------------------
    rt_path = PROJECT_ROOT / "agonup_results" / "realtime_bench.json"
    rt = read_json(rt_path) if rt_path.exists() else {}
    sources: dict[str, dict] = {"full": {}, "realtime": {}}
    for vid in vids:
        res_dir = next((d for d in (PROJECT_ROOT / "analysis_results").glob(f"{vid}_*") if (d / "result.json").exists()),
                       None)
        if res_dir:
            sources["full"][vid] = [{"t": a["release_seconds"], "person": a["shooter_id"] or "?", "outcome": a["outcome"]}
                                    for a in read_json(res_dir / "result.json")["attempts"]
                                    if a["release_seconds"] is not None]
        if vid in rt:
            sources["realtime"][vid] = [{"t": s["t"], "person": s["person"], "outcome": s["outcome"]}
                                        for s in rt[vid]["shots"]]
    for src, preds in sources.items():
        if not preds:
            continue
        print(f"\n{'B' if src == 'full' else 'C'}. Điểm kỹ năng: "
              f"{'pipeline đầy đủ' if src == 'full' else 'đường real-time (chia đoạn)'}")
        print(f"{'video':7s} {'cú ném nhãn/máy':>16s} {'cú vào nhãn/máy':>16s} {'người nhãn/máy':>15s}  điểm từng người nhãn→máy")
        per_vid: dict[str, dict] = {}
        for vid in vids:
            if vid not in preds:
                continue
            g, p = gt_shots(anns[vid]), preds[vid]
            kind = "football_shooting" if anns[vid]["sport"] == "soccer" else "basketball_shooting"
            pp = per_person(p, g)
            row = {"gt_attempts": len(g), "pred_attempts": len(p),
                   "gt_made": sum(x["outcome"] == "made" for x in g), "pred_made": sum(x["outcome"] == "made" for x in p),
                   "gt_people": len({x["person"] for x in g}), "pred_people": len({x["person"] for x in p}),
                   "status": score_shots(p, kind)["status"], "people": pp}
            per_vid[vid] = {"g": g, "p": p, "kind": kind, "sport": anns[vid]["sport"], "row": row}
            print(f"{short[vid]:7s} {row['gt_attempts']:>8d}/{row['pred_attempts']:<7d} "
                  f"{row['gt_made']:>8d}/{row['pred_made']:<7d} {row['gt_people']:>7d}/{row['pred_people']:<7d}  "
                  + ", ".join(f"{r['gt_score']}→{r['pred_score'] if r['pred_score'] is not None else '–'}" for r in pp)
                  + ("" if row["status"] == "scored" else f"  [{row['status']}]"))
        summaries = {}
        for g_name, vs in groups.items():
            items = [per_vid[v] for v in vs if v in per_vid]
            if items:
                summaries[g_name] = score_summary(items)
                print(f"   {g_name}: " + json.dumps(summaries[g_name], ensure_ascii=False))
        report[f"scores_{src}"] = {"videos": {v: x["row"] for v, x in per_vid.items()}, "summary": summaries}

    # -- E. timing ----------------------------------------------------------------------------------------------------
    if rt:
        print("\nE. Real-time: độ trễ ban đầu cần để phát liền mạch")
        timing = {}
        for vid in vids:
            r = rt.get(vid)
            if r:
                print(f"{short[vid]:7s} video {r['duration_seconds']:5.1f} s  chờ {r['required_buffer_seconds']:5.1f} s  "
                      f"xong sau {r['wall_seconds']:5.1f} s  4 module sau {r['modules_ready_seconds']} s  ${r['cost_usd']}"
                      + ("  (bộ nhớ đệm: thời gian không có nghĩa)" if r["all_cached"] else ""))
        for g_name, vs in groups.items():
            fresh = [rt[v] for v in vs if v in rt and not rt[v]["all_cached"]]
            if fresh:
                buf = sorted(r["required_buffer_seconds"] for r in fresh)
                timing[g_name] = {"videos": len(fresh), "buffer_median_s": buf[len(buf) // 2], "buffer_max_s": buf[-1],
                                  "video_seconds_median": sorted(r["duration_seconds"] for r in fresh)[len(fresh) // 2],
                                  "cost_total_usd": round(sum(r["cost_usd"] for r in fresh), 4)}
                print(f"   {g_name}: " + json.dumps(timing[g_name]))
        report["timing"] = timing
    out = PROJECT_ROOT / "agonup_results" / f"eval_{args.batch or len(vids)}.json"
    write_json_atomic(out, report)
    print(f"\nsaved {out.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
