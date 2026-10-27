from __future__ import annotations

from factories import shot, valid_annotation

from bball_bench.evaluation.matching import best_shooter_mapping, match_shots
from bball_bench.evaluation.metrics import evaluate


def p(event_id="E1", **over):
    s = {"event_id": event_id, "shooter_id": "A", "shooter_label": "unknown", "attempt_start_seconds": None,
         "release_seconds": 1.5, "rim_contact_seconds": None, "backboard_contact_seconds": None,
         "made_missed": "made", "outcome_evidence": "", "first_ground_contact_seconds": 2.5,
         "ground_contact_status": "observed", "shooting_zone": "three_point", "evidence_timestamps_seconds": [],
         "confidence": "high", "reasoning": "", "release_to_ground_seconds": 1.0}
    s.update(over)
    return s


def pred_rec(video_id, shots, status="ok", **over):
    r = {"run_id": "r1", "video_id": video_id, "provider": "gemini", "model": "m", "mode": "sampled_frames",
         "prompt_version": "v1", "sampling_key": "k", "sampling": {}, "cache_key": f"ck-{video_id}",
         "created_at": "2026-10-17T00:00:00", "status": status,
         "prediction": {"video_summary": "", "shots": shots} if status == "ok" else None}
    r.update(over)
    return r


def usage_rec(video_id, cost=0.01, frames=10, in_tok=1000, out_tok=100):
    return {"run_id": "r1", "video_id": video_id, "cache_key": f"ck-{video_id}", "submitted_frames": frames,
            "latency_seconds": 2.0, "usage": {"input_tokens_total": in_tok, "output_tokens_total": out_tok},
            "cost": {"status": "estimated_from_provider_usage", "total_cost_usd": cost}}


def verified(video_id, shots):
    return valid_annotation(video_id=video_id, annotation_status="verified", verified_by="X",
                            verified_at="2026-10-17", shots=shots)


# ---------------------------------------------------------------- matching

def test_one_to_one_matching():
    gt = [shot("S1", release_seconds=1.0), shot("S2", release_seconds=1.6)]
    pr = [p("E1", release_seconds=1.5)]          # closer to S2 -> S1 must stay unmatched
    m = match_shots(gt, pr, tolerance=1.0)
    assert m.pairs == [(1, 0, 0.1)] and m.unmatched_gt == [0] and m.unmatched_pred == []
    m2 = match_shots([shot("S1", release_seconds=1.0)], [p("E1", release_seconds=1.1), p("E2", release_seconds=0.95)], 1.0)
    assert len(m2.pairs) == 1 and m2.pairs[0][1] == 1 and m2.unmatched_pred == [0]


def test_tolerance_and_anchor_fallback():
    assert match_shots([shot(release_seconds=1.0)], [p(release_seconds=2.01)], 1.0).pairs == []
    m = match_shots([shot(release_seconds=None, attempt_start_seconds=3.0)], [p(release_seconds=3.4)], 1.0)
    assert len(m.pairs) == 1
    m = match_shots([shot(release_seconds=None, attempt_start_seconds=None)], [p(release_seconds=None)], 1.0)
    assert m.unscorable_gt == [0] and m.unanchored_pred == [0] and m.unmatched_pred == [0]


def test_label_constraint():
    gt = [shot(shooter_label="#23")]
    assert match_shots(gt, [p(shooter_label="#7")], 1.0, require_label_match=True).pairs == []
    assert len(match_shots(gt, [p(shooter_label="unknown")], 1.0, require_label_match=True).pairs) == 1


def test_shooter_mapping_is_one_to_one():
    m = best_shooter_mapping([("P1", "A"), ("P1", "A"), ("P2", "B"), ("P2", "A")])
    assert m == {"A": "P1", "B": "P2"}


# ---------------------------------------------------------------- metrics

def test_empty_dataset_is_blocked_and_undefined():
    out = evaluate({}, {"v": "annotation_status=draft"}, [pred_rec("v", [p()])], [usage_rec("v")], 1.0)
    assert out["evaluation_blocked"] is True
    g = next(iter(out["groups"].values()))
    assert g["overall"] is None and g["videos_predicted_without_verified_gt"] == ["v"]
    assert g["cost_all_requests"]["total_cost_usd"] == 0.01


def test_unverified_annotations_never_scored():
    # only "v1" is passed as verified; predictions for "v2" (draft) must not affect metrics
    out = evaluate({"v1": verified("v1", [shot()])}, {"v2": "annotation_status=draft"},
                   [pred_rec("v1", [p()]), pred_rec("v2", [p(), p("E2", release_seconds=5.0)])],
                   [usage_rec("v1"), usage_rec("v2")], 1.0)
    g = next(iter(out["groups"].values()))
    assert g["videos_evaluated"] == ["v1"]
    assert g["overall"]["detection"]["fp"] == 0


def test_classification_metrics_and_uncertain_handling():
    gt = [shot("S1", release_seconds=1.0, made_missed="made"),
          shot("S2", release_seconds=3.0, made_missed="missed", first_ground_contact_seconds=4.0, release_to_ground_seconds=1.0),
          shot("S3", release_seconds=5.0, made_missed="missed", first_ground_contact_seconds=6.0, release_to_ground_seconds=1.0),
          shot("S4", release_seconds=7.0, made_missed="uncertain", outcome_evidence="",
               first_ground_contact_seconds=8.0, release_to_ground_seconds=1.0)]
    pr = [p("E1", release_seconds=1.2, made_missed="made"),
          p("E2", release_seconds=3.0, made_missed="made"),
          p("E3", release_seconds=5.0, made_missed="uncertain"),
          p("E4", release_seconds=7.0, made_missed="missed"),
          p("E5", release_seconds=9.5)]
    out = evaluate({"v": verified("v", gt)}, {}, [pred_rec("v", pr)], [usage_rec("v")], 1.0)
    o = next(iter(out["groups"].values()))["overall"]
    det = o["detection"]
    assert (det["tp"], det["fp"], det["fn"]) == (4, 1, 0)
    assert det["precision"]["value"] == 0.8 and det["recall"]["value"] == 1.0
    mm = o["made_missed"]
    assert mm["accuracy"] == {"value": round(1 / 3, 4), "n": 3}            # S4 (GT uncertain) excluded
    assert mm["accuracy_on_answered"] == {"value": 0.5, "n": 2}
    assert mm["prediction_abstention_rate"]["value"] == round(1 / 3, 4)
    assert mm["per_class"]["made"]["precision"]["value"] == 0.5 and mm["per_class"]["made"]["recall"]["value"] == 1.0
    assert mm["per_class"]["missed"]["recall"]["value"] == 0.0
    assert mm["per_class"]["missed"]["precision"]["value"] is None          # no "missed" predictions
    assert mm["macro_f1"]["value"] == round((2 * 0.5 * 1.0 / 1.5 + 0.0) / 2, 4)
    assert mm["gt_uncertain_matched"] == {"n": 1, "predicted_distribution": {"missed": 1}}
    assert o["timing"]["release_mae_seconds"] == {"value": 0.05, "n": 4}
    assert o["shooter"]["accuracy"] == {"value": 1.0, "n": 4}


def test_timing_metrics_skip_unobserved_and_report_missing():
    gt = [shot("S1", ground_contact_status="occluded", first_ground_contact_seconds=None, release_to_ground_seconds=None),
          shot("S2", release_seconds=4.0, first_ground_contact_seconds=5.0, release_to_ground_seconds=1.0)]
    pr = [p("E1", release_seconds=1.5), p("E2", release_seconds=4.0, first_ground_contact_seconds=None,
                                          ground_contact_status="uncertain", release_to_ground_seconds=None)]
    o = next(iter(evaluate({"v": verified("v", gt)}, {}, [pred_rec("v", pr)], [], 1.0)["groups"].values()))["overall"]
    assert o["timing"]["first_ground_contact_mae_seconds"] == {"value": None, "n": 0}
    assert o["timing"]["prediction_missing_when_gt_present"] == {"first_ground_contact": 1, "release_to_ground": 1}


def test_detection_f1_zero_when_nothing_predicted_and_null_when_nothing_to_score():
    o = next(iter(evaluate({"v": verified("v", [shot()])}, {}, [pred_rec("v", [])], [], 1.0)["groups"].values()))["overall"]
    assert o["detection"]["precision"]["value"] is None and o["detection"]["recall"]["value"] == 0.0
    assert o["detection"]["f1"]["value"] == 0.0
    o = next(iter(evaluate({"v": verified("v", [])}, {}, [pred_rec("v", [])], [], 1.0)["groups"].values()))["overall"]
    assert o["detection"]["f1"] == {"value": None, "n": 0} and o["made_missed"]["accuracy"]["value"] is None


def test_failed_prediction_is_reported_not_scored():
    out = evaluate({"v": verified("v", [shot()])}, {}, [pred_rec("v", [], status="error")], [], 1.0)
    g = next(iter(out["groups"].values()))
    assert g["overall"] is None and "status=error" in g["videos_missing_or_failed"]["v"]


def test_cost_aggregation():
    gt = [shot("S1"), shot("S2", release_seconds=5.0, first_ground_contact_seconds=6.0, release_to_ground_seconds=1.0)]
    out = evaluate({"v": verified("v", gt)}, {}, [pred_rec("v", [p()])], [usage_rec("v", cost=0.02, frames=20)], 1.0)
    g = next(iter(out["groups"].values()))
    ca, ce = g["cost_all_requests"], g["cost_evaluated_videos"]
    assert ca["cost_per_video_usd"] == 0.02 and ca["cost_per_submitted_frame_usd"] == 0.001
    assert ca["input_tokens_per_submitted_frame"] == 50.0
    assert ce["cost_per_gt_shot_usd"] == 0.01 and ce["cost_per_correct_outcome_usd"] == 0.02


def test_cost_unknown_when_any_request_lacks_cost():
    u = usage_rec("v")
    u["cost"] = {"status": "unavailable_missing_pricing", "total_cost_usd": None}
    out = evaluate({}, {}, [pred_rec("v", [])], [u], 1.0)
    c = next(iter(out["groups"].values()))["cost_all_requests"]
    assert c["total_cost_usd"] is None and c["cost_per_video_usd"] is None


def test_prediction_summary_and_model_agreement_without_gt():
    a = [pred_rec("v", [p("E1", release_seconds=1.0, made_missed="made"), p("E2", release_seconds=5.0, made_missed="missed")]),
         pred_rec("w", [], status="error")]
    b = [pred_rec("v", [p("X1", release_seconds=1.3, made_missed="made"), p("X2", release_seconds=5.2, made_missed="made"),
                        p("X3", release_seconds=9.0)], model="m2", cache_key="ck-v2"),
         pred_rec("w", [], model="m2", cache_key="ck-w2")]
    out = evaluate({}, {}, a + b, [], 1.0)
    ga, gb = sorted(out["groups"])
    ps = out["groups"][ga]["prediction_summary"]
    assert ps["predicted_shots_total"] == 2 and ps["videos_failed"] == {"w": "error"}
    assert ps["outcome_distribution"] == {"made": 1, "missed": 1}
    [ag] = out["model_agreement"]
    assert ag["common_videos"] == 1 and ag["matched_shots"] == 2 and ag["only_in_a"] == 0 and ag["only_in_b"] == 1
    assert ag["outcome_agreement"] == {"value": 0.5, "n": 2}
    assert ag["shot_overlap_f1"]["value"] == 0.8
    assert ag["release_mean_abs_diff_seconds"]["value"] == 0.25


def test_release_bias_and_tolerance_sweep():
    gt = [shot("S1", release_seconds=1.0, attempt_start_seconds=0.5), shot("S2", release_seconds=5.0, attempt_start_seconds=4.5,
          first_ground_contact_seconds=6.0, release_to_ground_seconds=1.0)]
    pr = [p("E1", release_seconds=1.4), p("E2", release_seconds=6.2)]   # +0.4 (matched at 1.0), +1.2 (only at >= 1.5)
    g = next(iter(evaluate({"v": verified("v", gt)}, {}, [pred_rec("v", pr)], [], 1.0)["groups"].values()))
    assert g["overall"]["timing"]["release_bias_seconds"] == {"value": 0.4, "n": 1}
    sw = g["tolerance_sweep"]
    assert (sw["0.5"]["tp"], sw["1.0"]["tp"], sw["1.5"]["tp"], sw["2.0"]["tp"]) == (1, 1, 2, 2)
    assert sw["1.5"]["f1"]["value"] == 1.0


def test_per_sport_metrics_and_sport_identification():
    soccer_gt = verified("s", [shot("S1", release_seconds=2.0, attempt_start_seconds=1.5, shooting_zone="other")])
    soccer_gt["sport"] = "soccer"
    juggling = verified("j", [])
    juggling["sport"] = "soccer"
    bball = verified("b", [shot("S1")])
    preds = [pred_rec("s", [p(release_seconds=2.1)]), pred_rec("j", [p(release_seconds=4.0)]), pred_rec("b", [p()])]
    for r, sp in zip(preds, ("soccer", "basketball", "basketball")):
        r["prediction"]["sport"] = sp
    out = evaluate({"s": soccer_gt, "j": juggling, "b": bball}, {}, preds, [], 1.0)
    g = next(iter(out["groups"].values()))
    ps = g["per_sport"]
    assert set(ps) == {"basketball", "soccer"} and ps["soccer"]["videos"] == ["j", "s"]
    assert (ps["soccer"]["detection"]["tp"], ps["soccer"]["detection"]["fp"]) == (1, 1)   # juggling FP counted
    assert ps["basketball"]["detection"]["f1"]["value"] == 1.0
    si = g["sport_identification"]
    assert si["accuracy"] == {"value": round(2 / 3, 4), "n": 3} and si["confusions"] == {"soccer->basketball": 1}


def test_per_person_scoreboard_and_winner():
    gt = [shot("S1", release_seconds=1.0, shooter_id="P1", made_missed="made"),
          shot("S2", release_seconds=4.0, shooter_id="P2", made_missed="missed", outcome_evidence="rim out"),
          shot("S3", release_seconds=7.0, shooter_id="P1", made_missed="made"),
          shot("S4", release_seconds=9.0, shooter_id="P2", made_missed="made")]
    pr = [p("E1", release_seconds=1.1, shooter_id="A", made_missed="made"),
          p("E2", release_seconds=4.1, shooter_id="B", made_missed="made"),      # wrong outcome for P2
          p("E3", release_seconds=7.2, shooter_id="A", made_missed="made"),
          p("E5", release_seconds=12.0, shooter_id="B", made_missed="made")]     # FP attributed to P2; S4 missed
    out = evaluate({"v": verified("v", gt)}, {}, [pred_rec("v", pr)], [], 1.0)
    g = next(iter(out["groups"].values()))
    t = g["per_person"]["v"]
    assert t["mapping"] == {"A": "P1", "B": "P2"}
    p1, p2 = t["persons"]["P1"], t["persons"]["P2"]
    assert (p1["gt_made"], p1["pred_made"], p1["detected"]) == (2, 2, 2)
    assert (p2["gt_attempts"], p2["gt_made"], p2["pred_attempts"], p2["pred_made"], p2["detected"]) == (2, 1, 2, 2, 1)
    assert t["winner"] == {"gt": ["P1"], "pred": ["P1", "P2"], "correct": False}   # model ties P2 with P1
    ps = g["per_person_summary"]
    assert ps["n_persons"] == 2 and ps["made_count_mae"]["value"] == 0.5 and ps["winner_accuracy"] == {"value": 0.0, "n": 1}
    assert ps["person_outcome_accuracy"] == {"value": round(2 / 3, 4), "n": 3}
