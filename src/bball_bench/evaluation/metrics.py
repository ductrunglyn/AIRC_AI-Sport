"""Deterministic evaluation of predictions against VERIFIED ground truth, plus usage/cost aggregation.

Every metric is reported as {"value": float | None, "n": int}; value is None when there are no valid samples.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Iterable

from .matching import best_shooter_mapping, match_shots

OUTCOME_CLASSES = ("made", "missed")


def metric(num: float | None, n: int) -> dict[str, Any]:
    return {"value": None if n == 0 or num is None else round(num, 4), "n": n}


def ratio(a: float, b: float) -> dict[str, Any]:
    return {"value": round(a / b, 4) if b else None, "n": int(b)}


def mae(errors: list[float]) -> dict[str, Any]:
    return {"value": round(sum(errors) / len(errors), 4) if errors else None, "n": len(errors)}


@dataclass
class Item:
    """One verified GT shot (scorable) with its matched prediction (or None)."""
    video_id: str
    gt: dict[str, Any]
    pred: dict[str, Any] | None
    dt: float | None
    shooter_correct: bool | None = None   # filled after per-video shooter mapping; None = GT shooter unknown


def group_key(rec: dict[str, Any]) -> str:
    """Runs are comparable only if provider, model, mode, prompt, sampling AND inference settings all match."""
    from ..jsonio import stable_hash

    inf = rec.get("inference_settings") or {}
    return (f"{rec['provider']}/{rec['model']}/{rec['mode']}/{rec['prompt_version']}/{rec.get('sampling_key', '')}"
            f"/inf-{stable_hash(inf, 6)}")


def select_latest(predictions: Iterable[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """{group: {video_id: record}} - latest successful record per video, else the latest failure."""
    out: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for rec in predictions:
        g, vid = group_key(rec), rec["video_id"]
        cur = out[g].get(vid)
        ok = rec.get("status") == "ok"
        if cur is None or (ok and cur.get("status") != "ok") or (ok == (cur.get("status") == "ok") and rec["created_at"] >= cur["created_at"]):
            out[g][vid] = rec
    return out


# ---------------------------------------------------------------- accuracy

def detection(items: list[Item], fp: int) -> dict[str, Any]:
    tp = sum(1 for it in items if it.pred is not None)
    fn = len(items) - tp
    p = ratio(tp, tp + fp)
    r = ratio(tp, tp + fn)
    # F1 = 2TP / (2TP + FP + FN): defined whenever there is any GT shot or prediction (precision may be undefined)
    f1 = 2 * tp / (2 * tp + fp + fn) if (tp + fp + fn) else None
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r,
            "f1": {"value": None if f1 is None else round(f1, 4), "n": tp + fp + fn}}


def outcome(items: list[Item]) -> dict[str, Any]:
    matched = [it for it in items if it.pred is not None]
    decisive = [it for it in matched if it.gt["made_missed"] in OUTCOME_CLASSES]
    gt_uncertain = [it for it in matched if it.gt["made_missed"] == "uncertain"]
    n = len(decisive)
    correct = sum(1 for it in decisive if it.pred["made_missed"] == it.gt["made_missed"])
    answered = [it for it in decisive if it.pred["made_missed"] in OUTCOME_CLASSES]
    per_class, f1s = {}, []
    for c in OUTCOME_CLASSES:
        tp = sum(1 for it in decisive if it.gt["made_missed"] == c and it.pred["made_missed"] == c)
        pred_c = sum(1 for it in decisive if it.pred["made_missed"] == c)
        gt_c = sum(1 for it in decisive if it.gt["made_missed"] == c)
        prec, rec = ratio(tp, pred_c), ratio(tp, gt_c)
        if gt_c or pred_c:
            pv, rv = prec["value"] or 0.0, rec["value"] or 0.0
            f1s.append(0.0 if pv + rv == 0 else 2 * pv * rv / (pv + rv))
        per_class[c] = {"precision": prec, "recall": rec, "gt_count": gt_c, "predicted_count": pred_c}
    return {
        "accuracy": ratio(correct, n),
        "accuracy_on_answered": ratio(sum(1 for it in answered if it.pred["made_missed"] == it.gt["made_missed"]), len(answered)),
        "macro_f1": metric(sum(f1s) / len(f1s) if f1s else None, n),
        "per_class": per_class,
        "prediction_abstention_rate": ratio(n - len(answered), n),
        "gt_uncertain_matched": {"n": len(gt_uncertain),
                                 "predicted_distribution": dict(Counter(it.pred["made_missed"] for it in gt_uncertain))},
        "rule": "uncertain predictions on made/missed GT count as incorrect in `accuracy`; GT-uncertain shots are excluded",
    }


def shooter_mapping(vitems: list[Item]) -> dict[str, str]:
    """Best one-to-one mapping predicted shooter id -> GT shooter id for one video, from matched attempts."""
    pairs = [(it.gt["shooter_id"], it.pred["shooter_id"]) for it in vitems
             if it.pred is not None and it.gt["shooter_id"] is not None and it.pred.get("shooter_id") is not None]
    return best_shooter_mapping(pairs)


def assign_shooter_correctness(items: list[Item]) -> None:
    """Per video, map predicted shooter ids to GT ids (best one-to-one), then mark each item."""
    by_video: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        by_video[it.video_id].append(it)
    for vitems in by_video.values():
        mapping = shooter_mapping(vitems)
        for it in vitems:
            if it.pred is None or it.gt["shooter_id"] is None:
                it.shooter_correct = None
            else:
                p = it.pred.get("shooter_id")
                it.shooter_correct = p is not None and mapping.get(p) == it.gt["shooter_id"]


def shooter(items: list[Item]) -> dict[str, Any]:
    scored = [it for it in items if it.shooter_correct is not None]
    abstain = sum(1 for it in scored if it.pred.get("shooter_id") is None)
    return {"accuracy": ratio(sum(1 for it in scored if it.shooter_correct), len(scored)),
            "prediction_abstentions": abstain,
            "rule": "per-video best one-to-one mapping of predicted to GT shooter ids; null predictions count as incorrect"}


def timing(items: list[Item]) -> dict[str, Any]:
    rel, gnd, rtg, rel_signed = [], [], [], []
    missing = Counter()
    for it in items:
        if it.pred is None:
            continue
        g, p = it.gt, it.pred
        if g["release_seconds"] is not None:
            if p.get("release_seconds") is None:
                missing["release"] += 1
            else:
                rel.append(abs(g["release_seconds"] - p["release_seconds"]))
                rel_signed.append(p["release_seconds"] - g["release_seconds"])
        if g["ground_contact_status"] == "observed" and g["first_ground_contact_seconds"] is not None:
            if p.get("first_ground_contact_seconds") is None:
                missing["first_ground_contact"] += 1
            else:
                gnd.append(abs(g["first_ground_contact_seconds"] - p["first_ground_contact_seconds"]))
        if g["release_to_ground_seconds"] is not None:
            if p.get("release_to_ground_seconds") is None:
                missing["release_to_ground"] += 1
            else:
                rtg.append(abs(g["release_to_ground_seconds"] - p["release_to_ground_seconds"]))
    gt_ground = sum(1 for it in items if it.gt["ground_contact_status"] == "observed"
                    and it.gt["first_ground_contact_seconds"] is not None)
    bias = {"value": round(sum(rel_signed) / len(rel_signed), 4) if rel_signed else None, "n": len(rel_signed)}
    return {"release_mae_seconds": mae(rel), "release_bias_seconds": bias,
            "first_ground_contact_mae_seconds": mae(gnd),
            "gt_ground_contact_coverage": ratio(gt_ground, len(items)),
            "release_to_ground_mae_seconds": mae(rtg),
            "prediction_missing_when_gt_present": dict(missing),
            "rule": "MAE only over matched pairs where both GT and prediction have the value; GT ground only if status=observed"}


def zone(items: list[Item]) -> dict[str, Any]:
    scored = [it for it in items if it.pred is not None and it.gt["shooting_zone"] != "unknown"]
    return {"accuracy": ratio(sum(1 for it in scored if it.pred.get("shooting_zone") == it.gt["shooting_zone"]), len(scored)),
            "rule": "GT zone 'unknown' excluded; predicted 'unknown' counts as incorrect"}


def abstention(items: list[Item]) -> dict[str, Any]:
    m = [it.pred for it in items if it.pred is not None]
    n = len(m)
    return {
        "made_missed_uncertain": ratio(sum(1 for p in m if p["made_missed"] == "uncertain"), n),
        "shooter_unknown": ratio(sum(1 for p in m if p.get("shooter_id") is None), n),
        "zone_unknown": ratio(sum(1 for p in m if p.get("shooting_zone") == "unknown"), n),
        "release_null": ratio(sum(1 for p in m if p.get("release_seconds") is None), n),
        "ground_not_observed": ratio(sum(1 for p in m if p.get("ground_contact_status") != "observed"), n),
    }


def accuracy_block(items: list[Item], fp: int) -> dict[str, Any]:
    return {"n_gt_shots": len(items), "detection": detection(items, fp), "made_missed": outcome(items),
            "shooter": shooter(items), "timing": timing(items), "shooting_zone": zone(items),
            "abstention": abstention(items)}


def person_tally(gt_shots: list[dict[str, Any]], pred_shots: list[dict[str, Any]], vitems: list[Item]) -> dict[str, Any]:
    """Per-person scoreboard for one video: GT vs model attempts and made counts.

    Predicted attempts are attributed to a GT person through the video's best one-to-one shooter mapping; this
    includes predictions that matched no GT attempt (they inflate that person's model counts, as they would in a
    real scoreboard). Predictions whose shooter maps to nobody are counted as `unattributed`.
    """
    mapping = shooter_mapping(vitems)
    persons: dict[str, dict[str, Any]] = {}
    for s in gt_shots:
        pid = s["shooter_id"]
        if pid is None:
            continue
        p = persons.setdefault(pid, {"label": s["shooter_label"], "gt_attempts": 0, "gt_made": 0, "gt_missed": 0,
                                     "pred_attempts": 0, "pred_made": 0, "detected": 0, "outcome_correct": 0,
                                     "outcome_n": 0})
        p["gt_attempts"] += 1
        p["gt_made"] += s["made_missed"] == "made"
        p["gt_missed"] += s["made_missed"] == "missed"
    unattributed = 0
    for s in pred_shots:
        gid = mapping.get(s.get("shooter_id")) if s.get("shooter_id") is not None else None
        if gid in persons:
            persons[gid]["pred_attempts"] += 1
            persons[gid]["pred_made"] += s.get("made_missed") == "made"
        else:
            unattributed += 1
    for it in vitems:
        pid = it.gt["shooter_id"]
        if pid not in persons or it.pred is None:
            continue
        persons[pid]["detected"] += 1
        if it.gt["made_missed"] in OUTCOME_CLASSES:
            persons[pid]["outcome_n"] += 1
            persons[pid]["outcome_correct"] += it.pred["made_missed"] == it.gt["made_missed"]
    winner = None
    # head-to-head only: at least two people with >= 2 attempts each (one-shot "rate strangers" clips have no winner)
    if sum(1 for p in persons.values() if p["gt_attempts"] >= 2) >= 2:
        best_gt = max(p["gt_made"] for p in persons.values())
        best_pred = max(p["pred_made"] for p in persons.values())
        gt_w = sorted(k for k, p in persons.items() if p["gt_made"] == best_gt)
        pred_w = sorted(k for k, p in persons.items() if p["pred_made"] == best_pred)
        winner = {"gt": gt_w, "pred": pred_w, "correct": gt_w == pred_w}
    return {"mapping": mapping, "persons": persons, "unattributed_pred_attempts": unattributed, "winner": winner}


def person_summary(tallies: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-person scoreboards over videos (persons are video-local)."""
    rows = [p for t in tallies.values() for p in t["persons"].values()]
    winners = [t["winner"] for t in tallies.values() if t["winner"]]
    return {
        "n_persons": len(rows),
        "made_count_mae": mae([abs(p["pred_made"] - p["gt_made"]) for p in rows]),
        "attempt_count_mae": mae([abs(p["pred_attempts"] - p["gt_attempts"]) for p in rows]),
        "made_count_exact": ratio(sum(1 for p in rows if p["pred_made"] == p["gt_made"]), len(rows)),
        "person_recall": ratio(sum(p["detected"] for p in rows), sum(p["gt_attempts"] for p in rows)),
        "person_outcome_accuracy": ratio(sum(p["outcome_correct"] for p in rows), sum(p["outcome_n"] for p in rows)),
        "winner_accuracy": ratio(sum(1 for w in winners if w["correct"]), len(winners)),
        "rule": "persons = GT shooter ids per video; model attempts attributed via best one-to-one id mapping; "
                "winner = person(s) with most made attempts (ties kept as a set), only in head-to-head videos "
                "(>= 2 people with >= 2 attempts each)",
    }


# ---------------------------------------------------------------- cost

def cost_block(usage_recs: list[dict[str, Any]], n_gt_shots: int | None, n_correct_outcomes: int | None) -> dict[str, Any]:
    n = len(usage_recs)
    statuses = Counter(u.get("cost", {}).get("status") for u in usage_recs)
    costs = [u["cost"]["total_cost_usd"] for u in usage_recs if u.get("cost", {}).get("total_cost_usd") is not None]
    complete = n > 0 and len(costs) == n
    total = round(sum(costs), 6) if complete else None
    ins = [u["usage"]["input_tokens_total"] for u in usage_recs if u.get("usage", {}).get("input_tokens_total") is not None]
    outs = [u["usage"]["output_tokens_total"] for u in usage_recs if u.get("usage", {}).get("output_tokens_total") is not None]
    frames = [u.get("submitted_frames") for u in usage_recs]
    frames_known = n > 0 and all(f is not None for f in frames)
    total_frames = sum(frames) if frames_known else None
    lat = [u["latency_seconds"] for u in usage_recs if u.get("latency_seconds") is not None]
    modality: Counter = Counter()
    for u in usage_recs:
        for k, v in (u.get("usage", {}).get("modality_input_tokens") or {}).items():
            modality[k] += v
    return {
        "n_requests": n,
        "cost_status_counts": dict(statuses),
        "cost_is_estimate": True,
        "total_cost_usd": total,
        "total_cost_usd_partial": round(sum(costs), 6) if costs and not complete else None,
        "cost_per_video_usd": round(total / n, 6) if total is not None else None,
        "cost_per_gt_shot_usd": round(total / n_gt_shots, 6) if total is not None and n_gt_shots else None,
        "cost_per_submitted_frame_usd": round(total / total_frames, 8) if total is not None and total_frames else None,
        "cost_per_correct_outcome_usd": round(total / n_correct_outcomes, 6) if total is not None and n_correct_outcomes else None,
        "input_tokens_total": sum(ins) if len(ins) == n and n else None,
        "output_tokens_total": sum(outs) if len(outs) == n and n else None,
        "input_tokens_per_video": round(sum(ins) / len(ins), 1) if ins else None,
        "output_tokens_per_video": round(sum(outs) / len(outs), 1) if outs else None,
        "input_tokens_per_submitted_frame": (round(sum(ins) / total_frames, 1)
                                             if total_frames and len(ins) == n else None),
        "input_tokens_per_frame_note": "includes the text prompt; only for frame-based modes with full usage",
        "modality_input_tokens_total": dict(modality) or None,
        "submitted_frames_total": total_frames,
        "avg_latency_seconds": round(sum(lat) / len(lat), 3) if lat else None,
        "cache_hits": sum(1 for u in usage_recs if u.get("cache_hit")),
        "possible_duplicate_charges": sum(1 for u in usage_recs if u.get("possible_duplicate_charge")),
    }


# ---------------------------------------------------------------- driver

def evaluate(verified: dict[str, dict[str, Any]], excluded_annotations: dict[str, str],
             predictions: list[dict[str, Any]], usage: list[dict[str, Any]], tolerance: float,
             require_label_match: bool = False) -> dict[str, Any]:
    latest = select_latest(predictions)
    usage_by = {(u["run_id"], u["video_id"], u["cache_key"]): u for u in usage}
    groups_out = {}
    for g, by_video in sorted(latest.items()):
        items: list[Item] = []
        fp_by_video: dict[str, int] = {}
        excluded_events: list[dict[str, Any]] = []
        missing_videos: dict[str, str] = {}
        evaluated_videos: list[str] = []
        for vid, ann in sorted(verified.items()):
            rec = by_video.get(vid)
            if rec is None:
                missing_videos[vid] = "no prediction in this group"
                continue
            if rec.get("status") != "ok":
                missing_videos[vid] = f"prediction status={rec.get('status')}"
                continue
            evaluated_videos.append(vid)
            gt, pred = ann["shots"], rec["prediction"]["shots"]
            m = match_shots(gt, pred, tolerance, require_label_match)
            matched = {i: (j, dt) for i, j, dt in m.pairs}
            for i in m.unscorable_gt:
                excluded_events.append({"video_id": vid, "shot_id": gt[i]["shot_id"],
                                        "reason": "GT shot has no release/attempt_start timestamp"})
            for i, s in enumerate(gt):
                if i in m.unscorable_gt:
                    continue
                j_dt = matched.get(i)
                items.append(Item(vid, s, pred[j_dt[0]] if j_dt else None, j_dt[1] if j_dt else None))
            fp_by_video[vid] = len(m.unmatched_pred)
            if m.unanchored_pred:
                excluded_events.append({"video_id": vid, "prediction_count": len(m.unanchored_pred),
                                        "reason": "predictions without release/attempt_start (counted as unmatched predictions)"})
        assign_shooter_correctness(items)
        fp_total = sum(fp_by_video.values())
        sport_of = {vid: verified[vid].get("sport", "basketball") for vid in evaluated_videos}
        per_sport = {}
        for sp in sorted(set(sport_of.values())):
            vids = [vid for vid in evaluated_videos if sport_of[vid] == sp]
            block = accuracy_block([it for it in items if it.video_id in vids], sum(fp_by_video[vid] for vid in vids))
            per_sport[sp] = {"videos": vids, **block}
        sport_pairs = [(sport_of[vid], (by_video[vid]["prediction"] or {}).get("sport")) for vid in evaluated_videos]
        sport_pairs = [(g, p_) for g, p_ in sport_pairs if p_ is not None]
        sport_identification = {
            "accuracy": ratio(sum(1 for g, p_ in sport_pairs if g == p_), len(sport_pairs)),
            "confusions": dict(Counter(f"{g}->{p_}" for g, p_ in sport_pairs if g != p_)),
            "rule": "per video, GT sport vs predicted `sport` (prompt v1.3+ only)",
        }
        overall = accuracy_block(items, fp_total) if evaluated_videos else None

        per_video = {vid: accuracy_block([it for it in items if it.video_id == vid], fp_by_video[vid])
                     for vid in evaluated_videos}
        per_zone = {}
        for z in sorted({it.gt["shooting_zone"] for it in items}):
            zi = [it for it in items if it.gt["shooting_zone"] == z]
            per_zone[z] = {"n_gt_shots": len(zi), "recall": ratio(sum(1 for it in zi if it.pred), len(zi)),
                           "made_missed_accuracy": outcome(zi)["accuracy"]}
        tallies = {}
        for vid in evaluated_videos:
            tallies[vid] = person_tally(verified[vid]["shots"], by_video[vid]["prediction"]["shots"],
                                        [it for it in items if it.video_id == vid])
        per_shooter = {}
        for key in sorted({f"{it.video_id}:{it.gt['shooter_id']}" for it in items if it.gt["shooter_id"]}):
            si = [it for it in items if f"{it.video_id}:{it.gt['shooter_id']}" == key]
            per_shooter[key] = {"n_gt_shots": len(si), "recall": ratio(sum(1 for it in si if it.pred), len(si)),
                                "made_missed_accuracy": outcome(si)["accuracy"], "shooter_accuracy": shooter(si)["accuracy"]}

        # cost: all selected requests in the group (incl. videos without verified GT), and evaluated subset
        sel_usage = [usage_by[(r["run_id"], r["video_id"], r["cache_key"])] for r in by_video.values()
                     if (r["run_id"], r["video_id"], r["cache_key"]) in usage_by]
        eval_usage = [u for u in sel_usage if u["video_id"] in evaluated_videos]
        n_correct = None
        if overall:
            mm = overall["made_missed"]
            n_correct = int(round((mm["accuracy"]["value"] or 0) * mm["accuracy"]["n"]))
        first = next(iter(by_video.values()))
        groups_out[g] = {
            "provider": first["provider"], "model": first["model"], "mode": first["mode"],
            "inference_settings": first.get("inference_settings"),
            "prompt_version": first["prompt_version"], "sampling": first.get("sampling"),
            "videos_with_predictions": len(by_video),
            "videos_evaluated": evaluated_videos,
            "videos_missing_or_failed": missing_videos,
            "videos_predicted_without_verified_gt": sorted(set(by_video) - set(verified)),
            "excluded_events": excluded_events,
            "unmatched_gt_events": sum(1 for it in items if it.pred is None),
            "unmatched_predictions": fp_total,
            "overall": overall,
            "per_video": per_video,
            "per_zone": per_zone,
            "per_sport": per_sport,
            "sport_identification": sport_identification,
            "per_shooter": per_shooter,
            "per_person": tallies,
            "per_person_summary": person_summary(tallies) if evaluated_videos else None,
            "cost_all_requests": cost_block(sel_usage, None, None),
            "cost_evaluated_videos": cost_block(eval_usage, len(items) if overall else None, n_correct),
            "prediction_summary": prediction_summary(by_video),
            "tolerance_sweep": tolerance_sweep(verified, by_video, evaluated_videos, require_label_match),
        }
    return {
        "evaluation_blocked": not verified,
        "verified_videos": sorted(verified),
        "excluded_annotations": excluded_annotations,
        "matching": {"tolerance_seconds": tolerance, "require_shooter_label_match": require_label_match,
                     "algorithm": "greedy one-to-one by ascending |anchor_gt - anchor_pred|; anchor = release_seconds "
                                  "else attempt_start_seconds; shooter ids never used for matching"},
        "groups": groups_out,
        "model_agreement": model_agreement(latest, tolerance),
    }


def tolerance_sweep(verified: dict[str, dict[str, Any]], by_video: dict[str, dict[str, Any]], videos: list[str],
                    require_label_match: bool, tolerances: tuple[float, ...] = (0.5, 1.0, 1.5, 2.0)) -> dict[str, Any]:
    """Detection metrics at several matching tolerances (same for every model) - a sensitivity check, not a
    way to pick the most flattering tolerance. The primary metrics always use the configured tolerance."""
    out = {}
    for tol in tolerances:
        tp = fp = fn = 0
        for vid in videos:
            gt, pred = verified[vid]["shots"], by_video[vid]["prediction"]["shots"]
            m = match_shots(gt, pred, tol, require_label_match)
            tp += len(m.pairs)
            fp += len(m.unmatched_pred)
            fn += len(m.unmatched_gt)
        out[str(tol)] = {"tp": tp, "fp": fp, "fn": fn, "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
                         "f1": {"value": round(2 * tp / (2 * tp + fp + fn), 4) if (tp + fp + fn) else None, "n": tp + fp + fn}}
    return out


# ---------------------------------------------------------------- GT-free comparison (NOT accuracy)

def prediction_summary(by_video: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Descriptive statistics of what a group predicted. Needs no ground truth and says nothing about accuracy."""
    ok = {v: r for v, r in by_video.items() if r.get("status") == "ok"}
    shots = [s for r in ok.values() for s in r["prediction"]["shots"]]
    n = len(shots)
    return {
        "videos_ok": len(ok),
        "videos_failed": {v: r.get("status") for v, r in by_video.items() if r.get("status") != "ok"},
        "predicted_shots_total": n,
        "predicted_shots_per_video": {v: len(r["prediction"]["shots"]) for v, r in sorted(ok.items())},
        "outcome_distribution": dict(Counter(s["made_missed"] for s in shots)),
        "zone_distribution": dict(Counter(s.get("shooting_zone") for s in shots)),
        "ground_status_distribution": dict(Counter(s.get("ground_contact_status") for s in shots)),
        "release_timestamp_given": ratio(sum(1 for s in shots if s.get("release_seconds") is not None), n),
        "shooter_id_given": ratio(sum(1 for s in shots if s.get("shooter_id") is not None), n),
    }


def model_agreement(latest: dict[str, dict[str, dict[str, Any]]], tolerance: float) -> list[dict[str, Any]]:
    """Pairwise agreement between groups on the videos both analyzed successfully.

    Uses the same one-to-one temporal matching as the GT evaluation. Agreement is NOT accuracy:
    two models can agree and both be wrong.
    """
    groups = sorted(latest)
    out = []
    for a_i, a in enumerate(groups):
        for b in groups[a_i + 1:]:
            common = sorted(v for v in set(latest[a]) & set(latest[b])
                            if latest[a][v].get("status") == "ok" and latest[b][v].get("status") == "ok")
            matched = only_a = only_b = both_decisive = outcome_agree = 0
            rel_diffs: list[float] = []
            for v in common:
                sa, sb = latest[a][v]["prediction"]["shots"], latest[b][v]["prediction"]["shots"]
                m = match_shots(sa, sb, tolerance)
                matched += len(m.pairs)
                only_a += len(m.unmatched_gt) + len(m.unscorable_gt)
                only_b += len(m.unmatched_pred)
                for i, j, _dt in m.pairs:
                    oa, ob = sa[i]["made_missed"], sb[j]["made_missed"]
                    if oa in OUTCOME_CLASSES and ob in OUTCOME_CLASSES:
                        both_decisive += 1
                        outcome_agree += oa == ob
                    if sa[i].get("release_seconds") is not None and sb[j].get("release_seconds") is not None:
                        rel_diffs.append(abs(sa[i]["release_seconds"] - sb[j]["release_seconds"]))
            out.append({
                "group_a": a, "group_b": b, "common_videos": len(common),
                "matched_shots": matched, "only_in_a": only_a, "only_in_b": only_b,
                "shot_overlap_f1": ratio(2 * matched, 2 * matched + only_a + only_b),
                "outcome_agreement": ratio(outcome_agree, both_decisive),
                "release_mean_abs_diff_seconds": mae(rel_diffs),
                "note": "agreement between models, not accuracy",
            })
    return out
