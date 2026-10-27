"""Write metrics.json, report.md and cost_comparison.csv from evaluation output."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..jsonio import write_json_atomic


def _v(m: dict[str, Any] | None, digits: int = 3) -> str:
    if not m or m.get("value") is None:
        return f"n/a (n={m.get('n', 0) if m else 0})"
    return f"{m['value']:.{digits}f} (n={m['n']})"


def _usd(x: float | None) -> str:
    return "n/a" if x is None else f"${x:.5f}"


CSV_FIELDS = [
    "group", "provider", "model", "mode", "prompt_version", "videos_with_predictions", "videos_evaluated",
    "predicted_shots_total", "videos_failed",
    "n_gt_shots", "detection_f1", "detection_precision", "detection_recall", "made_missed_accuracy",
    "made_missed_n", "shooter_accuracy", "release_mae_s", "ground_mae_s", "release_to_ground_mae_s",
    "zone_accuracy", "total_cost_usd_all", "cost_per_video_usd", "cost_per_gt_shot_usd",
    "cost_per_submitted_frame_usd", "cost_per_correct_outcome_usd", "input_tokens_per_video",
    "output_tokens_per_video", "input_tokens_per_submitted_frame", "submitted_frames_total",
    "avg_latency_s", "cost_status", "accuracy_status",
]


def csv_rows(metrics: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for g, d in metrics["groups"].items():
        o = d["overall"] or {}
        ca, ce = d["cost_all_requests"], d["cost_evaluated_videos"]

        def val(path: list[str]) -> Any:
            cur: Any = o
            for p in path:
                if not isinstance(cur, dict):
                    return None
                cur = cur.get(p)
            return cur.get("value") if isinstance(cur, dict) else cur

        rows.append({
            "group": g, "provider": d["provider"], "model": d["model"], "mode": d["mode"],
            "prompt_version": d["prompt_version"], "videos_with_predictions": d["videos_with_predictions"],
            "videos_evaluated": len(d["videos_evaluated"]), "n_gt_shots": o.get("n_gt_shots"),
            "predicted_shots_total": d["prediction_summary"]["predicted_shots_total"],
            "videos_failed": len(d["prediction_summary"]["videos_failed"]),
            "detection_f1": val(["detection", "f1"]), "detection_precision": val(["detection", "precision"]),
            "detection_recall": val(["detection", "recall"]),
            "made_missed_accuracy": val(["made_missed", "accuracy"]),
            "made_missed_n": (o.get("made_missed") or {}).get("accuracy", {}).get("n"),
            "shooter_accuracy": val(["shooter", "accuracy"]),
            "release_mae_s": val(["timing", "release_mae_seconds"]),
            "ground_mae_s": val(["timing", "first_ground_contact_mae_seconds"]),
            "release_to_ground_mae_s": val(["timing", "release_to_ground_mae_seconds"]),
            "zone_accuracy": val(["shooting_zone", "accuracy"]),
            "total_cost_usd_all": ca["total_cost_usd"], "cost_per_video_usd": ca["cost_per_video_usd"],
            "cost_per_gt_shot_usd": ce["cost_per_gt_shot_usd"],
            "cost_per_submitted_frame_usd": ca["cost_per_submitted_frame_usd"],
            "cost_per_correct_outcome_usd": ce["cost_per_correct_outcome_usd"],
            "input_tokens_per_video": ca["input_tokens_per_video"], "output_tokens_per_video": ca["output_tokens_per_video"],
            "input_tokens_per_submitted_frame": ca["input_tokens_per_submitted_frame"],
            "submitted_frames_total": ca["submitted_frames_total"], "avg_latency_s": ca["avg_latency_seconds"],
            "cost_status": "estimate:" + ",".join(f"{k}={v}" for k, v in ca["cost_status_counts"].items()),
            "accuracy_status": "evaluated" if d["overall"] else "blocked_no_verified_gt",
        })
    return rows


def render_markdown(metrics: dict[str, Any], gt_summary: dict[str, Any]) -> str:
    L: list[str] = []
    L.append("# Basketball Video LLM Benchmark Report\n")
    L.append(f"Generated: {metrics['generated_at']}\n")
    L.append("## Ground truth status\n")
    L.append(f"- Videos in manifest: {gt_summary['manifest_videos']}")
    L.append(f"- Annotation files: {gt_summary['annotation_files']} "
             f"(draft: {gt_summary['status_counts'].get('draft', 0)}, in_review: {gt_summary['status_counts'].get('in_review', 0)}, "
             f"verified: {gt_summary['status_counts'].get('verified', 0)})")
    L.append(f"- **Verified and valid (used for evaluation): {len(metrics['verified_videos'])}**")
    L.append(f"- Verified GT shots: {gt_summary['verified_shots']}")
    if metrics["excluded_annotations"]:
        L.append(f"- Excluded annotations: {len(metrics['excluded_annotations'])} (drafts/in-review/invalid are never scored)")
    L.append("")
    if metrics["evaluation_blocked"]:
        L.append("> **Evaluation is blocked: there is no human-verified ground truth yet.** No accuracy numbers are "
                 "reported. Usage and cost figures below (if any) describe API requests only.\n")
        L.append("Next steps:\n")
        L.append("1. Annotate shots: `streamlit run scripts/annotate_app.py` (or edit `ground_truth/annotations/*.json`).")
        L.append("2. Validate: `python scripts/validate_annotations.py`.")
        L.append("3. After human review, mark verified: `python scripts/verify_annotation.py <video_id> --by \"Your Name\"`.")
        L.append("4. Re-run `python scripts/generate_report.py`.\n")

    m = metrics["matching"]
    L.append("## Matching rules\n")
    L.append(f"- Tolerance: **{m['tolerance_seconds']} s**; shooter-label constraint: {m['require_shooter_label_match']}")
    L.append(f"- {m['algorithm']}")
    L.append("- Made/missed: uncertain predictions on made/missed GT count as incorrect; GT-uncertain shots are reported separately.")
    L.append("- Shooter accuracy: per-video best one-to-one mapping of predicted ids to GT ids (ids are video-local and arbitrary).")
    L.append("- Ground contact is an OPTIONAL annotation (balls are often caught or the landing is cut). Ground and "
             "release-to-ground metrics use only shots where the annotator observed the contact; check their `n`.")
    L.append("- Every metric shows its sample count `n`; `n/a` means no valid samples (never reported as 0).\n")

    if not metrics["groups"]:
        L.append("## Results\n\nNo predictions found in `benchmark_results/predictions.jsonl`. Run "
                 "`python scripts/run_benchmark.py --mode sampled_frames --dry-run` first, then a real run.\n")
    for g, d in metrics["groups"].items():
        L.append(f"## {d['provider']} / {d['model']} / mode=`{d['mode']}` / prompt {d['prompt_version']}\n")
        L.append(f"Sampling: `{d['sampling']}`\n")
        L.append(f"- Videos with predictions: {d['videos_with_predictions']}; evaluated against verified GT: {len(d['videos_evaluated'])}")
        if d["videos_missing_or_failed"]:
            L.append(f"- Verified videos not evaluated: {d['videos_missing_or_failed']}")
        if d["videos_predicted_without_verified_gt"]:
            L.append(f"- Predicted videos without verified GT (not scored): {len(d['videos_predicted_without_verified_gt'])}")
        o = d["overall"]
        if o:
            det, mm, tm = o["detection"], o["made_missed"], o["timing"]
            L.append("\n### Accuracy (vs. human-verified GT)\n")
            L.append("| Metric | Value (n) |\n|---|---|")
            L.append(f"| Shot detection precision | {_v(det['precision'])} |")
            L.append(f"| Shot detection recall | {_v(det['recall'])} |")
            L.append(f"| Shot detection F1 | {_v(det['f1'])} |")
            L.append(f"| Made/missed accuracy | {_v(mm['accuracy'])} |")
            L.append(f"| Made/missed accuracy (answered only) | {_v(mm['accuracy_on_answered'])} |")
            L.append(f"| Made/missed macro F1 | {_v(mm['macro_f1'])} |")
            for c in ("made", "missed"):
                pc = mm["per_class"][c]
                L.append(f"| {c}: precision / recall | {_v(pc['precision'])} / {_v(pc['recall'])} |")
            L.append(f"| Shooter accuracy | {_v(o['shooter']['accuracy'])} |")
            L.append(f"| Release MAE (s) | {_v(tm['release_mae_seconds'])} |")
            L.append(f"| Release bias (pred − GT, s; + = late) | {_v(tm['release_bias_seconds'])} |")
            L.append(f"| First-ground-contact MAE (s) *(optional field)* | {_v(tm['first_ground_contact_mae_seconds'])} |")
            L.append(f"| Release-to-ground MAE (s) *(optional field)* | {_v(tm['release_to_ground_mae_seconds'])} |")
            L.append(f"| GT shots with observed ground contact | {_v(tm['gt_ground_contact_coverage'])} |")
            L.append(f"| Shooting-zone accuracy | {_v(o['shooting_zone']['accuracy'])} |")
            L.append(f"| Made/missed abstention rate | {_v(o['abstention']['made_missed_uncertain'])} |")
            L.append("")
            L.append(f"- TP/FP/FN: {det['tp']}/{det['fp']}/{det['fn']}; unmatched GT: {d['unmatched_gt_events']}; "
                     f"unmatched predictions: {d['unmatched_predictions']}")
            L.append(f"- GT-uncertain matched shots (excluded from made/missed): {mm['gt_uncertain_matched']}")
            if tm["prediction_missing_when_gt_present"]:
                L.append(f"- Prediction gave null where GT has a value: {tm['prediction_missing_when_gt_present']}")
            if d["excluded_events"]:
                L.append(f"- Excluded/unscorable events: {len(d['excluded_events'])} (see metrics.json)")
            sw = d.get("tolerance_sweep") or {}
            if sw:
                L.append("\nDetection vs. matching tolerance (sensitivity check; primary metrics use "
                         f"{metrics['matching']['tolerance_seconds']} s):\n")
                L.append("| Tolerance (s) | TP/FP/FN | Precision | Recall | F1 |\n|---|---|---|---|---|")
                for tol, r in sw.items():
                    L.append(f"| {tol} | {r['tp']}/{r['fp']}/{r['fn']} | {_v(r['precision'])} | {_v(r['recall'])} | {_v(r['f1'])} |")
            if len(d.get("per_sport") or {}) > 1 or any(sp != "basketball" for sp in (d.get("per_sport") or {})):
                L.append("\nPer sport (GT sport of the video):\n\n| Sport | Videos | GT attempts | Precision | Recall | F1 | Made/missed acc. |\n|---|---|---|---|---|---|---|")
                for sp, sd in d["per_sport"].items():
                    L.append(f"| {sp} | {len(sd['videos'])} | {sd['n_gt_shots']} | {_v(sd['detection']['precision'])} | "
                             f"{_v(sd['detection']['recall'])} | {_v(sd['detection']['f1'])} | {_v(sd['made_missed']['accuracy'])} |")
            si = d.get("sport_identification") or {}
            if si.get("accuracy", {}).get("n"):
                L.append(f"\n- Sport identification accuracy: {_v(si['accuracy'])}; confusions: {si['confusions'] or 'none'}")
            if d["per_zone"]:
                L.append("\nPer shooting zone (GT zone):\n\n| Zone | GT shots | Recall | Made/missed acc. |\n|---|---|---|---|")
                for z, zd in d["per_zone"].items():
                    L.append(f"| {z} | {zd['n_gt_shots']} | {_v(zd['recall'])} | {_v(zd['made_missed_accuracy'])} |")
            L.append("\nPer video:\n\n| Video | GT shots | Det. F1 | Made/missed acc. | Release MAE |\n|---|---|---|---|---|")
            for vid, vd in d["per_video"].items():
                L.append(f"| {vid} | {vd['n_gt_shots']} | {_v(vd['detection']['f1'])} | {_v(vd['made_missed']['accuracy'])} | "
                         f"{_v(vd['timing']['release_mae_seconds'])} |")
        c = d["cost_all_requests"]
        ce = d["cost_evaluated_videos"]
        L.append("\n### Usage and cost (ESTIMATES from provider-reported tokens x config/pricing.yaml; not an invoice)\n")
        L.append("| Item | Value |\n|---|---|")
        L.append(f"| Requests | {c['n_requests']} (cache hits: {c['cache_hits']}) |")
        L.append(f"| Cost status | {c['cost_status_counts']} |")
        L.append(f"| Total estimated cost | {_usd(c['total_cost_usd'])}"
                 + (f" (partial: {_usd(c['total_cost_usd_partial'])})" if c["total_cost_usd_partial"] else "") + " |")
        L.append(f"| Cost per video | {_usd(c['cost_per_video_usd'])} |")
        L.append(f"| Cost per submitted frame | {_usd(c['cost_per_submitted_frame_usd'])} |")
        L.append(f"| Cost per verified GT shot (evaluated videos) | {_usd(ce['cost_per_gt_shot_usd'])} |")
        L.append(f"| Cost per correctly classified shot | {_usd(ce['cost_per_correct_outcome_usd'])} |")
        L.append(f"| Input / output tokens per video | {c['input_tokens_per_video']} / {c['output_tokens_per_video']} |")
        L.append(f"| Input tokens per submitted frame (incl. text prompt) | {c['input_tokens_per_submitted_frame']} |")
        L.append(f"| Modality input tokens (provider-reported) | {c['modality_input_tokens_total'] or 'not reported'} |")
        L.append(f"| Submitted frames | {c['submitted_frames_total'] if c['submitted_frames_total'] is not None else 'n/a (provider-side sampling)'} |")
        L.append(f"| Avg latency per video | {c['avg_latency_seconds']} s |")
        if c["possible_duplicate_charges"]:
            L.append(f"| Requests possibly billed twice (retried after unknown outcome) | {c['possible_duplicate_charges']} |")
        L.append("")

    if len(metrics["groups"]) > 1:
        L.extend(render_comparison(metrics))
    L.append("## Caveats\n")
    L.append("- Small sample: no statistical significance is claimed. Treat differences between modes/models as indicative only.")
    L.append("- Sampled frames are discontinuous; timestamp precision is bounded by the sampling interval.")
    L.append("- Native video: the provider samples frames itself (configured fps); it does not see every original frame.")
    L.append("- Event-focused sampling is EXPERIMENTAL (motion heuristic, may miss shots; selection bias possible).")
    L.append("- Costs are estimates from provider-reported token usage and manually maintained prices; final invoices may differ.")
    return "\n".join(L) + "\n"


def _short(g: str, d: dict[str, Any]) -> str:
    extra = [d["mode"], d["prompt_version"]]
    iv = (d.get("sampling") or {}).get("interval_seconds")
    if iv:
        extra.append(f"{iv}s/frame")
    eff = (d.get("inference_settings") or {}).get("reasoning_effort")
    if eff:
        extra.append(f"effort={eff}")
    rep = (d.get("inference_settings") or {}).get("repeat")
    if rep:
        extra.append(f"repeat {rep}")
    return f"{d['provider']}/{d['model']} ({', '.join(extra)})"


def render_comparison(metrics: dict[str, Any]) -> list[str]:
    groups = metrics["groups"]
    L = ["## Model / mode comparison\n"]
    if metrics["evaluation_blocked"]:
        L.append("> No verified ground truth: the tables below compare **what the models predicted and what it cost**. "
                 "They do not show which model is more accurate.\n")
    L.append("| Model (mode) | Videos ok / failed | Predicted shots | made / missed / uncertain | Det. F1 vs GT | "
             "Made/missed acc. vs GT | Est. total cost | Cost / video | In / out tokens per video | Avg latency (s) |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for g, d in groups.items():
        ps, c, o = d["prediction_summary"], d["cost_all_requests"], d["overall"]
        od = ps["outcome_distribution"]
        L.append(f"| {_short(g, d)} | {ps['videos_ok']} / {len(ps['videos_failed'])} | {ps['predicted_shots_total']} | "
                 f"{od.get('made', 0)} / {od.get('missed', 0)} / {od.get('uncertain', 0)} | "
                 f"{_v(o['detection']['f1']) if o else 'blocked'} | {_v(o['made_missed']['accuracy']) if o else 'blocked'} | "
                 f"{_usd(c['total_cost_usd'])} | {_usd(c['cost_per_video_usd'])} | "
                 f"{c['input_tokens_per_video']} / {c['output_tokens_per_video']} | {c['avg_latency_seconds']} |")
    names = list(groups)
    videos = sorted({v for d in groups.values() for v in d["prediction_summary"]["predicted_shots_per_video"]}
                    | {v for d in groups.values() for v in d["prediction_summary"]["videos_failed"]})
    if videos:
        L.append("\nPredicted shots per video (`err` = request failed or invalid output):\n")
        L.append("| Video | " + " | ".join(_short(g, groups[g]) for g in names) + " |")
        L.append("|---|" + "---|" * len(names))
        for v in videos:
            cells = []
            for g in names:
                ps = groups[g]["prediction_summary"]
                cells.append(str(ps["predicted_shots_per_video"][v]) if v in ps["predicted_shots_per_video"]
                             else "err" if v in ps["videos_failed"] else "-")
            L.append(f"| {v} | " + " | ".join(cells) + " |")
    if metrics.get("model_agreement"):
        L.append(f"\nPairwise agreement (same matching rule, tolerance {metrics['matching']['tolerance_seconds']} s). "
                 "**Agreement is not accuracy:** two models can agree and both be wrong.\n")
        L.append("| A | B | Common videos | Matched shots | Only A | Only B | Shot overlap F1 | Outcome agreement | Mean release diff (s) |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for a in metrics["model_agreement"]:
            L.append(f"| {_short(a['group_a'], groups[a['group_a']])} | {_short(a['group_b'], groups[a['group_b']])} | "
                     f"{a['common_videos']} | {a['matched_shots']} | {a['only_in_a']} | {a['only_in_b']} | "
                     f"{_v(a['shot_overlap_f1'])} | {_v(a['outcome_agreement'])} | {_v(a['release_mean_abs_diff_seconds'])} |")
    L.append("\nAll models in a comparison should use the same sampling config (frames are identical when it matches); "
             "see the `Sampling:` line of each section. Machine-readable rows: `cost_comparison.csv`.\n")
    return L


def write_reports(metrics: dict[str, Any], gt_summary: dict[str, Any], out_dir: Path) -> None:
    metrics = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ground_truth": gt_summary, **metrics}
    write_json_atomic(out_dir / "metrics.json", metrics)
    (out_dir / "report.md").write_text(render_markdown(metrics, gt_summary), encoding="utf-8")
    with open(out_dir / "cost_comparison.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        w.writeheader()
        for r in csv_rows(metrics):
            w.writerow(r)
