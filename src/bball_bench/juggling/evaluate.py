"""Scoring juggling predictions against human labels (pure functions, no model calls)."""

from __future__ import annotations

from collections import Counter
from typing import Any, Sequence

from .events import GROUND, TOUCH, summarize


def match_times(pred: Sequence[float], truth: Sequence[float], tol: float) -> list[tuple[int, int]]:
    """One-to-one pairs (pred index, truth index) with |dt| <= tol, closest pairs first."""
    pairs = sorted((abs(p - t), i, j) for i, p in enumerate(pred) for j, t in enumerate(truth) if abs(p - t) <= tol)
    used_p: set[int] = set()
    used_t: set[int] = set()
    out = []
    for _, i, j in pairs:
        if i in used_p or j in used_t:
            continue
        used_p.add(i)
        used_t.add(j)
        out.append((i, j))
    return sorted(out)


def prf(tp: int, n_pred: int, n_truth: int) -> dict[str, float | None]:
    precision = tp / n_pred if n_pred else None
    recall = tp / n_truth if n_truth else None
    f1 = None if not precision or not recall else 2 * precision * recall / (precision + recall)
    return {"precision": precision, "recall": recall, "f1": f1}


def score_video(pred_events: Sequence[dict[str, Any]], label_events: Sequence[dict[str, Any]], *,
                touch_tol: float, ground_tol: float, streak_gap_s: float) -> dict[str, Any]:
    """Touch detection, ground detection, counts, longest streak and per-person counts for one video."""
    out: dict[str, Any] = {}
    for kind, tol in ((TOUCH, touch_tol), (GROUND, ground_tol)):
        p = [e for e in pred_events if e["type"] == kind]
        t = [e for e in label_events if e["type"] == kind]
        pairs = match_times([e["t"] for e in p], [e["t"] for e in t], tol)
        out[kind] = {"labelled": len(t), "predicted": len(p), "matched": len(pairs),
                     "count_error": len(p) - len(t), **prf(len(pairs), len(p), len(t))}
        if kind == TOUCH:
            out["timing_mae_s"] = (sum(abs(p[i]["t"] - t[j]["t"]) for i, j in pairs) / len(pairs)) if pairs else None
            touch_pairs, p_touch, t_touch = pairs, p, t

    s_pred, s_true = summarize(pred_events, streak_gap_s), summarize(label_events, streak_gap_s)
    out["longest_streak"] = {"labelled": s_true["longest_streak"], "predicted": s_pred["longest_streak"],
                             "error": s_pred["longest_streak"] - s_true["longest_streak"]}

    # Each predicted person is mapped to the labelled person they share most matched touches with.
    votes: dict[Any, Counter] = {}
    for i, j in touch_pairs:
        votes.setdefault(p_touch[i].get("person"), Counter())[t_touch[j].get("person")] += 1
    mapping = {pp: c.most_common(1)[0][0] for pp, c in votes.items()}
    true_counts = Counter(e.get("person") for e in t_touch)
    pred_counts: Counter = Counter()
    for e in p_touch:
        pred_counts[mapping.get(e.get("person"), "(unmatched)")] += 1
    people = []
    for person in sorted(set(true_counts) | set(pred_counts), key=str):
        people.append({"person": person, "labelled": true_counts.get(person, 0), "predicted": pred_counts.get(person, 0),
                       "error": pred_counts.get(person, 0) - true_counts.get(person, 0)})
    out["people"] = people
    out["person_mapping"] = {str(k): v for k, v in mapping.items()}
    return out
