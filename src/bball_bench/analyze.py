"""Analyze any video file with the final 3-stage pipeline (no ground truth or manifest needed).

Stage 1 segmented detection -> stage 2 dense verification -> stage 3 shooter linking, exactly as benchmarked
(see llm/runner.py and llm/verify.py). Every request and its usage is logged to `<out_dir>/predictions.jsonl` and
`<out_dir>/usage.jsonl`, separate from the benchmark logs; `<out_dir>/result.json` holds the readable result.

Backend contract (what a server/API layer relies on):
- Input is checked before anything is sent (`check_input`, limits in `AnalysisLimits`).
- Every expected failure raises `AnalysisError` with a stable `code` from `ERROR_CODES`.
- The result follows `RESULT_SCHEMA` (version `RESULT_VERSION`) and is validated before it is returned.
- Stage-2/3 failures do not fail the analysis: the affected values fall back to stage 1 and are listed in `warnings`.
- `progress(stage, info)` is called at the start and end of every stage.
"""

from __future__ import annotations

import os
import re
import shutil
from collections import Counter
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import VIDEO_EXTENSIONS, BenchmarkSettings, effective_effort, load_env
from .evaluation.matching import anchor
from .jsonio import read_jsonl, sha256_file, write_json_atomic
from .llm import runner as runner_mod
from .llm import verify as verify_mod
from .llm.prompt import PROMPT_VERSION
from .llm.runner import RunOptions, run_benchmark
from .llm.types import ConfigurationError, Provider
from .llm.verify import LINK_VERSION, MERGE_POLICY, VERIFY_VERSION, VerifyConfig, run_linking, run_verification, select_stage1
from .video.discovery import probe_video
from .video.frames import decodable_copy

RESULT_VERSION = "1.0.0"

# code -> category. Categories let an API map errors to HTTP status: input -> 4xx, config/upstream/internal -> 5xx.
ERROR_CODES = {
    "video_not_found": "input",
    "unsupported_format": "input",
    "file_too_large": "input",
    "video_unreadable": "input",
    "video_too_short": "input",
    "video_too_long": "input",
    "config_error": "config",           # provider/model/key missing or invalid
    "provider_error": "upstream",       # stage-1 request failed after retries
    "invalid_model_output": "upstream", # stage-1 answer did not follow the output schema
    "invalid_result": "internal",       # result failed RESULT_SCHEMA (a bug, not a user error)
}


class AnalysisError(Exception):
    """Expected analysis failure with a stable machine-readable code. Messages never contain secrets."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code {code!r}")
        super().__init__(message)
        self.code = code
        self.category = ERROR_CODES[code]
        self.details = details or {}

    def to_json(self) -> dict[str, Any]:
        return {"code": self.code, "category": self.category, "message": str(self), "details": self.details}


@dataclass(frozen=True)
class AnalysisLimits:
    min_duration_seconds: float = 1.0
    max_duration_seconds: float = 600.0     # ~$0.25 and ~30-40 min of processing at the default settings
    max_file_bytes: int = 1_000_000_000

    @classmethod
    def from_env(cls) -> "AnalysisLimits":
        load_env()
        d = cls()
        dur = os.environ.get("ANALYZE_MAX_DURATION_SECONDS", "").strip()
        mb = os.environ.get("ANALYZE_MAX_FILE_MB", "").strip()
        return replace(d, max_duration_seconds=float(dur) if dur else d.max_duration_seconds,
                       max_file_bytes=int(float(mb) * 1_000_000) if mb else d.max_file_bytes)


_N = {"type": ["number", "null"]}
_S = {"type": ["string", "null"]}
_INT = {"type": "integer", "minimum": 0}
RESULT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["schema_version", "status", "analyzed_at", "video", "pipeline", "sport", "summary", "attempts",
                 "outcome_counts", "scoreboard", "winner", "usage", "warnings", "logs", "caveats"],
    "properties": {
        "schema_version": {"const": RESULT_VERSION},
        "status": {"const": "ok"},
        "analyzed_at": {"type": "string"},
        "video": {"type": "object", "required": ["video_id", "source_filename", "source_sha256", "duration_seconds",
                                                 "fps", "width", "height", "total_frames", "path"],
                  "properties": {"video_id": {"type": "string"}, "source_sha256": {"type": "string"},
                                 "duration_seconds": {"type": "number"}, "fps": {"type": "number"},
                                 "width": {"type": "integer"}, "height": {"type": "integer"},
                                 "total_frames": {"type": "integer"}}},
        "pipeline": {"type": "object", "required": ["provider", "model", "prompt", "stages", "frame_interval_seconds"],
                     "properties": {"stages": {"type": "array", "items": {"enum": ["detect", "verify", "link"]}}}},
        "sport": {"enum": ["basketball", "soccer", "other", "unknown", None]},
        "summary": _S,
        "attempts": {"type": "array", "items": {
            "type": "object",
            "required": ["n", "release_seconds", "shooter_id", "shooter_label", "outcome", "evidence", "confidence",
                         "first_ground_contact_seconds"],
            "properties": {"n": {"type": "integer", "minimum": 1}, "release_seconds": _N, "shooter_id": _S,
                           "shooter_label": _S, "outcome": {"enum": ["made", "missed", "uncertain"]}, "evidence": _S,
                           "confidence": {"enum": ["low", "medium", "high", None]},
                           "first_ground_contact_seconds": _N}}},
        "outcome_counts": {"type": "object", "additionalProperties": _INT},
        "scoreboard": {"type": "object", "additionalProperties": {
            "type": "object", "required": ["label", "attempts", "made", "missed", "uncertain"],
            "properties": {"label": {"type": "string"}, "attempts": _INT, "made": _INT, "missed": _INT,
                           "uncertain": _INT}}},
        "winner": {"oneOf": [{"type": "null"}, {"type": "object", "required": ["people", "made"],
                                                 "properties": {"people": {"type": "array", "items": {"type": "string"}},
                                                                "made": _INT}}]},
        "usage": {"type": "object", "required": ["requests", "input_tokens", "output_tokens", "estimated_cost_usd",
                                                 "latency_seconds"]},
        "warnings": {"type": "array", "items": {"type": "object", "required": ["code", "message"],
                                                "properties": {"code": {"type": "string"}, "message": {"type": "string"}}}},
        "logs": {"type": "object"},
        "caveats": {"type": "string"},
    },
}


def check_input(path: Path, limits: AnalysisLimits | None = None) -> dict[str, Any]:
    """Validate a file before any frame is extracted or sent. Returns its manifest-style entry."""
    limits = limits or AnalysisLimits()
    path = Path(path)
    if not path.is_file():
        raise AnalysisError("video_not_found", f"no such file: {path}")
    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise AnalysisError("unsupported_format", f"unsupported file type {path.suffix!r}",
                            {"allowed": sorted(VIDEO_EXTENSIONS)})
    size = path.stat().st_size
    if size > limits.max_file_bytes:
        raise AnalysisError("file_too_large", f"file is {size / 1e6:.0f} MB; limit {limits.max_file_bytes / 1e6:.0f} MB",
                            {"bytes": size, "limit_bytes": limits.max_file_bytes})
    meta = probe_video(path)
    if not meta["readable"] or not meta["fps"] or not meta["total_frames"] or not meta["width"]:
        raise AnalysisError("video_unreadable", f"cannot decode video metadata: {path.name}")
    dur = meta["duration_seconds"]
    if dur < limits.min_duration_seconds:
        raise AnalysisError("video_too_short", f"video is {dur:.1f} s; minimum {limits.min_duration_seconds:.0f} s",
                            {"duration_seconds": dur})
    if dur > limits.max_duration_seconds:
        raise AnalysisError("video_too_long", f"video is {dur:.0f} s; limit {limits.max_duration_seconds:.0f} s",
                            {"duration_seconds": dur, "limit_seconds": limits.max_duration_seconds})
    return video_entry(path, meta)


def video_entry(path: Path, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Manifest-style entry for an arbitrary file. relative_path is absolute (Path joins keep it as is)."""
    path = path.resolve()
    meta = meta or probe_video(path)
    if not meta["readable"] or not meta["fps"] or not meta["total_frames"]:
        raise AnalysisError("video_unreadable", f"cannot decode video metadata: {path.name}")
    sha = sha256_file(path)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", path.stem).strip("_").lower() or "video"
    return {"video_id": f"{stem}_{sha[:8]}", "relative_path": str(path), "source_filename": path.name,
            "source_sha256": sha, **meta}


def _latest(out_dir: Path, pred: Callable[[dict[str, Any]], bool]) -> dict[str, Any] | None:
    best = None
    for r in read_jsonl(out_dir / "predictions.jsonl"):
        if r.get("status") == "ok" and pred(r) and (best is None or r["created_at"] >= best["created_at"]):
            best = r
    return best


def _usage_for(out_dir: Path, rec: dict[str, Any]) -> dict[str, Any] | None:
    for u in read_jsonl(out_dir / "usage.jsonl"):
        if u["run_id"] == rec["run_id"] and u["cache_key"] == rec["cache_key"]:
            return u
    return None


def _stage1_error(out_dir: Path, video_id: str, run_id: str) -> AnalysisError:
    """Classify a failed stage-1 run from its predictions.jsonl record."""
    rec = None
    for r in read_jsonl(out_dir / "predictions.jsonl"):
        if r["video_id"] == video_id and r["run_id"] == run_id:
            rec = r
    if rec is not None and rec.get("status") == "invalid_output":
        return AnalysisError("invalid_model_output", "the model's stage-1 answer did not follow the output schema",
                             {"schema_errors": (rec.get("schema_errors") or [])[:3]})
    msg = (rec or {}).get("error") or "stage-1 request failed"
    return AnalysisError("provider_error", f"stage 1 failed: {msg}"[:500], {"failed_segment": (rec or {}).get("failed_segment")})


def scoreboard(shots: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    """Per-person made/attempt counts and the winner (only if >= 2 people with >= 2 attempts each)."""
    board: dict[str, dict[str, Any]] = {}
    for s in shots:
        pid = s.get("shooter_id") or "unknown"
        b = board.setdefault(pid, {"label": s.get("shooter_label") or "unknown", "attempts": 0, "made": 0, "missed": 0,
                                   "uncertain": 0})
        b["attempts"] += 1
        b[s.get("made_missed", "uncertain")] += 1
    contenders = {k: b for k, b in board.items() if k != "unknown" and b["attempts"] >= 2}
    winner = None
    if len(contenders) >= 2:
        best = max(b["made"] for b in contenders.values())
        winner = {"people": sorted(k for k, b in contenders.items() if b["made"] == best), "made": best}
    return board, winner


def validate_result(result: dict[str, Any]) -> None:
    import jsonschema

    errors = [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
              for e in jsonschema.Draft202012Validator(RESULT_SCHEMA).iter_errors(result)]
    if errors:
        raise AnalysisError("invalid_result", "result does not match RESULT_SCHEMA", {"errors": errors[:5]})


def analyze_video(path: Path, settings: BenchmarkSettings, out_dir: Path, *, interval: float = 0.5,
                  verify: bool = True, link: bool = True, workers: int = 4,
                  provider_factory: Callable[[BenchmarkSettings], Provider] | None = None,
                  confirm: Callable[[dict[str, Any]], bool] | None = None, dry_run: bool = False,
                  limits: AnalysisLimits | None = None, progress: Callable[[str, dict[str, Any]], None] | None = None,
                  keep_frames: bool = True, detect_effort: str | None = None,
                  only_between: tuple[float, float] | None = None) -> dict[str, Any]:
    """Run the pipeline on one file and return the readable result (also written to out_dir/result.json).

    detect_effort: another reasoning effort for stage 1 only (the real-time path); None = the settings' own.
    only_between: keep only attempts released in this part of the file (the real-time path's overlapping chunks).

    Raises AnalysisError for invalid input, configuration problems and stage-1 failures.
    """
    from .llm.providers import get_provider

    def report(stage: str, **info: Any) -> None:
        if progress is not None:
            progress(stage, info)

    v = check_input(path, limits)
    report("input", status="finished", video_id=v["video_id"], duration_seconds=v["duration_seconds"])
    # Frames of a video this OpenCV cannot decode come from an H.264 copy; its id, hash and name stay the original's.
    src = decodable_copy(Path(v["relative_path"]), runner_mod.BENCH_FRAMES_DIR / "_decodable", v["source_sha256"][:16])
    seen = v
    if str(src) != v["relative_path"]:
        copy = probe_video(src)
        seen = {**v, "relative_path": str(src), "fps": copy["fps"], "total_frames": copy["total_frames"]}
    settings = replace(settings, frame_interval_seconds=interval)
    out_dir.mkdir(parents=True, exist_ok=True)
    factory = provider_factory or get_provider
    plan = run_benchmark([seen], settings, RunOptions(mode="segmented_frames", dry_run=True, results_dir=out_dir))
    if not plan["videos"][0]["submitted_frames"]:
        raise AnalysisError("video_unreadable", f"no frame of the video could be decoded: {path.name}")
    if dry_run:
        return {"dry_run": True, "video": v, "plan": plan}
    if confirm is not None and not confirm(plan):
        return {"cancelled": True, "video": v, "plan": plan}

    warnings: list[dict[str, str]] = []
    try:
        # stage 1 (cached per out_dir: re-running the same file and settings does not call the API again)
        report("detect", status="started", requests=plan["videos"][0]["requests"])
        s1_settings = settings if detect_effort is None else replace(settings, reasoning_effort=detect_effort)
        s1 = run_benchmark([seen], s1_settings, RunOptions(mode="segmented_frames", dry_run=False, results_dir=out_dir),
                           provider_factory=factory)
        effort = effective_effort(s1_settings) if settings.provider == "openai" else ""   # only this effort's result counts
        stage1 = select_stage1(out_dir, settings.provider, settings.model, PROMPT_VERSION, "segmented_frames", interval, 0,
                               effort)
        if s1["summary"]["errors"] or v["video_id"] not in stage1:
            raise _stage1_error(out_dir, v["video_id"], s1["run_id"])
        final = stage1[v["video_id"]]
        n_candidates = len(final["prediction"]["shots"])
        report("detect", status="finished", attempts=n_candidates,
               candidate_seconds=[t for t in map(anchor, final["prediction"]["shots"]) if t is not None])
        stages = ["detect"]
        provider = factory(settings) if (verify or link) else None
        cfg = VerifyConfig()
        if verify:
            report("verify", status="started", attempts=n_candidates)
            run_verification([seen], stage1, provider, cfg, settings.max_retries, results_dir=out_dir, workers=workers,
                             only_between=only_between)
            ver = _latest(out_dir, lambda r: r["mode"] == "two_stage" and r["prompt_version"] == f"{PROMPT_VERSION}+{VERIFY_VERSION}"
                          and r["sampling"].get("verify_merge") == MERGE_POLICY and r["source_sha256"] == v["source_sha256"])
            if ver is None:
                warnings.append({"code": "verify_failed", "message": "stage 2 produced no result; stage-1 values kept"})
            else:
                final = ver
                if ver.get("verification_errors"):
                    warnings.append({"code": "verify_partial",
                                     "message": f"{len(ver['verification_errors'])}/{n_candidates} attempts could not be "
                                                f"verified; their stage-1 values were kept"})
                stages.append("verify")
            report("verify", status="finished", attempts=len(final["prediction"]["shots"]))
        if link:
            report("link", status="started")
            src_prompt = final["prompt_version"]
            run_linking([seen], {v["video_id"]: final}, provider, settings.max_retries, results_dir=out_dir)
            lnk = _latest(out_dir, lambda r: r["prompt_version"] == f"{src_prompt}+{LINK_VERSION}"
                          and r["source_sha256"] == v["source_sha256"])
            if lnk is None or lnk.get("link_error"):
                warnings.append({"code": "link_failed", "message": "shooter linking failed; ids are per 15 s segment "
                                 f"and may not match across segments ({(lnk or {}).get('link_error') or 'no result'})"[:300]})
            if lnk is not None:
                final = lnk
                if not lnk.get("link_error"):
                    stages.append("link")
            report("link", status="finished")
    except ConfigurationError as e:
        raise AnalysisError("config_error", str(e)) from None

    usage = _usage_for(out_dir, final) or {}
    shots = sorted(final["prediction"]["shots"], key=lambda s: (anchor(s) is None, anchor(s) or 0.0))
    board, winner = scoreboard(shots)
    result = {
        "schema_version": RESULT_VERSION,
        "status": "ok",
        "analyzed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "video": {k: v[k] for k in ("video_id", "source_filename", "source_sha256", "duration_seconds", "fps", "width",
                                     "height", "total_frames")} | {"path": v["relative_path"]},
        "pipeline": {"provider": settings.provider, "model": settings.model, "prompt": final["prompt_version"],
                     "stages": stages, "frame_interval_seconds": interval, "verify": asdict(cfg) if verify else None},
        "sport": final["prediction"].get("sport"),
        "summary": final["prediction"].get("video_summary"),
        "attempts": [{
            "n": i, "release_seconds": s.get("release_seconds"), "shooter_id": s.get("shooter_id"),
            "shooter_label": s.get("shooter_label"), "outcome": s.get("made_missed"),
            "evidence": s.get("outcome_evidence"), "confidence": s.get("confidence"),
            "first_ground_contact_seconds": s.get("first_ground_contact_seconds"),
        } for i, s in enumerate(shots, start=1)],
        "outcome_counts": dict(Counter(s.get("made_missed") for s in shots)),
        "scoreboard": board,
        "winner": winner,
        "usage": {"requests": usage.get("requests"), "input_tokens": (usage.get("usage") or {}).get("input_tokens_total"),
                  "output_tokens": (usage.get("usage") or {}).get("output_tokens_total"),
                  "estimated_cost_usd": (usage.get("cost") or {}).get("total_cost_usd"),
                  "latency_seconds": usage.get("latency_seconds"),
                  "note": "cost = provider-reported tokens x config/pricing.yaml (estimate, not an invoice)"},
        "warnings": warnings,
        "logs": {"predictions": str(out_dir / "predictions.jsonl"), "usage": str(out_dir / "usage.jsonl")},
        "caveats": "Model output, not ground truth. Accuracy of this pipeline in benchmark v1.1 (33 videos): attempt F1 0.94, "
                   "made/missed 90%, shooter identity 91%; per-person winner detection is unreliable.",
    }
    validate_result(result)
    write_json_atomic(out_dir / "result.json", result)
    if not keep_frames:
        for root in (runner_mod.BENCH_FRAMES_DIR, verify_mod.VERIFY_FRAMES_DIR):
            shutil.rmtree(root / v["video_id"], ignore_errors=True)
        if seen is not v:
            src.unlink(missing_ok=True)
    report("done", status="finished", attempts=len(shots), warnings=len(warnings))
    return result
