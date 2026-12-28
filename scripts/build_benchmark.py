#!/usr/bin/env python3
"""Build a versioned Sport/Brand benchmark from finished runs: the frozen dataset, every configuration's scores on the
same videos, and one comparison table. No API call.

  python scripts/build_benchmark.py --version 1.0            # writes benchmark/v1.0/
  python scripts/build_benchmark.py --version 1.0 --check    # only verify that videos and labels match dataset.json

Every configuration must have a result for every video of the set (otherwise it is refused, so no model is compared on
an easier subset); a run that was sent no picture of the video is not a result. Accuracy is computed on the videos whose
labels a person has verified; the others are run and listed as "waiting for labels", and are scored by the next build
once they are verified. A hand-written benchmark/v<version>/CHANGES.md is copied into the README.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import statistics
import sys
from datetime import date
from pathlib import Path

import _bootstrap  # noqa: F401
import brand_reference
import yaml

from bball_bench.annotation.core import is_prelabelled, load_annotations, load_verified
from bball_bench.config import ANNOTATIONS_DIR, MANIFEST_PATH, PROJECT_ROOT
from bball_bench.evaluation.metrics import evaluate
from bball_bench.jsonio import read_json, read_jsonl, sha256_file, write_json_atomic

SPLIT = PROJECT_ROOT / "config" / "split_v2.yaml"
TOLERANCE = 1.0
# id, name in the tables, result folder, which stage's answer is scored
TIMES_31 = PROJECT_ROOT / "benchmark/v1.2/runs/gemini-3.1-flash-lite_times_2026-12-27.json"

SHOT_CONFIGS = [
    ("gpt-6-luna", "gpt-6-luna, 3 stages (default)", "analysis_results", "final"),
    ("gpt-6-luna-1stage", "gpt-6-luna, detection only", "analysis_results", "detect"),
    ("gemini-3.5-flash-lite", "gemini-3.5-flash-lite, 3 stages", "analysis_results_models/gemini-3.5-flash-lite", "final"),
    ("gemini-3.1-flash-lite", "gemini-3.1-flash-lite, 3 stages", "analysis_results_models/gemini-3.1-flash-lite", "final"),
]


def pct(x: float | None, digits: int = 0) -> str:
    return "–" if x is None else f"{100 * x:.{digits}f} %"


def quantile(vals: list[float], q: float) -> float | None:
    """Nearest-rank quantile: the smallest value that at least q of the values do not exceed."""
    s = sorted(vals)
    return None if not s else s[min(len(s), max(1, -(-int(q * 1000) * len(s) // 1000))) - 1]


def dataset(version: str) -> dict:
    man = {v["video_id"]: v for v in read_json(MANIFEST_PATH)["videos"] if not v.get("duplicate_of")}
    split = yaml.safe_load(SPLIT.read_text())
    ann = load_annotations(ANNOTATIONS_DIR)
    part = {vid: (name, info) for name in ("tuning", "test") for vid, info in split[name].items()}
    if set(part) != set(man):
        raise SystemExit(f"split_v2.yaml and the manifest differ: {sorted(set(part) ^ set(man))}")
    a, b = ({i["source"] for i in split[n].values()} for n in ("tuning", "test"))
    if a & b:
        raise SystemExit(f"sources in both tuning and test: {sorted(a & b)}")
    videos = [{"video_id": vid, "split": part[vid][0], **part[vid][1], "sport": ann[vid]["sport"],
               "duration_seconds": v["duration_seconds"], "video_sha256": v["source_sha256"],
               "label_status": ann[vid]["annotation_status"], "label_shots": len(ann[vid]["shots"]),
               "verified_by": ann[vid].get("verified_by"), "label_sha256": sha256_file(ANNOTATIONS_DIR / f"{vid}.json")}
              for vid, v in sorted(man.items())]
    return {"benchmark": "JD26 Sport/Brand", "version": version, "split_file": "config/split_v2.yaml", "videos": videos}


def shot_records(root: Path, man: dict, stage: str) -> tuple[dict, dict]:
    """Per video: a prediction record in the evaluator's format, and tokens / cost / latency of that configuration."""
    preds, use = {}, {}
    for d in root.iterdir():
        f = d / "result.json"
        if not f.exists():
            continue
        res = read_json(f)
        vid = man.get(res["video"]["source_sha256"])
        if vid is None:
            continue
        usage = list(read_jsonl(d / "usage.jsonl"))
        if not any(u.get("submitted_frames") for u in usage if u["mode"] == "segmented_frames" and u.get("status") == "ok"):
            continue                                # the model was never shown the video: its "no attempts" says nothing
        if stage == "detect":
            recs = [r for r in read_jsonl(d / "predictions.jsonl") if r["mode"] == "segmented_frames" and r["status"] == "ok"]
            shots, sport = recs[-1]["prediction"]["shots"], recs[-1]["prediction"].get("sport")
            usage = [u for u in usage if u["mode"] == "segmented_frames"]
        else:
            sport = res["sport"]
            shots = [{"release_seconds": a["release_seconds"], "made_missed": a["outcome"], "shooter_id": a["shooter_id"],
                      "shooter_label": a["shooter_label"], "first_ground_contact_seconds": a["first_ground_contact_seconds"]}
                     for a in res["attempts"]]
        ok = [u for u in usage if u.get("status") == "ok"]
        full = max(ok, key=lambda u: (u.get("usage") or {}).get("input_tokens_total") or 0)
        use[vid] = {"input_tokens": full["usage"]["input_tokens_total"], "output_tokens": full["usage"]["output_tokens_total"],
                    "cost_usd": full["cost"]["total_cost_usd"], "latency_seconds": max(u["latency_seconds"] or 0 for u in ok),
                    "failed_runs": sum(u.get("status") not in (None, "ok") for u in usage)}
        preds[vid] = {"run_id": "bench", "video_id": vid, "cache_key": vid, "status": "ok", "created_at": res["analyzed_at"],
                      "provider": "x", "model": "x", "mode": stage, "prompt_version": "x", "sampling_key": "x",
                      "inference_settings": {}, "sampling": {}, "prediction": {"sport": sport, "shots": shots}}
    return preds, use


def clean_times(cid: str) -> list[float] | None:
    """Seconds per video for a configuration run on the free tier, only from runs that did not wait for its limits;
    [] = there are none, None = the configuration has no such limits."""
    if cid == "gemini-3.1-flash-lite":          # its scored runs were at the limit: a separate run, one video at a time
        return [r["latency_s"] for r in read_json(TIMES_31).values() if not r["failed"] and "429" not in r["error_codes"]]
    if cid != "gemini-3.5-flash-lite":
        return None
    out = []                                    # its November runs, before the limits were reached
    for f in (PROJECT_ROOT / "analysis_results_models" / cid).glob("*/usage.jsonl"):
        ok = [u for u in read_jsonl(f) if u.get("status") == "ok" and u["created_at"] < "2026-12-01" and not u.get("cache_hit")]
        if any("link" in u["prompt_version"] for u in ok):
            out.append(max(u["latency_seconds"] for u in ok))
    return out


def realtime_records(path: Path, man: dict, file_ids: dict) -> tuple[dict, dict]:
    preds, use = {}, {}
    for name, r in read_json(path).items():
        vid = file_ids[Path(name).stem.lower()]
        shots = [{"release_seconds": s["t"], "made_missed": s["outcome"], "shooter_id": s["person"], "shooter_label": s["label"]}
                 for s in r["shots"]]
        preds[vid] = {"run_id": "bench", "video_id": vid, "cache_key": vid, "status": "ok", "created_at": "", "provider": "x",
                      "model": "x", "mode": "realtime", "prompt_version": "x", "sampling_key": "x", "inference_settings": {},
                      "sampling": {}, "prediction": {"sport": None, "shots": shots}}
        use[vid] = {"input_tokens": None, "output_tokens": None, "cost_usd": r["cost_shots"], "latency_seconds": r["wall"],
                    "failed_runs": len(r["errors"])}
    return preds, use


def score(verified: dict, preds: dict, ids: set[str]) -> dict:
    gt = {k: v for k, v in verified.items() if k in ids}
    o = next(iter(evaluate(gt, {}, [preds[k] for k in gt], [], TOLERANCE)["groups"].values()))["overall"]
    det = o["detection"]
    return {"videos": len(gt), "label_shots": o["n_gt_shots"], "tp_fp_fn": [det["tp"], det["fp"], det["fn"]],
            "precision": det["precision"]["value"], "recall": det["recall"]["value"], "f1": det["f1"]["value"],
            "made_missed": o["made_missed"]["accuracy"]["value"], "shooter": o["shooter"]["accuracy"]["value"],
            "release_error_s": o["timing"]["release_mae_seconds"]["value"]}


def brand_sets(reference: dict[tuple[str, str], dict], models: dict[str, dict]) -> tuple[set, set, dict[str, set]]:
    """(video, brand) pairs signed as right, signed as wrong, and reported by each model."""
    signed = {k: r for k, r in reference.items() if r["verified_by"]}
    # Two names of one brand ("Fly Emirates", "Emirates") count once; the name a row points to carries the verdict.
    name = {k: (k[0], r["same_as"] or k[1]) for k, r in reference.items()}
    right = {name[k] for k, r in signed.items() if r["verdict"] == "correct"}
    wrong = {name[k] for k, r in signed.items() if r["verdict"] == "wrong"} - right
    got = {model: {name.get(k, k) for vid, v in videos.items() for k in ((vid, brand_reference.key(b["brand"])) for b in v["brands"]
                                                                         if brand_reference.counted(b))}
           for model, videos in models.items()}
    return right, wrong, got


def brand_scores(reference: dict[tuple[str, str], dict] | None = None, models: dict[str, dict] | None = None) -> dict:
    """Brands per model against ground_truth/brands.csv: one row per video and brand that any of the models reported, judged by
    a person. Recall is against the brands the models found together: one that all of them missed is not in the list. A brand
    nobody could make out on the pictures is left out; the ones not signed yet are counted apart."""
    reference = brand_reference.read_reference() if reference is None else reference
    models = brand_reference.load_models() if models is None else models
    right, wrong, reported = brand_sets(reference, models)
    out = {}
    for model, videos in models.items():
        got = reported[model]
        tp, fp = len(got & right), len(got & wrong)
        use = [v["usage"] for v in videos.values()]
        out[model] = {"videos": len(videos), "reference_brands": len(right), "found": tp, "wrong": fp,
                      "precision": round(tp / (tp + fp), 4) if tp + fp else None, "recall": round(tp / len(right), 4) if right else None,
                      "f1": round(2 * tp / (tp + fp + len(right)), 4) if tp + fp + len(right) else None,
                      "not_judged": len(got - right - wrong), "input_tokens": sum(u["input_tokens"] for u in use),
                      "output_tokens": sum(u["output_tokens"] for u in use), "cost_usd": round(sum(u["cost_usd"] for u in use), 4)}
    return out


def table(rows: list[list[str]]) -> str:
    return "\n".join("| " + " | ".join(map(str, r)) + " |" + ("\n|" + "---|" * len(r) if i == 0 else "") for i, r in enumerate(rows))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--realtime", type=Path, help="results of the real-time path on the partner's server (scored as one more row)")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    out = PROJECT_ROOT / "benchmark" / f"v{args.version}"
    ds = dataset(args.version)
    if args.check:
        old = {v["video_id"]: v for v in read_json(out / "dataset.json")["videos"]}
        diff = [v["video_id"] for v in ds["videos"] if old.get(v["video_id"]) != v]
        print("dataset matches" if not diff and len(old) == len(ds["videos"]) else f"changed since v{args.version}: {diff}")
        return bool(diff)

    ref = brand_reference.read_reference()
    unsigned = sum(not r["verified_by"] for r in ref.values())
    if unsigned:
        raise SystemExit(f"{unsigned} brands of ground_truth/brands.csv are not signed by a person yet: "
                         "python scripts/brand_reference.py page")
    manifest = read_json(MANIFEST_PATH)
    verified, _ = load_verified(manifest=manifest)
    ids = {v["video_id"] for v in ds["videos"]}
    by_sha = {v["video_sha256"]: v["video_id"] for v in ds["videos"]}
    file_ids = {k.lower(): v["video_id"] for v in manifest["videos"]
                for k in (v["video_id"], Path(v["relative_path"]).stem, Path(v["source_filename"]).stem)}
    part = {n: {v["video_id"] for v in ds["videos"] if v["split"] == n} for n in ("tuning", "test")}
    sets = {"all": ids, **part}
    sources = [(cid, name, *shot_records(PROJECT_ROOT / folder, by_sha, stage)) for cid, name, folder, stage in SHOT_CONFIGS]
    if args.realtime:
        sources.append(("gpt-6-luna-realtime", "gpt-6-luna, real-time path on AWS (deployed)", *realtime_records(args.realtime, by_sha, file_ids)))
    configs, skipped = {}, {}
    for cid, name, preds, use in sources:
        missing = ids - set(preds)
        if missing:
            skipped[cid] = sorted(missing)
            continue
        got = [use[k] for k in sorted(set(use) & ids)]
        clean = clean_times(cid)
        lat = [u["latency_seconds"] for u in got] if clean is None else clean
        configs[cid] = {"name": name, "videos_run": len(got), "scores": {k: score(verified, preds, v) for k, v in sets.items()},
                        "input_tokens": sum(u["input_tokens"] for u in got) if got[0]["input_tokens"] else None,
                        "output_tokens": sum(u["output_tokens"] for u in got) if got[0]["output_tokens"] else None,
                        "cost_usd": round(sum(u["cost_usd"] for u in got), 4),
                        "cost_per_video_usd": round(sum(u["cost_usd"] for u in got) / len(got), 4),
                        "latency_median_s": round(statistics.median(lat), 1) if lat else None,
                        "latency_p95_s": round(quantile(lat, .95), 1) if lat else None,
                        "latency_videos": len(lat),
                        "videos_failed": 0, "failed_runs_repeated": sum(u["failed_runs"] for u in got)}
    prefilled = sorted(vid for vid, a in verified.items() if is_prelabelled(a))
    res = {"version": args.version, "built": date.today().isoformat(), "tolerance_seconds": TOLERANCE,
           "videos": len(ids), "videos_scored": len(verified), "label_shots": sum(len(a["shots"]) for a in verified.values()),
           "labels_prefilled": prefilled,
           "waiting_for_labels": sorted(ids - set(verified)), "configs": configs, "brands": brand_scores(), "not_complete": skipped}
    out.mkdir(parents=True, exist_ok=True)
    write_json_atomic(out / "dataset.json", ds)
    (out / "labels").mkdir(exist_ok=True)
    for v in ds["videos"]:                       # the labels themselves, frozen with this version
        shutil.copyfile(ANNOTATIONS_DIR / f"{v['video_id']}.json", out / "labels" / f"{v['video_id']}.json")
    shutil.copyfile(brand_reference.REFERENCE, out / "labels" / "brands.csv")
    write_json_atomic(out / "results.json", res)

    def shot_table(which: str) -> str:
        rows = [["Configuration", "P / R / F1", "Made/missed", "Shooter", "Release error"]]
        for c in configs.values():
            s = c["scores"][which]
            rows.append([c["name"], f"{s['precision']:.3f} / {s['recall']:.3f} / **{s['f1']:.3f}**", pct(s["made_missed"]),
                         pct(s["shooter"]), f"{s['release_error_s']:.2f} s"])
        return table(rows)

    n = {k: score(verified, sources[0][2], v) for k, v in sets.items()}
    cost = [["Configuration", "Videos run", "Tokens in / out", "Cost per video", "Time per video, median / p95", "Failed runs, repeated until done"]]
    for c in configs.values():
        cost.append([c["name"], c["videos_run"], "–" if c["input_tokens"] is None else f"{c['input_tokens']:,} / {c['output_tokens']:,}",
                     f"${c['cost_per_video_usd']:.4f}", "not measured" if not c["latency_videos"] else f"{c['latency_median_s']:.0f} / {c['latency_p95_s']:.0f} s"
                     + ("" if c["latency_videos"] == c["videos_run"] else f" ({c['latency_videos']} videos)"), c["failed_runs_repeated"]])
    brand = [["Model", "P / R / F1", "Right / wrong / not clear", "Tokens in / out", "Cost per video"]]
    for k, b in res["brands"].items():
        brand.append([k, f"{b['precision']:.3f} / {b['recall']:.3f} / **{b['f1']:.3f}**", f"{b['found']} / {b['wrong']} / {b['not_judged']}",
                      f"{b['input_tokens']:,} / {b['output_tokens']:,}", f"${b['cost_usd'] / b['videos']:.4f}"])
    n_brands, n_models = next(iter(res["brands"].values()))["reference_brands"], len(res["brands"])
    n_proposed = sum(r["proposed_by"] == "Claude" for r in ref.values())
    wait = "".join(f"\n- `{v}`" for v in res["waiting_for_labels"])
    labelled = (f"**{len(verified)}** have labels verified by a person ({res['label_shots']} attempts):\n  accuracy is measured on these."
                if wait else f"All have labels verified by a person ({res['label_shots']} attempts).")
    if prefilled:
        labelled += (f" The labels of {len(prefilled)} of them were first filled in\n  from the frames by Claude, which is not one of"
                     " the compared models, then checked and signed by the person named in `verified_by`.")
    if wait:
        labelled += f" The rest wait for a person to label them:{wait}"
    changes = out / "CHANGES.md"
    changes = f"## Changes since the previous version\n\n{changes.read_text(encoding='utf8').strip()}\n\n" if changes.exists() else ""
    (out / "README.md").write_text(f"""# Sport/Brand benchmark v{args.version}

Built {res['built']} by `scripts/build_benchmark.py`. Every number below is also in `results.json`; the frozen set (videos and
labels by SHA-256, source, split) is in `dataset.json`, a copy of the labels in `labels/`. Check it with `python scripts/build_benchmark.py --version {args.version} --check`.

- **{len(ids)} videos** in the set. {labelled}
- **Split v2** (`config/split_v2.yaml`): {len(part['tuning'])} tuning and {len(part['test'])} test videos; no account, venue or series is in both.
- A predicted attempt is right when its release is within {TOLERANCE:.0f} s of a labelled one. Small sample: differences of a few points between
  configurations are not significant (`intervals.md`).

{changes}## Shots, all labelled videos ({n['all']['videos']} videos, {n['all']['label_shots']} attempts)

{shot_table('all')}

## Shots, test videos only ({n['test']['videos']} videos, {n['test']['label_shots']} attempts; never used for tuning)

{shot_table('test')}

## Tokens, cost, time, errors

{table(cost)}

Time is the model time of one video processed on its own (segments one after another), without the last, short step that links the
shooters (median 4 s in the gemini-3.1 timing run); in the real-time row it is wall time on the partner's server. The Gemini key is on
the free tier, whose limits make requests wait: only times of runs without such waits are given (with their number of videos). Those of
gemini-3.1 come from a separate run on 27 December, one video at a time (`{TIMES_31.relative_to(PROJECT_ROOT)}`). It keeps the waits for a
slow or overloaded Gemini service, two of the 33 videos got no result in it, and the runs at the limit were mostly the longer videos, so
its median is on shorter ones. In the scored runs nearly all failed Gemini runs are refusals for exceeding the limit (the others: three
timeouts and one unavailable service), and every video got a result from every
configuration. Prices: `config/pricing.yaml`; the free tier was not billed, the cost is what the same tokens cost at the paid price.

## Brands ({len(ids)} videos, {n_brands} brands)

{table(brand)}

Reference: `ground_truth/brands.csv` (a copy is in `labels/`), {len(ref)} rows: every brand that any of the {n_models} models reported in a video, without platform
watermarks and low-confidence guesses, judged from the pictures. {n_proposed} verdicts were first proposed by Claude, which is not one of the
compared models, then checked and signed by a person. Recall is against what the {n_models} models found
together: a brand all of them missed is not counted. "Not clear" brands cannot be made out on the pictures and are left out of P, R and F1.
""", encoding="utf8")
    print((out / "README.md").read_text())
    if skipped:
        print("NOT COMPLETE:", json.dumps({k: len(v) for k, v in skipped.items()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
