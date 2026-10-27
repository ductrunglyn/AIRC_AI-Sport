"""One-to-one temporal matching of predicted shots to ground-truth shots.

Algorithm (documented in every report):
1. Anchor time of a shot = release_seconds, else attempt_start_seconds. Shots with neither are unmatchable
   (GT: excluded as unscorable; predictions: counted as unmatched predictions).
2. Candidate pairs: |anchor_gt - anchor_pred| <= tolerance. If `require_label_match` is set, pairs whose
   shooter_label values are both known (not 'unknown') and differ are dropped. Shooter *ids* are never used
   for matching: they are arbitrary video-local labels and are not comparable between GT and predictions.
3. Greedy assignment by ascending time difference (ties: GT order, then prediction order). Each GT shot and
   each prediction is used at most once.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import permutations
from typing import Any


def anchor(shot: dict[str, Any]) -> float | None:
    if shot.get("release_seconds") is not None:
        return float(shot["release_seconds"])
    if shot.get("attempt_start_seconds") is not None:
        return float(shot["attempt_start_seconds"])
    return None


def _label(s: dict[str, Any]) -> str | None:
    lab = (s.get("shooter_label") or "").strip().lower()
    return None if lab in ("", "unknown") else lab


@dataclass
class MatchResult:
    pairs: list[tuple[int, int, float]] = field(default_factory=list)   # (gt_idx, pred_idx, |dt|)
    unmatched_gt: list[int] = field(default_factory=list)
    unmatched_pred: list[int] = field(default_factory=list)
    unscorable_gt: list[int] = field(default_factory=list)              # no anchor timestamp
    unanchored_pred: list[int] = field(default_factory=list)            # subset of unmatched_pred


def match_shots(gt: list[dict[str, Any]], pred: list[dict[str, Any]], tolerance: float,
                require_label_match: bool = False) -> MatchResult:
    res = MatchResult()
    ga = [anchor(s) for s in gt]
    pa = [anchor(s) for s in pred]
    res.unscorable_gt = [i for i, a in enumerate(ga) if a is None]
    res.unanchored_pred = [j for j, a in enumerate(pa) if a is None]
    cands = []
    for i, a in enumerate(ga):
        if a is None:
            continue
        for j, b in enumerate(pa):
            if b is None:
                continue
            dt = abs(a - b)
            if dt > tolerance + 1e-9:
                continue
            if require_label_match:
                lg, lp = _label(gt[i]), _label(pred[j])
                if lg and lp and lg != lp:
                    continue
            cands.append((dt, i, j))
    used_g, used_p = set(), set()
    for dt, i, j in sorted(cands):
        if i in used_g or j in used_p:
            continue
        used_g.add(i)
        used_p.add(j)
        res.pairs.append((i, j, round(dt, 4)))
    res.pairs.sort()
    res.unmatched_gt = [i for i, a in enumerate(ga) if a is not None and i not in used_g]
    res.unmatched_pred = [j for j in range(len(pred)) if j not in used_p]
    return res


def best_shooter_mapping(pairs: list[tuple[str, str]]) -> dict[str, str]:
    """Best one-to-one mapping predicted shooter id -> GT shooter id maximizing agreements.

    Exhaustive for small sets (<= 6 ids on the smaller side, <= 8 on the larger), greedy by co-occurrence count otherwise.
    """
    gt_ids = sorted({g for g, _ in pairs})
    pr_ids = sorted({p for _, p in pairs})
    counts: dict[tuple[str, str], int] = {}
    for g, p in pairs:
        counts[(p, g)] = counts.get((p, g), 0) + 1
    if not gt_ids or not pr_ids:
        return {}
    if min(len(gt_ids), len(pr_ids)) <= 6 and max(len(gt_ids), len(pr_ids)) <= 8:
        best, best_score = {}, -1
        if len(pr_ids) <= len(gt_ids):
            for perm in permutations(gt_ids, len(pr_ids)):
                score = sum(counts.get((p, g), 0) for p, g in zip(pr_ids, perm))
                if score > best_score:
                    best, best_score = dict(zip(pr_ids, perm)), score
        else:
            for perm in permutations(pr_ids, len(gt_ids)):
                score = sum(counts.get((p, g), 0) for g, p in zip(gt_ids, perm))
                if score > best_score:
                    best, best_score = {p: g for g, p in zip(gt_ids, perm)}, score
        return best
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for (p, g), _c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if p not in mapping and g not in used:
            mapping[p] = g
            used.add(g)
    return mapping
