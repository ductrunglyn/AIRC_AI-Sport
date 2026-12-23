"""Stage-2 verification: re-examine every stage-1 attempt with a dense frame window around it.

Stage 1 (e.g. segmented_frames at 2 fps) finds candidate attempts. For each candidate this stage sends ~25 frames
at a fine interval (default 0.15 s) from `pre` s before to `post` s after the candidate time and asks only about that
attempt: is it a scoring attempt, exact release, outcome. Merge rules (documented in reports):

- is_scoring_attempt == "no"          -> the candidate is dropped (removes false positives)
- release                             -> refined from the dense frames only if within +-RELEASE_GUARD s of stage 1
- made/missed                         -> stage-2 value if decisive, otherwise the stage-1 value is kept
- rim/backboard/ground contact         -> stage-2 values when stage 2 reports them
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..config import FRAMES_DIR, PROJECT_ROOT, RESULTS_DIR
from ..evaluation.matching import anchor
from ..jsonio import append_jsonl, read_jsonl, stable_hash
from ..logging_setup import log, redact
from ..video.frames import extract_window
from .cache import ResponseCache
from .pricing import estimate_cost, find_entry, load_pricing
from .retry import call_with_retries
from .runner import aggregate_cost, aggregate_usage
from .types import FrameInput, Provider, ProviderError, Usage

logger = logging.getLogger(__name__)

VERIFY_VERSION = "verify-v1"     # part of the stage-2 cache key (prompt/schema)
MERGE_POLICY = "m2"               # m1: keep unverifiable candidates; m2: drop candidates without any timestamp
LINK_VERSION = "link-v1"
RELEASE_GUARD = 1.0
VERIFY_FRAMES_DIR = FRAMES_DIR / "verify"

VERIFY_SYSTEM = (
    "You are a sports video analysis assistant verifying ONE candidate scoring attempt (a basketball shot at the hoop "
    "or a soccer shot at the goal) from densely sampled, timestamped frames. Use only visual evidence. Juggling, "
    "passing, dribbling and tricks are not scoring attempts. If several attempts appear in the frames, analyze only "
    "the one whose release is closest to the candidate time and ignore the others. Do not guess: use 'uncertain' or "
    "null when the frames do not show it. Return valid JSON following the requested schema."
)

_NUM = {"type": ["number", "null"]}
VERIFY_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": ["is_scoring_attempt", "last_frame_in_hand_seconds", "first_frame_ball_free_seconds",
                 "made_missed", "outcome_seconds", "outcome_evidence", "rim_contact_seconds",
                 "backboard_contact_seconds", "first_ground_contact_seconds", "ground_contact_status",
                 "confidence", "reasoning"],
    "properties": {
        "is_scoring_attempt": {"type": "string", "enum": ["yes", "no", "uncertain"]},
        "last_frame_in_hand_seconds": _NUM,
        "first_frame_ball_free_seconds": _NUM,
        "made_missed": {"type": "string", "enum": ["made", "missed", "uncertain"]},
        "outcome_seconds": _NUM,
        "outcome_evidence": {"type": "string"},
        "rim_contact_seconds": _NUM,
        "backboard_contact_seconds": _NUM,
        "first_ground_contact_seconds": _NUM,
        "ground_contact_status": {"type": "string", "enum": ["observed", "not_in_clip", "occluded", "uncertain"]},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "reasoning": {"type": "string"},
    },
}


@dataclass(frozen=True)
class VerifyConfig:
    pre_seconds: float = 0.8
    post_seconds: float = 3.0
    interval_seconds: float = 0.15
    max_side: int = 768

    def key(self) -> str:
        return stable_hash({**asdict(self), "version": VERIFY_VERSION}, 10)


def verify_task(sport: str | None, t: float, frames: list[FrameInput], shooter: str | None) -> str:
    sport_txt = sport if sport in ("basketball", "soccer") else "unknown (decide from the frames)"
    who = f" The candidate shooter was described as '{shooter}'." if shooter and shooter != "unknown" else ""
    outcome = ("'made' only if the ball is seen passing through the hoop" if sport == "basketball" else
               "'made' only if the ball is seen crossing the goal line into the goal" if sport == "soccer" else
               "'made' only if the ball is seen passing through the hoop or into the goal")
    return (
        f"Sport: {sport_txt}. Candidate attempt released at about t={t:.2f} s.{who} You are given {len(frames)} "
        f"frames from t={frames[0].timestamp_seconds:.2f} s to t={frames[-1].timestamp_seconds:.2f} s, each preceded "
        "by its exact timestamp.\n"
        "- is_scoring_attempt: 'yes' if this is a real attempt to score, 'no' if it is a pass, dribble, juggling, "
        "trick or no attempt at all, 'uncertain' otherwise.\n"
        "- last_frame_in_hand_seconds / first_frame_ball_free_seconds: timestamps of the last frame where the ball "
        "is still in the hand (or on the foot/head) and of the first frame where it has clearly left; null if not "
        "shown.\n"
        f"- made_missed: {outcome}; 'missed' only if a failed attempt is clearly shown (rim out, airball, saved, "
        "wide, over, blocked); otherwise 'uncertain'. outcome_seconds: frame that shows the outcome.\n"
        "- rim_contact_seconds / backboard_contact_seconds: basketball only, first visible contact, else null.\n"
        "- first_ground_contact_seconds + ground_contact_status: 'observed' with the earliest frame showing the ball "
        "on the ground after the attempt; otherwise not_in_clip / occluded / uncertain with null.\n"
        "- reasoning: brief, evidence-based."
    )


def merge_verification(shot: dict[str, Any], v: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str]:
    """Apply one stage-2 answer to a stage-1 shot. Returns (merged shot or None if dropped, action)."""
    if anchor(shot) is None and MERGE_POLICY == "m2":
        return None, "dropped_unanchored"   # cannot be verified or matched to any moment in the video
    if v is None:
        return dict(shot), "unverified"
    if v["is_scoring_attempt"] == "no":
        return None, "dropped"
    out = dict(shot)
    out["stage1"] = {k: shot.get(k) for k in ("release_seconds", "made_missed", "outcome_evidence")}
    t0 = anchor(shot)
    a, b = v["last_frame_in_hand_seconds"], v["first_frame_ball_free_seconds"]
    if a is not None and b is not None and b >= a:
        new_rel = round((a + b) / 2, 3)
    else:
        new_rel = b if b is not None else a
    if new_rel is not None and (t0 is None or abs(new_rel - t0) <= RELEASE_GUARD):
        out["release_seconds"] = new_rel
    if v["made_missed"] in ("made", "missed"):
        out["made_missed"] = v["made_missed"]
        out["outcome_evidence"] = v["outcome_evidence"]
    for f in ("rim_contact_seconds", "backboard_contact_seconds"):
        if v[f] is not None:
            out[f] = v[f]
    if v["ground_contact_status"] == "observed" and v["first_ground_contact_seconds"] is not None:
        out["first_ground_contact_seconds"] = v["first_ground_contact_seconds"]
        out["ground_contact_status"] = "observed"
    rel, gnd = out.get("release_seconds"), out.get("first_ground_contact_seconds")
    out["release_to_ground_seconds"] = (round(gnd - rel, 4) if rel is not None and gnd is not None
                                        and out.get("ground_contact_status") == "observed" and gnd > rel else None)
    out["verification"] = {"is_scoring_attempt": v["is_scoring_attempt"], "confidence": v["confidence"],
                           "reasoning": v["reasoning"][:300]}
    return out, "verified"


def select_stage1(results_dir: Path, provider: str, model: str, prompt: str, mode: str, interval: float,
                  repeat: int, reasoning_effort: str | None = None) -> dict[str, dict[str, Any]]:
    """Latest successful stage-1 prediction per video for one configuration (reasoning effort included)."""
    out: dict[str, dict[str, Any]] = {}
    for r in read_jsonl(results_dir / "predictions.jsonl"):
        if (r["provider"] == provider and r["model"] == model and r["prompt_version"] == prompt and r["mode"] == mode
                and r.get("status") == "ok" and abs(r["sampling"].get("interval_seconds", -1) - interval) < 1e-6
                and (r.get("inference_settings") or {}).get("repeat", 0) == repeat
                and ((r.get("inference_settings") or {}).get("reasoning_effort") or None) == (reasoning_effort or None)):
            cur = out.get(r["video_id"])
            if cur is None or r["created_at"] >= cur["created_at"]:
                out[r["video_id"]] = r
    return out


def run_verification(videos: list[dict[str, Any]], stage1: dict[str, dict[str, Any]], provider: Provider,
                     cfg: VerifyConfig, max_retries: int, results_dir: Path = RESULTS_DIR, workers: int = 4,
                     use_cache: bool = True, only_between: tuple[float, float] | None = None) -> dict[str, Any]:
    """only_between: verify only attempts in this part of the video (seconds) and drop the others, for a caller that
    analyses overlapping windows and gets those attempts from the neighbouring window."""
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-ver-" + stable_hash(time.time(), 4)
    price_entry = find_entry(load_pricing(), provider.name, provider.model)
    cache = ResponseCache(results_dir / "cache")
    usage_by = {(u["run_id"], u["video_id"], u["cache_key"]): u for u in read_jsonl(results_dir / "usage.jsonl")}
    summary = {"run_id": run_id, "videos": 0, "requests": 0, "cache_hits": 0, "dropped": 0, "errors": 0}

    for v in videos:
        src = stage1.get(v["video_id"])
        if src is None:
            continue
        pred = src["prediction"]
        jobs = [(i, shot) for i, shot in enumerate(pred["shots"])
                if only_between is None or anchor(shot) is None or only_between[0] <= anchor(shot) <= only_between[1]]

        def prepare(shot, v=v, pred=pred, src=src):
            """The frames, task and cache key of one attempt; decoded by its own worker, so the first is sent soonest."""
            t = anchor(shot)
            if t is None:
                return None, None, None
            frames_rec = extract_window(PROJECT_ROOT / v["relative_path"], v["video_id"], VERIFY_FRAMES_DIR, v["fps"],
                                        v["total_frames"], t - cfg.pre_seconds, t + cfg.post_seconds,
                                        cfg.interval_seconds, cfg.max_side)
            if not frames_rec:
                return [], None, None
            frames = [FrameInput(VERIFY_FRAMES_DIR / v["video_id"] / f.path, f.timestamp_seconds) for f in frames_rec]
            task = verify_task(pred.get("sport"), t, frames, shot.get("shooter_label"))
            key = stable_hash({"video": v["source_sha256"], "provider": provider.name, "model": provider.model,
                               "version": VERIFY_VERSION, "cfg": asdict(cfg), "t": round(t, 3),
                               "sport": pred.get("sport"), "inference": provider.inference_settings(),
                               # independent repeats must not share stage-2 answers
                               "repeat": (src.get("inference_settings") or {}).get("repeat", 0)}, 32)
            return frames, task, key

        def work(job):
            i, shot = job
            frames, task, key = prepare(shot)
            if not frames:
                return i, None, None, 0, False, None if frames is None else "no frame could be read around this attempt"
            cached = cache.get(key) if use_cache else None
            if cached:
                return i, cached["answer"], Usage(**cached["usage"]), len(frames), True, None
            try:
                res, _stats = call_with_retries(lambda: provider.analyze_frames(VERIFY_SYSTEM, task, frames, VERIFY_SCHEMA),
                                                max_retries=max_retries)
            except ProviderError as e:
                return i, None, None, len(frames), False, redact(str(e))[:300]
            import jsonschema
            ans = res.parsed
            if ans is None or list(jsonschema.Draft202012Validator(VERIFY_SCHEMA).iter_errors(ans)):
                return i, None, res.usage, len(frames), False, "invalid verification output"
            cache.put(key, {"answer": ans, "usage": res.usage.to_json()})
            return i, ans, res.usage, len(frames), False, None

        t_start = time.monotonic()
        with ThreadPoolExecutor(max_workers=workers) as ex:
            results = sorted(ex.map(work, jobs), key=lambda r: r[0])
        stage2_latency = round(time.monotonic() - t_start, 3)

        merged, actions, usages, n_frames, errors = [], [], [], 0, []
        for (i, ans, usage, nf, hit, err), (_, shot) in zip(results, jobs):
            n_frames += nf
            if usage is not None and not hit:
                usages.append(usage)
            summary["cache_hits"] += int(hit)
            summary["requests"] += int(nf > 0 and not hit)
            if err:
                errors.append(err)
            new, action = merge_verification(shot, ans)
            actions.append(action)
            if new is not None:
                merged.append(new)
        summary["dropped"] += sum(a.startswith("dropped") for a in actions)
        summary["errors"] += len(errors)
        summary["videos"] += 1

        # usage = stage-1 usage + stage-2 usage (cached stage-2 answers count with their original usage)
        s1_usage_rec = usage_by.get((src["run_id"], src["video_id"], src["cache_key"]))
        s2_usages = [r[2] for r in results if r[2] is not None]
        s2_cost = (aggregate_cost([estimate_cost(u, price_entry) for u in s2_usages]) if s2_usages
                   else estimate_cost(Usage(input_tokens_total=0, output_tokens_total=0), price_entry))
        s1_cost = (s1_usage_rec or {}).get("cost", {}).get("total_cost_usd")
        total_cost = None if s1_cost is None or s2_cost.total_cost_usd is None else round(s1_cost + s2_cost.total_cost_usd, 8)
        new_cost_this_run = aggregate_cost([estimate_cost(u, price_entry) for u in usages]).total_cost_usd if usages else 0.0
        s2_agg = aggregate_usage(s2_usages) if s2_usages else Usage()
        s1u = (s1_usage_rec or {}).get("usage", {})

        def add(a, b):
            return None if a is None or b is None else a + b

        sampling = {**src["sampling"], "verify": asdict(cfg), "verify_merge": MERGE_POLICY,
                    "verify_tag": f"verify@{cfg.interval_seconds}s/{MERGE_POLICY}"}
        base = {"run_id": run_id, "video_id": v["video_id"], "source_sha256": v["source_sha256"],
                "provider": provider.name, "model": provider.model, "mode": "two_stage",
                "requested_mode": "two_stage", "prompt_version": f"{src['prompt_version']}+{VERIFY_VERSION}",
                "sampling": sampling, "sampling_key": f"{src['sampling_key']}-ver{cfg.key()}{MERGE_POLICY}",
                "inference_settings": src.get("inference_settings"), "cache_key": f"{src['cache_key']}-ver{cfg.key()}{MERGE_POLICY}",
                "stage1_run_id": src["run_id"], "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        prediction = {**pred, "shots": merged, "attempt_count": len(merged)}
        append_jsonl(results_dir / "predictions.jsonl", {**base, "status": "ok", "prediction": prediction,
                                                         "verification_actions": actions, "verification_errors": errors,
                                                         "cache_hit": False})
        append_jsonl(results_dir / "usage.jsonl", {
            **base, "status": "ok", "requests": (s1_usage_rec or {}).get("requests", 1) + sum(1 for r in results if r[3]),
            "submitted_frames": add((s1_usage_rec or {}).get("submitted_frames"), n_frames),
            "duration_seconds": v["duration_seconds"], "original_total_frames": v["total_frames"],
            "latency_seconds": round(((s1_usage_rec or {}).get("latency_seconds") or 0) + stage2_latency, 3),
            "stage2_latency_seconds": stage2_latency,
            "usage": Usage(input_tokens_total=add(s1u.get("input_tokens_total"), s2_agg.input_tokens_total),
                           output_tokens_total=add(s1u.get("output_tokens_total"), s2_agg.output_tokens_total)).to_json(),
            "usage_source": "provider_reported (stage 1 + stage 2)",
            "cost": {"status": "estimated_from_provider_usage" if total_cost is not None else "partial_estimate_missing_fields",
                     "total_cost_usd": total_cost, "stage1_cost_usd": s1_cost, "stage2_cost_usd": s2_cost.total_cost_usd},
            "cost_this_run_usd": new_cost_this_run, "incurred_this_run": bool(usages), "cache_hit": False})
        log(logger, logging.INFO, "verified video", video_id=v["video_id"], candidates=len(jobs),
            dropped=actions.count("dropped"), errors=len(errors), cost_total=total_cost)
    return summary


# ---------------------------------------------------------------- stage 3: link shooter identities across segments

LINK_SYSTEM = (
    "You are given one frame per scoring attempt from the same video, each at the moment the ball leaves the "
    "shooter's hand or foot. Assign consistent anonymous identities: the same person must get the same id across "
    "attempts, different people different ids. Judge by clothing, build and appearance only. Return valid JSON."
)
LINK_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["assignments"],
    "properties": {"assignments": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["attempt", "person_id", "description"],
        "properties": {"attempt": {"type": "integer"}, "person_id": {"type": "string"},
                       "description": {"type": "string"}}}}},
}


def apply_links(shots: list[dict[str, Any]], assignments: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Replace shooter ids with linked ids (prefixed 'L'); attempts the model did not assign keep their old id."""
    by_attempt = {a["attempt"]: a for a in (assignments or [])}
    out = []
    for k, sh in enumerate(shots, start=1):
        sh = dict(sh)
        a = by_attempt.get(k)
        if a and a["person_id"].strip():
            sh["shooter_id_stage1"] = sh.get("shooter_id")
            sh["shooter_id"] = "L" + a["person_id"].strip()
            sh["shooter_label"] = a["description"][:120] or sh.get("shooter_label", "unknown")
        out.append(sh)
    return out


def run_linking(videos: list[dict[str, Any]], source: dict[str, dict[str, Any]], provider: Provider, max_retries: int,
                results_dir: Path = RESULTS_DIR, max_side: int = 768) -> dict[str, Any]:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-link-" + stable_hash(time.time(), 4)
    price_entry = find_entry(load_pricing(), provider.name, provider.model)
    cache = ResponseCache(results_dir / "cache")
    usage_by = {(u["run_id"], u["video_id"], u["cache_key"]): u for u in read_jsonl(results_dir / "usage.jsonl")}
    summary = {"run_id": run_id, "videos": 0, "requests": 0, "errors": 0}
    for v in videos:
        src = source.get(v["video_id"])
        if src is None:
            continue
        shots = src["prediction"]["shots"]
        usage, cost, err, assignments = None, None, None, None
        timed = [(k, anchor(s)) for k, s in enumerate(shots, start=1) if anchor(s) is not None]
        frames = []
        if len(timed) >= 2:
            recs = [extract_window(PROJECT_ROOT / v["relative_path"], v["video_id"], VERIFY_FRAMES_DIR, v["fps"],
                                   v["total_frames"], t, t, 1.0, max_side) for _, t in timed]
            timed = [kt for kt, rec in zip(timed, recs) if rec]        # an attempt without a readable frame keeps its id
            frames = [FrameInput(VERIFY_FRAMES_DIR / v["video_id"] / rec[0].path, rec[0].timestamp_seconds)
                      for rec in recs if rec]
        if len(frames) >= 2:
            task = ("Attempts in order: " + "; ".join(f"attempt {k} at t={t:.2f}s" for k, t in timed)
                    + f". Frame i corresponds to attempt {', '.join(str(k) for k, _ in timed)} respectively. Return one "
                    "assignment per attempt number with a short visual description of the person.")
            key = stable_hash({"video": v["source_sha256"], "model": provider.model, "version": LINK_VERSION,
                               "times": [round(t, 3) for _, t in timed], "max_side": max_side,
                               "repeat": (src.get("inference_settings") or {}).get("repeat", 0)}, 32)
            cached = cache.get(key)
            if cached:
                assignments, usage = cached["answer"]["assignments"], Usage(**cached["usage"])
            else:
                try:
                    res, _ = call_with_retries(lambda: provider.analyze_frames(LINK_SYSTEM, task, frames, LINK_SCHEMA),
                                               max_retries=max_retries)
                    summary["requests"] += 1
                    usage = res.usage
                    if res.parsed and isinstance(res.parsed.get("assignments"), list):
                        assignments = res.parsed["assignments"]
                        cache.put(key, {"answer": res.parsed, "usage": usage.to_json()})
                    else:
                        err = "invalid linking output"
                except ProviderError as e:
                    err = redact(str(e))[:300]
            cost = estimate_cost(usage, price_entry) if usage else None
        if err:
            summary["errors"] += 1
        linked = apply_links(shots, assignments) if assignments else shots
        src_usage = usage_by.get((src["run_id"], src["video_id"], src["cache_key"])) or {}
        src_cost = (src_usage.get("cost") or {}).get("total_cost_usd")
        link_cost = cost.total_cost_usd if cost else 0.0
        sampling = {**src["sampling"], "verify_tag": (src["sampling"].get("verify_tag") or "") + f"+{LINK_VERSION}"}
        base = {**{k: src[k] for k in ("video_id", "source_sha256", "provider", "model", "mode", "requested_mode",
                                       "inference_settings", "stage1_run_id") if k in src},
                "run_id": run_id, "prompt_version": f"{src['prompt_version']}+{LINK_VERSION}", "sampling": sampling,
                "sampling_key": f"{src['sampling_key']}-{LINK_VERSION}", "cache_key": f"{src['cache_key']}-{LINK_VERSION}",
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        append_jsonl(results_dir / "predictions.jsonl", {**base, "status": "ok", "prediction": {**src["prediction"], "shots": linked},
                                                         "link_error": err, "cache_hit": False})
        u_src = src_usage.get("usage") or {}

        def add(a, b):
            return None if a is None else a + (b or 0)

        append_jsonl(results_dir / "usage.jsonl", {
            **base, "status": "ok", "requests": (src_usage.get("requests") or 0) + (1 if usage else 0),
            "submitted_frames": add(src_usage.get("submitted_frames"), len(timed) if usage else 0),
            "duration_seconds": v["duration_seconds"], "latency_seconds": src_usage.get("latency_seconds"),
            "usage": Usage(input_tokens_total=add(u_src.get("input_tokens_total"), usage.input_tokens_total if usage else 0),
                           output_tokens_total=add(u_src.get("output_tokens_total"), usage.output_tokens_total if usage else 0)).to_json(),
            "cost": {"status": "estimated_from_provider_usage" if src_cost is not None and link_cost is not None else "partial_estimate_missing_fields",
                     "total_cost_usd": None if src_cost is None or link_cost is None else round(src_cost + link_cost, 8),
                     "link_cost_usd": link_cost},
            "cost_this_run_usd": link_cost or 0.0, "incurred_this_run": bool(usage), "cache_hit": False})
        summary["videos"] += 1
    return summary
