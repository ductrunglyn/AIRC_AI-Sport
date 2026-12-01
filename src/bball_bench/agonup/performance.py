"""Skill score and rule checks (approved proposal docs/agonup/DE_XUAT_DIEM_KY_NANG_VA_LUAT.md, 05/11/2026).

Separate from the client's four modules: shown on our demo page and to AgonUp staff, never written to the client's
modules and never used for rankings (rankings are community votes).

Inputs are plain event lists, so the same code scores model output and human labels:
- shots: [{"t": release seconds, "person": id, "outcome": "made" | "missed" | "uncertain"}]
- touches (juggling): the juggling counter's events [{"t", "type": "touch" | "ground" | "end", "person"}]

Score (formula score-v1): 100 x made / max(attempts, attempts the rules require). Total points = made shots (or
touches) and only goes up. Rule verdicts use a grey zone of +-margin around the threshold (approved: +-1 count).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

FORMULA_VERSION = "score-v1"
RULES_VERSION = "rules-v1"
UNCERTAIN_LIMIT = 0.20         # more than 20 % "uncertain" outcomes -> score status "unknown"
COUNT_MARGIN = 1               # approved grey zone for counts
TIME_MARGIN_S = 1.0

CHALLENGE_TYPES = {
    "basketball_shooting": {"scorable": True, "reliable": True},
    "football_shooting": {"scorable": True, "reliable": False,
                          "reason": "Made/missed accuracy for football is not yet at the basketball level (large errors on 2 test videos)."},
    "football_juggling": {"scorable": True, "reliable": False,
                          "reason": "The touch counter has not been measured against human labels yet."},
}

VERDICTS = ("pass", "fail", "unknown")
PERSON = "Player"              # display names: "Player 1", "Player 2"... by first appearance


def person_name(k: int) -> str:
    return f"{PERSON} {k}"


def person_names(order: list[str]) -> dict[str, str]:
    """Raw ids -> "Player 1", "Player 2" in order of first appearance (no profiles, no traits).

    Ids that are already display names ("Player k", e.g. from live linking) keep their name."""
    names = {pid: pid for pid in order if pid.startswith(PERSON + " ")}
    used = set(names.values())
    k = 1
    for pid in order:
        if pid in names:
            continue
        while person_name(k) in used:
            k += 1
        names[pid] = person_name(k)
        used.add(names[pid])
    return names


def _first_appearance(events: list[dict[str, Any]]) -> list[str]:
    seen: list[str] = []
    for e in sorted(events, key=lambda e: e["t"]):
        p = e.get("person") or "unknown"
        if p not in seen:
            seen.append(p)
    return seen


def score_shots(shots: list[dict[str, Any]], challenge_type: str = "basketball_shooting", *,
                required_attempts: int | None = None, video_seconds: float | None = None) -> dict[str, Any]:
    """Per-person components, score 0-100, total points and a running timeline for the live panel."""
    info = CHALLENGE_TYPES.get(challenge_type)
    if not info:
        return {"applicable": False, "challenge_type": challenge_type, "status": "not_applicable", "people": [],
                "timeline": [], "formula_version": FORMULA_VERSION, "reason": "This challenge type is not scored."}
    shots = sorted([s for s in shots if s.get("t") is not None], key=lambda s: s["t"])
    names = person_names(_first_appearance(shots))
    per: dict[str, dict[str, Any]] = {}
    timeline = []
    for s in shots:
        pid = s.get("person") or "unknown"
        p = per.setdefault(pid, {"person": names[pid], "attempts": 0, "made": 0, "missed": 0, "uncertain": 0,
                                 "streak": 0, "longest_streak": 0, "times": [], "made_seconds": []})
        p["attempts"] += 1
        p["times"].append(s["t"])
        outcome = s.get("outcome") if s.get("outcome") in ("made", "missed") else "uncertain"
        p[outcome] += 1
        if outcome == "made":
            p["streak"] += 1
            p["made_seconds"].append(round(s["t"], 2))
        else:
            p["streak"] = 0
        p["longest_streak"] = max(p["longest_streak"], p["streak"])
        timeline.append({"t": round(s["t"], 2), "person": names[pid], "outcome": outcome,
                         "total_points": p["made"], "score": _score(p["made"], p["attempts"], required_attempts)})
    people = []
    for p in per.values():
        span = p["times"][-1] - p["times"][0] if len(p["times"]) > 1 else 0.0
        people.append({
            "person": p["person"], "attempts": p["attempts"], "made": p["made"], "missed": p["missed"],
            "uncertain": p["uncertain"],
            "accuracy": round(p["made"] / p["attempts"], 3) if p["attempts"] else None,
            "longest_streak": p["longest_streak"],
            "shots_per_minute": round((p["attempts"] - 1) / span * 60, 1) if span > 0 else None,
            "score": _score(p["made"], p["attempts"], required_attempts),
            "total_points": p["made"],
            "evidence_seconds": p["made_seconds"],
        })
    n = len(shots)
    uncertain_share = sum(p["uncertain"] for p in people) / n if n else 0.0
    if not info["reliable"]:
        status, reason = "unknown", info["reason"]
    elif n == 0:
        status, reason = "unknown", "No attempts seen."
    elif uncertain_share > UNCERTAIN_LIMIT:
        status, reason = "unknown", f"{uncertain_share:.0%} of attempts have an unclear result (limit {UNCERTAIN_LIMIT:.0%})."
    else:
        status, reason = "scored", None
    return {"applicable": True, "challenge_type": challenge_type, "status": status, "reason": reason,
            "people": people, "timeline": timeline, "uncertain_share": round(uncertain_share, 3),
            "required_attempts": required_attempts, "video_seconds": video_seconds,
            "formula_version": FORMULA_VERSION}


def _score(made: int, attempts: int, required: int | None) -> int | None:
    denom = max(attempts, required or 0)
    return round(100 * made / denom) if denom else None


def score_juggling(events: list[dict[str, Any]], *, streak_gap_s: float = 1.5) -> dict[str, Any]:
    """Touch counts per person, longest streak before the ball drops; total points = touches."""
    events = sorted(events, key=lambda e: e["t"])
    names = person_names(_first_appearance([e for e in events if e["type"] == "touch"]))
    per: dict[str, dict[str, Any]] = {}
    timeline = []
    run, last, longest = 0, None, 0
    for e in events:
        if e["type"] != "touch":
            run, last = 0, None
            continue
        if last is not None and e["t"] - last > streak_gap_s:
            run = 0
        run += 1
        last = e["t"]
        longest = max(longest, run)
        pid = e.get("person") or "unknown"
        p = per.setdefault(pid, {"person": names[pid], "touches": 0})
        p["touches"] += 1
        timeline.append({"t": round(e["t"], 2), "person": names[pid], "outcome": "touch", "total_points": p["touches"],
                         "streak": run})
    info = CHALLENGE_TYPES["football_juggling"]
    return {"applicable": True, "challenge_type": "football_juggling", "status": "unknown", "reason": info["reason"],
            "people": [{"person": p["person"], "touches": p["touches"], "total_points": p["touches"]}
                       for p in per.values()],
            "longest_streak": longest, "grounds": sum(e["type"] == "ground" for e in events),
            "timeline": timeline, "formula_version": FORMULA_VERSION}


# -- rules --------------------------------------------------------------------------------------------------------
@dataclass
class Rule:
    """One rule template with parameters, translated once from the brand's free text and confirmed by staff."""
    kind: str
    params: dict[str, Any] = field(default_factory=dict)
    text: str = ""

    def to_json(self) -> dict[str, Any]:
        return {"rule": self.kind, "params": self.params, "text": self.text}


TEMPLATES = {
    "activity": "Right sport and activity",
    "solo": "Solo performer",
    "attempts": "Number of attempts",
    "min_made": "Minimum made shots",
    "time_limit": "Time limit",
    "result_visible": "Each result visible",
    "shot_position": "Shooting position",
    "min_juggles": "Minimum juggles",
}


def at_least(measured: float | None, threshold: float, margin: float) -> str:
    if measured is None:
        return "unknown"
    if measured - margin >= threshold:
        return "pass"
    if measured + margin < threshold:
        return "fail"
    return "unknown"


def at_most(measured: float | None, threshold: float, margin: float) -> str:
    if measured is None:
        return "unknown"
    if measured + margin <= threshold:
        return "pass"
    if measured - margin > threshold:
        return "fail"
    return "unknown"


def check_rules(rules: list[Rule], *, modules: dict[str, Any] | None = None, performance: dict[str, Any] | None = None,
                margin: int = COUNT_MARGIN, time_margin: float = TIME_MARGIN_S,
                from_labels: bool = False) -> list[dict[str, Any]]:
    """Verdict per rule: pass / fail / unknown, with the measured value, threshold and evidence seconds.

    from_labels=True is for evaluation: the counts are human labels, so there is no error band and no
    reliability check (margin and time_margin are forced to 0)."""
    if from_labels:
        margin, time_margin = 0, 0.0
    modules = modules or {}
    perf = performance or {}
    people = perf.get("people") or []
    attempts = sum(p.get("attempts", 0) for p in people) if perf.get("challenge_type", "").endswith("shooting") else None
    made = sum(p.get("made", 0) for p in people) if attempts is not None else None
    evidence = sorted(t for p in people for t in p.get("evidence_seconds", []))
    reliable = from_labels or CHALLENGE_TYPES.get(perf.get("challenge_type"), {}).get("reliable", True)
    out = []
    for r in rules:
        res = {"rule": r.kind, "template": TEMPLATES.get(r.kind, "Not checked automatically"), "params": r.params,
               "text": r.text, "verdict": "unknown", "measured": None, "margin": None, "evidence_seconds": [],
               "reason": ""}
        k, prm = r.kind, r.params
        shooting = str(perf.get("challenge_type", "")).endswith("shooting")
        if k in ("attempts", "min_made", "result_visible", "shot_position") and perf and not shooting:
            res["reason"] = "This rule is for shooting challenges and does not apply here."
        elif k == "min_juggles" and perf and perf.get("challenge_type") != "football_juggling":
            res["reason"] = "This rule is for juggling challenges and does not apply here."
        elif k == "activity":
            act = (modules.get("activity") or {}).get("attributes", {}).get("activity")
            conf = (modules.get("activity") or {}).get("confidence", {}).get("activity", 0)
            res["measured"] = act
            if act in (None, "unknown"):
                res["reason"] = "The activity could not be determined."
            elif act in prm.get("any_of", []):
                res["verdict"], res["reason"] = "pass", f"Activity: {act}."
            elif conf >= 0.7:
                res["verdict"], res["reason"] = "fail", f"Activity is {act}, not one of {', '.join(prm.get('any_of', []))}."
            else:
                res["reason"] = f"Activity looks like {act}, but confidence is low ({conf})."
        elif k == "solo":
            pm = (modules.get("people") or {}).get("attributes", {})
            conf = (modules.get("people") or {}).get("confidence", {}).get("participation", 0)
            res["measured"] = pm.get("participation")
            n_people = len(people) if people else None
            if pm.get("participation") == "solo" and (n_people in (None, 1)):
                res["verdict"], res["reason"] = "pass", "One performer."
            elif pm.get("participation") == "multiple" and conf >= 0.7:
                res["verdict"] = "fail"
                res["reason"] = f"{pm.get('count') or 'Several'} performers seen."
            else:
                res["reason"] = "The number of performers is unclear."
        elif k in ("attempts", "min_made") and not reliable:
            res["measured"] = attempts if k == "attempts" else made
            res["reason"] = (f"Counted {res['measured']}, but the count is not reliable enough for this challenge type yet: "
                             f"{CHALLENGE_TYPES.get(perf.get('challenge_type'), {}).get('reason', '')}")
        elif k == "min_made" and perf.get("status") != "scored" and not from_labels:
            res["measured"] = made
            res["reason"] = f"Counted {made} made, but the score is not reliable: {perf.get('reason') or 'the result is uncertain.'}"
        elif k == "attempts":
            res["measured"], res["margin"] = attempts, margin
            if "exact" in prm:
                lo, hi = at_least(attempts, prm["exact"], margin), at_most(attempts, prm["exact"], margin)
                res["verdict"] = "pass" if lo == hi == "pass" else ("fail" if "fail" in (lo, hi) else "unknown")
                res["reason"] = f"Counted {attempts} attempts; the rule needs exactly {prm['exact']} (margin ±{margin})."
            else:
                res["verdict"] = at_least(attempts, prm["min"], margin)
                res["reason"] = f"Counted {attempts} attempts; the rule needs at least {prm['min']} (margin ±{margin})."
        elif k == "min_made":
            res["measured"], res["margin"] = made, margin
            res["verdict"] = at_least(made, prm["min"], margin)
            res["evidence_seconds"] = evidence
            res["reason"] = f"Counted {made} made; the rule needs at least {prm['min']} (margin ±{margin})."
        elif k == "time_limit":
            times = [e["t"] for e in perf.get("timeline", [])]
            span = (times[-1] - times[0]) if len(times) > 1 else (perf.get("video_seconds") if not times else 0.0)
            res["measured"], res["margin"] = (round(span, 1) if span is not None else None), time_margin
            res["verdict"] = at_most(span, prm["seconds"], time_margin)
            res["evidence_seconds"] = [round(times[0], 2), round(times[-1], 2)] if times else []
            res["reason"] = f"First to last attempt: {res['measured']} s; limit {prm['seconds']} s."
        elif k == "result_visible":
            share = perf.get("uncertain_share")
            res["measured"] = share
            if share is None:
                res["reason"] = "No attempts to check."
            elif share <= UNCERTAIN_LIMIT:
                res["verdict"], res["reason"] = "pass", f"{share:.0%} of attempts have an unclear result."
            else:
                res["reason"] = f"{share:.0%} of attempts have an unclear result: needs a human review."
        elif k == "min_juggles":
            longest = perf.get("longest_streak") if perf.get("challenge_type") == "football_juggling" else None
            res["measured"], res["margin"] = longest, margin
            if reliable:
                res["verdict"] = at_least(longest, prm["min"], margin)
                res["reason"] = f"Longest chain {longest}; the rule needs {prm['min']} (margin ±{margin})."
            else:
                res["reason"] = (f"Longest chain counted {longest} (the rule needs {prm['min']}), but the counter has not "
                                 "been measured against human labels, so no verdict yet.")
        else:  # shot_position (phase 2) and anything without a template
            res["reason"] = "Not checked automatically yet (needs shot-position estimates, phase 2)." \
                if k == "shot_position" else "Matches no rule template: not checked automatically."
        out.append(res)
    return out


def summarize_verdicts(results: list[dict[str, Any]]) -> str:
    """Overall: fail if any rule fails, pass if all pass, otherwise unknown. AI never rejects on its own."""
    verdicts = [r["verdict"] for r in results]
    if not verdicts:
        return "unknown"
    if "fail" in verdicts:
        return "fail"
    return "pass" if all(v == "pass" for v in verdicts) else "unknown"
