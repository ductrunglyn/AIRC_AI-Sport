"""Benchmark orchestration: per video -> frames -> provider call (or cache) -> predictions.jsonl + usage.jsonl."""

from __future__ import annotations

import logging
import math
from collections import Counter
import time
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..config import FRAMES_DIR, PROJECT_ROOT, RESULTS_DIR, BenchmarkSettings
from ..evaluation.matching import anchor
from ..jsonio import append_jsonl, stable_hash, write_json_atomic
from ..logging_setup import log, redact
from ..video.frames import FrameSet, SamplingConfig, extract_frames, subsample_evenly
from .cache import ResponseCache, cache_key
from .pricing import (STATUS_ESTIMATED, STATUS_PARTIAL, CostEstimate, estimate_cost, find_entry, heuristic_cost,
                      load_pricing)
from .prompt import PREDICTION_SCHEMA, PROMPT_VERSION, SYSTEM_PROMPT, task_text
from .providers import NATIVE_VIDEO_PROVIDERS
from .retry import call_with_retries
from .types import FrameInput, Provider, ProviderError, UnsupportedModeError, Usage

logger = logging.getLogger(__name__)

MODES = ("sampled_frames", "native_video", "event_focused", "segmented_frames")
SEGMENT_EDGE_TOLERANCE = 0.5   # s; a segment's shot is kept if its anchor is within the core window +- this
SEGMENT_DEDUP_SECONDS = 0.6    # s; shots from adjacent segments closer than this are treated as one
BENCH_FRAMES_DIR = FRAMES_DIR / "benchmark"


@dataclass
class RunOptions:
    mode: str
    dry_run: bool = True
    use_cache: bool = True
    allow_unknown_retry: bool = False
    fallback_to_frames: bool = False
    results_dir: Path = RESULTS_DIR
    repeat: int = 0   # >0: an independent repeat of the same configuration (own cache key and report group)


def sampling_config(settings: BenchmarkSettings, mode: str) -> SamplingConfig | None:
    if mode == "native_video":
        return None
    if mode == "segmented_frames":  # no whole-video cap: the frame budget applies per segment request
        return SamplingConfig(strategy="uniform", interval_seconds=settings.frame_interval_seconds,
                              max_frames=100_000, max_side=settings.frame_max_side)
    return SamplingConfig(strategy="event_focused" if mode == "event_focused" else "uniform",
                          interval_seconds=settings.frame_interval_seconds, max_frames=settings.max_frames,
                          max_side=settings.frame_max_side)


def sampling_descriptor(settings: BenchmarkSettings, mode: str) -> dict[str, Any]:
    cfg = sampling_config(settings, mode)
    if cfg is None:
        return {"strategy": "provider_native", "provider_fps": settings.native_video_fps}
    d = asdict(cfg)
    if mode == "segmented_frames":
        d.update(segment_seconds=settings.segment_seconds, segment_overlap_seconds=settings.segment_overlap_seconds,
                 max_frames_per_segment=settings.max_frames)
    return d


def make_segments(duration: float, seg_seconds: float, overlap: float) -> list[dict[str, float]]:
    """Core windows [start, end) tiling the video, each with `overlap` s of context on both sides.

    A trailing piece shorter than 30% of a segment is merged into the previous segment.
    """
    segs, start, k = [], 0.0, 0
    while start < duration - 1e-6:
        end = min(duration, start + seg_seconds)
        if duration - end < 0.3 * seg_seconds:
            end = duration
        segs.append({"index": k, "core_start": round(start, 3), "core_end": round(end, 3),
                     "context_start": round(max(0.0, start - overlap), 3),
                     "context_end": round(min(duration, end + overlap), 3)})
        start, k = end, k + 1
    return segs


def build_requests(fs: FrameSet | None, mode: str, settings: BenchmarkSettings) -> list[dict[str, Any]]:
    """One entry per API request: {"segment": dict | None, "frames": [FrameRecord] | None}."""
    if fs is None:
        return [{"segment": None, "frames": None}]
    if mode != "segmented_frames":
        return [{"segment": None, "frames": list(fs.frames)}]
    out = []
    for seg in make_segments(fs.duration_seconds, settings.segment_seconds, settings.segment_overlap_seconds):
        frames = [f for f in fs.frames if seg["context_start"] - 1e-6 <= f.timestamp_seconds <= seg["context_end"] + 1e-6]
        keep = set(subsample_evenly(list(range(len(frames))), settings.max_frames))
        out.append({"segment": seg, "frames": [f for i, f in enumerate(frames) if i in keep]})
    return out


def merge_segments(parts: list[tuple[dict[str, float], dict[str, Any]]]) -> tuple[dict[str, Any], dict[str, int]]:
    """Merge per-segment predictions: drop shots outside their core window, de-duplicate across boundaries.

    Shooter ids are NOT linked across segments (each request names shooters independently).
    """
    shots, dropped_outside = [], 0
    for seg, pred in parts:
        for n, sh in enumerate(pred["shots"]):
            a = anchor(sh)
            if a is not None and not (seg["core_start"] - SEGMENT_EDGE_TOLERANCE <= a < seg["core_end"] + SEGMENT_EDGE_TOLERANCE):
                dropped_outside += 1
                continue
            shots.append({**sh, "event_id": f"seg{seg['index']}_{n:02d}_{sh['event_id']}", "segment_index": seg["index"]})
    shots.sort(key=lambda x: (anchor(x) is None, anchor(x) or 0.0))
    kept, dropped_dup = [], 0
    for sh in shots:
        a = anchor(sh)
        prev = kept[-1] if kept else None
        if (a is not None and prev is not None and anchor(prev) is not None
                and prev["segment_index"] != sh["segment_index"] and abs(a - anchor(prev)) < SEGMENT_DEDUP_SECONDS):
            dropped_dup += 1
            continue
        kept.append(sh)
    summary = " ".join(f"[{seg['core_start']:.0f}-{seg['core_end']:.0f}s] {pred['video_summary']}" for seg, pred in parts)
    sports = Counter(p.get("sport") for _, p in parts if p.get("sport") not in (None, "unknown"))
    merged = {"video_summary": summary, "sport": sports.most_common(1)[0][0] if sports else (parts[0][1].get("sport") if parts else None),
              "attempt_count": sum(p.get("attempt_count") or 0 for _, p in parts), "shots": kept}
    return merged, {"dropped_outside_core": dropped_outside, "dropped_duplicates": dropped_dup}


def aggregate_usage(usages: list[Usage]) -> Usage:
    """Sum per-request usage; a field is None if any request did not report it."""
    if len(usages) == 1:
        return usages[0]

    def total(field: str) -> int | None:
        vals = [getattr(u, field) for u in usages]
        return None if any(v is None for v in vals) else sum(vals)

    mods = [u.modality_input_tokens for u in usages]
    modality = None
    if mods and all(m is not None for m in mods):
        modality = {}
        for m in mods:
            for k, val in m.items():
                modality[k] = modality.get(k, 0) + val
    return Usage(input_tokens_total=total("input_tokens_total"), cached_input_tokens=total("cached_input_tokens"),
                 cache_write_tokens=total("cache_write_tokens"), output_tokens_total=total("output_tokens_total"),
                 reasoning_tokens=total("reasoning_tokens"), modality_input_tokens=modality,
                 raw={"per_request": [u.raw for u in usages]})


def aggregate_cost(costs: list[CostEstimate]) -> CostEstimate:
    """Sum per-request estimates (tier thresholds were applied per request)."""
    if len(costs) == 1:
        return costs[0]
    if not costs:
        return estimate_cost(None, None)
    totals = [c.total_cost_usd for c in costs]
    if any(t is None for t in totals):
        statuses = sorted({c.status for c in costs})
        return CostEstimate(statuses[0] if len(statuses) == 1 else STATUS_PARTIAL, None, None, None,
                            costs[0].pricing_entry_id, [f"{sum(t is None for t in totals)}/{len(costs)} requests lack a cost"])
    status = STATUS_ESTIMATED if all(c.status == STATUS_ESTIMATED for c in costs) else STATUS_PARTIAL
    return CostEstimate(status, round(sum(c.input_cost_usd for c in costs), 8), round(sum(c.output_cost_usd for c in costs), 8),
                        round(sum(totals), 8), costs[0].pricing_entry_id,
                        [f"sum of {len(costs)} per-request estimates; not an invoice"])


def _new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]


# ---------- dry-run heuristics (clearly labelled, never used for reported actual usage) ----------

def heuristic_input_tokens(provider: str, mode: str, fs: FrameSet | None, duration: float, native_fps: float,
                           text_chars: int, model: str = "") -> tuple[int, str]:
    text_tokens = text_chars // 4 + (15 * len(fs.frames) if fs else 0)
    if mode == "native_video":
        return int(duration * (258 * native_fps + 32)) + text_tokens, "gemini video ~258 tok/frame + 32 tok/s audio"
    assert fs is not None
    if provider == "anthropic":
        img = sum(math.ceil(f.width * f.height / 750) for f in fs.frames)
        return img + text_tokens, "anthropic image tokens ~ w*h/750"
    if provider == "gemini" and model.startswith("gemini-3"):
        # measured 2026-10-17: gemini-3.5-flash-lite reported 661,100 IMAGE tokens for 601 frames of 432x768
        return 1100 * len(fs.frames) + text_tokens, "gemini-3.x ~1100 tok/image (measured, default media resolution)"
    if provider == "gemini":
        img = sum(258 * math.ceil(f.width / 768) * math.ceil(f.height / 768) for f in fs.frames)
        return img + text_tokens, "gemini image ~258 tok per 768px tile (varies by model/media_resolution)"
    if provider == "openai":
        img = sum(85 + 170 * math.ceil(f.width / 512) * math.ceil(f.height / 512) for f in fs.frames)
        return img + text_tokens, "openai high-detail tile formula (model-dependent; rough)"
    return text_tokens, "text only"


HEURISTIC_OUTPUT_TOKENS = 2000


# ---------- main loop ----------

def run_benchmark(
    videos: list[dict[str, Any]],
    settings: BenchmarkSettings,
    opts: RunOptions,
    provider_factory: Callable[[BenchmarkSettings], Provider] | None = None,
    confirm: Callable[[dict[str, Any]], bool] | None = None,
    verified_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Run (or dry-run) the benchmark. In dry-run mode no provider object is created and no network call is made."""
    if opts.mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    effective_mode = opts.mode
    fallback_reason = None
    if opts.mode == "native_video" and settings.provider not in NATIVE_VIDEO_PROVIDERS | {"mock"}:
        if not opts.fallback_to_frames:
            raise UnsupportedModeError(f"provider {settings.provider!r} has no native video adapter; "
                                       "use --mode sampled_frames or --fallback-to-frames")
        effective_mode, fallback_reason = "sampled_frames", f"native video unsupported by {settings.provider}"

    run_id = _new_run_id()
    pricing_entries = load_pricing()
    price_entry = find_entry(pricing_entries, settings.provider, settings.model)
    cfg = sampling_config(settings, effective_mode)
    sampling = sampling_descriptor(settings, effective_mode)

    # Prepare frames locally (no network) and the plan.
    plan_videos = []
    framesets: dict[str, FrameSet | None] = {}
    for v in videos:
        fs = None
        if cfg is not None:
            fs = extract_frames(PROJECT_ROOT / v["relative_path"], v["video_id"], BENCH_FRAMES_DIR,
                                v["fps"], v["total_frames"], cfg)
        framesets[v["video_id"]] = fs
        reqs = build_requests(fs, effective_mode, settings)
        in_tok, basis, n_sent = 0, "", 0
        for rq in reqs:
            sub = None if rq["frames"] is None else replace(fs, frames=rq["frames"])
            task = task_text(duration=v["duration_seconds"], fps=v["fps"], width=v["width"], height=v["height"],
                             mode=effective_mode, n_frames=len(rq["frames"]) if rq["frames"] is not None else None,
                             native_fps=settings.native_video_fps, segment=rq["segment"])
            tok, basis = heuristic_input_tokens(settings.provider, effective_mode, sub, v["duration_seconds"],
                                                settings.native_video_fps, len(SYSTEM_PROMPT) + len(task), settings.model)
            in_tok += tok
            n_sent += len(rq["frames"]) if rq["frames"] is not None else 0
        est = heuristic_cost(in_tok, HEURISTIC_OUTPUT_TOKENS * len(reqs), price_entry)
        plan_videos.append({
            "video_id": v["video_id"], "duration_seconds": v["duration_seconds"],
            "original_total_frames": v["total_frames"],
            "candidate_frames": fs.candidate_frames if fs else None,
            "unique_extracted_frames": fs.after_dedup_frames if fs else None,
            "submitted_frames": n_sent if fs else None,
            "requests": len(reqs),
            "provider_sampled_frames_estimate": round(v["duration_seconds"] * settings.native_video_fps) if not fs else None,
            "heuristic_input_tokens": in_tok, "heuristic_output_tokens": HEURISTIC_OUTPUT_TOKENS * len(reqs),
            "heuristic_basis": basis, "heuristic_cost": est.to_json(),
            "has_verified_ground_truth": (v["video_id"] in verified_ids) if verified_ids is not None else None,
        })
    costs = [p["heuristic_cost"]["total_cost_usd"] for p in plan_videos]
    plan = {
        "run_id": run_id, "dry_run": opts.dry_run, "provider": settings.provider, "model": settings.model,
        "requested_mode": opts.mode, "mode": effective_mode, "fallback_reason": fallback_reason,
        "prompt_version": PROMPT_VERSION, "sampling": sampling, "pricing_entry": price_entry.get("id") if price_entry else None,
        "video_count": len(videos),
        "total_submitted_frames": sum(p["submitted_frames"] or 0 for p in plan_videos),
        "heuristic_total_cost_usd": round(sum(costs), 6) if costs and all(c is not None for c in costs) else None,
        "uploads": ("whole video files to the provider's file store" if effective_mode == "native_video"
                    else "JPEG frames (base64) in the request body"),
        "videos": plan_videos,
        "note": "Token and cost figures in this plan are PRE-RUN HEURISTICS, not provider-reported usage.",
    }

    if opts.dry_run:
        write_json_atomic(opts.results_dir / f"dry_run_plan_{effective_mode}.json", plan)
        log(logger, logging.INFO, "dry run complete - no API requests made", videos=len(videos),
            frames=plan["total_submitted_frames"], heuristic_cost_usd=plan["heuristic_total_cost_usd"])
        return plan

    if confirm is not None and not confirm(plan):
        log(logger, logging.WARNING, "run cancelled by user")
        plan["cancelled"] = True
        return plan

    from .providers import get_provider
    provider = (provider_factory or get_provider)(settings)
    cache = ResponseCache(opts.results_dir / "cache")
    inference = provider.inference_settings()
    if opts.repeat:
        inference = {**inference, "repeat": opts.repeat}
    summary = {"run_id": run_id, "ok": 0, "errors": 0, "cache_hits": 0}

    for v, p in zip(videos, plan_videos):
        fs = framesets[v["video_id"]]
        key = cache_key(video_sha256=v["source_sha256"], provider=settings.provider, model=settings.model,
                        prompt_version=PROMPT_VERSION, mode=effective_mode, sampling=sampling, inference=inference)
        base = {"run_id": run_id, "video_id": v["video_id"], "source_sha256": v["source_sha256"],
                "provider": settings.provider, "model": settings.model, "mode": effective_mode,
                "requested_mode": opts.mode, "prompt_version": PROMPT_VERSION, "sampling": sampling,
                "sampling_key": (fs.config_key + ("-seg" + stable_hash(sampling, 6) if effective_mode == "segmented_frames" else "")
                                 if fs else "native"), "inference_settings": inference,
                "cache_key": key, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        frame_info = {k: p[k] for k in ("original_total_frames", "candidate_frames", "unique_extracted_frames",
                                         "submitted_frames", "provider_sampled_frames_estimate", "duration_seconds")}
        if fs is not None and not fs.frames:        # asked without pictures, a model answers "no attempts"
            summary["errors"] += 1
            append_jsonl(opts.results_dir / "predictions.jsonl", {**base, "status": "error", "failed_segment": None,
                                                                   "error": "no frame of the video could be read",
                                                                   "prediction": None, "cache_hit": False})
            log(logger, logging.ERROR, "no frame of the video could be read; nothing was sent", video_id=v["video_id"])
            continue
        cached = cache.get(key) if opts.use_cache else None
        if cached:
            summary["cache_hits"] += 1
            append_jsonl(opts.results_dir / "predictions.jsonl", {**base, **cached["prediction_record"], "cache_hit": True})
            append_jsonl(opts.results_dir / "usage.jsonl", {**base, **frame_info, **cached["usage_record"],
                                                             "cache_hit": True, "incurred_this_run": False})
            summary["ok"] += 1
            continue

        reqs = build_requests(fs, effective_mode, settings)
        done: list[dict[str, Any]] = []      # per successful request: result, stats, latency, segment
        failure: dict[str, Any] | None = None
        for rq in reqs:
            task = task_text(duration=v["duration_seconds"], fps=v["fps"], width=v["width"], height=v["height"],
                             mode=effective_mode, n_frames=len(rq["frames"]) if rq["frames"] is not None else None,
                             native_fps=settings.native_video_fps, segment=rq["segment"])
            if rq["frames"] is not None:
                base_dir = BENCH_FRAMES_DIR / fs.video_id / fs.config_key
                frames = [FrameInput(base_dir / f.path, f.timestamp_seconds) for f in rq["frames"]]
                call = lambda task=task, frames=frames: provider.analyze_frames(SYSTEM_PROMPT, task, frames, PREDICTION_SCHEMA)  # noqa: E731
            else:
                vpath = PROJECT_ROOT / v["relative_path"]
                call = lambda task=task: provider.analyze_video(SYSTEM_PROMPT, task, vpath, settings.native_video_fps, PREDICTION_SCHEMA)  # noqa: E731
            t0 = time.monotonic()
            try:
                result, stats = call_with_retries(call, max_retries=settings.max_retries,
                                                  allow_unknown_retry=opts.allow_unknown_retry)
            except ProviderError as e:
                failure = {"error": e, "stats": getattr(e, "stats", None), "latency": round(time.monotonic() - t0, 3),
                           "segment": rq["segment"]}
                break
            done.append({"result": result, "stats": stats, "latency": round(time.monotonic() - t0, 3),
                         "segment": rq["segment"], "n_frames": len(rq["frames"]) if rq["frames"] is not None else None})

        usage = aggregate_usage([d["result"].usage for d in done]) if done else Usage()
        cost = aggregate_cost([estimate_cost(d["result"].usage, price_entry) for d in done]) if done else estimate_cost(None, price_entry)
        req_ids = [d["result"].request_id for d in done]
        common_usage = {
            "requests": len(reqs), "requests_completed": len(done), "request_ids": req_ids,
            "request_id": req_ids[0] if len(req_ids) == 1 else None,
            "latency_seconds": round(sum(d["latency"] for d in done) + (failure["latency"] if failure else 0), 3),
            "attempts": sum(d["stats"].attempts for d in done) + ((failure["stats"].attempts if failure["stats"] else 1) if failure else 0),
            "retry_count": sum(d["stats"].retries for d in done) + ((failure["stats"].retries if failure["stats"] else 0) if failure else 0),
            "attempt_errors": [x for d in done for x in d["stats"].errors] + ((failure["stats"].errors if failure["stats"] else []) if failure else []),
            "possible_duplicate_charge": any(d["stats"].possible_duplicate_charge for d in done) or bool(
                failure and ((failure["stats"] and failure["stats"].possible_duplicate_charge) or failure["error"].completion_unknown)),
            "usage": usage.to_json(), "usage_source": "provider_reported", "cost": cost.to_json(),
            "segments": [{**(d["segment"] or {}), "n_frames": d["n_frames"], "request_id": d["result"].request_id}
                         for d in done] if effective_mode == "segmented_frames" else None,
        }

        if failure is not None:
            e = failure["error"]
            summary["errors"] += 1
            append_jsonl(opts.results_dir / "predictions.jsonl", {**base, "status": "error", "error": redact(str(e))[:1000],
                                                                   "failed_segment": failure["segment"],
                                                                   "prediction": None, "cache_hit": False})
            note = ("request outcome unknown - the provider may have billed it" if e.completion_unknown
                    else "failed request; normally not billed")
            if done:
                note += f"; {len(done)} earlier request(s) of this video succeeded and are included in usage/cost"
            append_jsonl(opts.results_dir / "usage.jsonl", {**base, **frame_info, **common_usage, "status": "error",
                                                             "cost_accounting_note": note, "cache_hit": False,
                                                             "incurred_this_run": True})
            log(logger, logging.ERROR, "provider request failed", video_id=v["video_id"], error=redact(str(e))[:300],
                request_id=e.request_id, segment=failure["segment"])
            continue

        normalized = [normalize_prediction(d["result"].parsed) for d in done]
        schema_errors = [err for _p, errs in normalized for err in errs]
        if any(p_ is None for p_, _ in normalized) or schema_errors:
            prediction, status, merge_info = None, "invalid_output", None
        elif effective_mode == "segmented_frames":
            prediction, merge_info = merge_segments([(d["segment"], p_) for d, (p_, _) in zip(done, normalized)])
            status = "ok"
        else:
            prediction, merge_info, status = normalized[0][0], None, "ok"
        missing = [k for k in ("input_tokens_total", "output_tokens_total", "modality_input_tokens")
                   if getattr(usage, k) is None]
        last = done[-1]["result"]
        pred_rec = {"status": status, "prediction": prediction, "schema_errors": schema_errors[:20],
                    "raw_text": [d["result"].text for d in done] if status != "ok" else None,
                    "request_id": common_usage["request_id"], "request_ids": req_ids, "merge": merge_info,
                    "model_version": last.model_version, "finish_reason": last.finish_reason}
        usage_rec = {"status": status, "model_version": last.model_version, **common_usage, "missing_usage_fields": missing}
        append_jsonl(opts.results_dir / "predictions.jsonl", {**base, **pred_rec, "cache_hit": False})
        append_jsonl(opts.results_dir / "usage.jsonl", {**base, **frame_info, **usage_rec, "cache_hit": False,
                                                         "incurred_this_run": True})
        if status == "ok":
            cache.put(key, {"prediction_record": pred_rec, "usage_record": usage_rec})
            summary["ok"] += 1
        else:
            summary["errors"] += 1
        log(logger, logging.INFO, "video analyzed", video_id=v["video_id"], status=status, requests=len(done),
            latency_s=common_usage["latency_seconds"], input_tokens=usage.input_tokens_total,
            output_tokens=usage.output_tokens_total, est_cost_usd=cost.total_cost_usd)
    return {**plan, "summary": summary}


def normalize_prediction(parsed: dict[str, Any] | None) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate against the output contract; derive release (bracket midpoint) and release_to_ground_seconds."""
    import jsonschema

    if parsed is None:
        return None, ["response was not valid JSON"]
    errors = [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
              for e in jsonschema.Draft202012Validator(PREDICTION_SCHEMA).iter_errors(parsed)]
    if errors:
        return parsed, errors[:20]
    out = {"video_summary": parsed["video_summary"], "sport": parsed.get("sport"),
           "attempt_count": parsed.get("attempt_count"), "shots": []}
    for s in parsed["shots"]:
        s = dict(s)
        # v1.2+: release = midpoint of the last in-hand frame and the first ball-free frame, when both are given
        a, b = s.get("last_frame_in_hand_seconds"), s.get("first_frame_ball_free_seconds")
        if a is not None and b is not None and b >= a:
            s["release_seconds_model"] = s.get("release_seconds")
            s["release_seconds"] = round((a + b) / 2, 3)
        rel, gnd = s.get("release_seconds"), s.get("first_ground_contact_seconds")
        s["release_to_ground_seconds"] = (round(gnd - rel, 4) if rel is not None and gnd is not None
                                          and s.get("ground_contact_status") == "observed" and gnd > rel else None)
        out["shots"].append(s)
    return out, []


def replace_settings(settings: BenchmarkSettings, **kw: Any) -> BenchmarkSettings:
    return replace(settings, **{k: v for k, v in kw.items() if v is not None})
