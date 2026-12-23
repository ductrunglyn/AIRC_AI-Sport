"""Ground-truth annotation templates, validation (schema + logical consistency), and verification."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import ANNOTATIONS_DIR, SCHEMA_PATH
from ..jsonio import read_json, write_json_atomic
from ..logging_setup import log

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1.1.0"
SPORTS = ("basketball", "soccer", "other", "unknown")
BASKETBALL_ONLY_FIELDS = ("rim_contact_seconds", "backboard_contact_seconds")
TIME_TOLERANCE = 0.002          # seconds; tolerance for derived-duration and in-range checks
PRELABEL_MARK = "(pre-label)"   # in `annotator`: an assistant filled the draft from the frames; a person must check and sign it
TIMESTAMP_FIELDS = (
    "attempt_start_seconds", "release_seconds", "rim_contact_seconds",
    "backboard_contact_seconds", "first_ground_contact_seconds",
)


def load_schema(path: Path = SCHEMA_PATH) -> dict[str, Any]:
    return read_json(path)


def is_prelabelled(ann: dict[str, Any]) -> bool:
    return PRELABEL_MARK in (ann.get("annotator") or "")


def new_template(video: dict[str, Any]) -> dict[str, Any]:
    """Empty draft annotation for a manifest entry. Contains metadata only - no shots are invented."""
    return {
        "schema_version": SCHEMA_VERSION,
        "video_id": video["video_id"],
        "source_filename": video["source_filename"],
        "source_sha256": video["source_sha256"],
        "duration_seconds": video["duration_seconds"],
        "fps": video["fps"],
        "width": video["width"],
        "height": video["height"],
        "total_frames": video["total_frames"],
        "sport": "unknown",
        "environment": "unknown",
        "context": "unknown",
        "annotation_status": "draft",
        "annotator": "",
        "verified_by": None,
        "verified_at": None,
        "notes": "",
        "shots": [],
    }


def new_shot(shot_id: str) -> dict[str, Any]:
    return {
        "shot_id": shot_id,
        "shooter_id": None,
        "shooter_label": "unknown",
        "attempt_start_seconds": None,
        "release_seconds": None,
        "rim_contact_seconds": None,
        "backboard_contact_seconds": None,
        "other_contacts": [],
        "made_missed": "uncertain",
        "outcome_evidence": "",
        "first_ground_contact_seconds": None,
        "release_to_ground_seconds": None,
        "ground_contact_status": "uncertain",
        "shooting_zone": "unknown",
        "body_movement_notes": "",
        "evidence_timestamps_seconds": [],
        "confidence": "low",
        "notes": "",
    }


def migrate_annotation(ann: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Schema 1.0.0 -> 1.1.0: insert `sport` after total_frames. Returns (annotation, assigned sport or None if current).

    Verified 1.0.0 files contain human-annotated basketball shots -> "basketball"; anything else -> "unknown".
    """
    if ann.get("schema_version") == SCHEMA_VERSION:
        return ann, None
    if ann.get("schema_version") != "1.0.0":
        raise ValueError(f"unexpected schema_version {ann.get('schema_version')!r}")
    sport = "basketball" if ann.get("annotation_status") == "verified" else "unknown"
    out: dict[str, Any] = {}
    for k, v in ann.items():
        out[k] = SCHEMA_VERSION if k == "schema_version" else v
        if k == "total_frames":
            out["sport"] = sport
    return out, sport


def release_to_ground(release: float | None, ground: float | None, status: str) -> float | None:
    """first_ground_contact - release, only when ground contact was observed and the result is positive."""
    if release is None or ground is None or status != "observed":
        return None
    d = round(ground - release, 4)
    return d if d > 0 else None


def write_templates(manifest: dict[str, Any], out_dir: Path = ANNOTATIONS_DIR) -> tuple[list[str], list[str]]:
    """Create templates for videos without an annotation file. Never overwrites existing files."""
    created, skipped = [], []
    for v in manifest["videos"]:
        if v.get("duplicate_of") or not v.get("readable", True):
            skipped.append(v["video_id"])
            continue
        path = out_dir / f"{v['video_id']}.json"
        if path.exists():
            skipped.append(v["video_id"])
            continue
        write_json_atomic(path, new_template(v))
        created.append(v["video_id"])
    return created, skipped


@dataclass
class ValidationResult:
    video_id: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_annotation(ann: dict[str, Any], schema: dict[str, Any] | None = None,
                        manifest_entry: dict[str, Any] | None = None) -> ValidationResult:
    import jsonschema

    res = ValidationResult(video_id=str(ann.get("video_id", "?")))
    schema = schema or load_schema()
    validator = jsonschema.Draft202012Validator(schema)
    for err in sorted(validator.iter_errors(ann), key=lambda e: list(e.absolute_path)):
        loc = "/".join(str(p) for p in err.absolute_path) or "<root>"
        res.errors.append(f"schema: {loc}: {err.message}")
    if res.errors:
        return res  # logic checks assume a structurally valid document

    dur = ann["duration_seconds"]
    if manifest_entry:
        if manifest_entry["source_sha256"] != ann["source_sha256"]:
            res.errors.append("source_sha256 does not match the manifest (video file changed or wrong file)")
        if manifest_entry.get("duration_seconds") and abs(manifest_entry["duration_seconds"] - dur) > 0.05:
            res.warnings.append("duration_seconds differs from manifest")

    seen_ids: set[str] = set()
    shooter_labels: dict[str, set[str]] = {}
    for s in ann["shots"]:
        sid = s["shot_id"]
        p = f"shot {sid}"
        if sid in seen_ids:
            res.errors.append(f"{p}: duplicate shot_id")
        seen_ids.add(sid)

        for f in TIMESTAMP_FIELDS:
            t = s[f]
            if t is not None and t > dur + TIME_TOLERANCE:
                res.errors.append(f"{p}: {f}={t} is beyond video duration {dur}")
        for t in s["evidence_timestamps_seconds"]:
            if t > dur + TIME_TOLERANCE:
                res.errors.append(f"{p}: evidence timestamp {t} beyond duration")
        for c in s["other_contacts"]:
            if c["seconds"] > dur + TIME_TOLERANCE:
                res.errors.append(f"{p}: other_contacts at {c['seconds']} beyond duration")

        start, rel = s["attempt_start_seconds"], s["release_seconds"]
        if start is not None and rel is not None and rel < start - TIME_TOLERANCE:
            res.errors.append(f"{p}: release_seconds precedes attempt_start_seconds")
        for f in ("rim_contact_seconds", "backboard_contact_seconds", "first_ground_contact_seconds"):
            if rel is not None and s[f] is not None and s[f] < rel - TIME_TOLERANCE:
                res.errors.append(f"{p}: {f} precedes release_seconds")
        if rel is None and start is None:
            res.warnings.append(f"{p}: no release or attempt_start timestamp - cannot be matched in evaluation")

        status, ground = s["ground_contact_status"], s["first_ground_contact_seconds"]
        if status == "observed" and ground is None:
            res.errors.append(f"{p}: ground_contact_status=observed requires first_ground_contact_seconds")
        if status in ("not_in_clip", "occluded") and ground is not None:
            res.errors.append(f"{p}: ground_contact_status={status} but first_ground_contact_seconds is set")
        if status == "uncertain" and ground is not None:
            res.warnings.append(f"{p}: ground timestamp present with status 'uncertain' - excluded from ground metrics")

        expected = release_to_ground(rel, ground, status)
        actual = s["release_to_ground_seconds"]
        if expected is None and actual is not None:
            res.errors.append(f"{p}: release_to_ground_seconds must be null unless release and observed ground contact are both set")
        elif expected is not None and (actual is None or abs(actual - expected) > TIME_TOLERANCE):
            res.errors.append(f"{p}: release_to_ground_seconds should be {expected} (ground - release), got {actual}")

        if s["made_missed"] in ("made", "missed") and not s["outcome_evidence"].strip():
            res.errors.append(f"{p}: made/missed requires outcome_evidence")
        if s["made_missed"] == "made" and s["first_ground_contact_seconds"] is not None and rel is None:
            res.warnings.append(f"{p}: made shot without release timestamp")
        if s["shooter_id"] is not None:
            shooter_labels.setdefault(s["shooter_id"], set()).add(s["shooter_label"])
        if not s["evidence_timestamps_seconds"] and ann["annotation_status"] != "draft":
            res.warnings.append(f"{p}: no evidence_timestamps_seconds")

    if ann["sport"] not in ("basketball", "unknown"):
        for s in ann["shots"]:
            for f in BASKETBALL_ONLY_FIELDS:
                if s[f] is not None:
                    res.warnings.append(f"shot {s['shot_id']}: {f} is basketball-only but sport={ann['sport']} "
                                        "(use other_contacts for post/crossbar/goalkeeper)")
            if s["shooting_zone"] not in ("other", "unknown"):
                res.warnings.append(f"shot {s['shot_id']}: shooting_zone {s['shooting_zone']} is a basketball zone")

    for shooter, labels in shooter_labels.items():
        if len(labels) > 1:
            res.warnings.append(f"shooter {shooter} has inconsistent shooter_label values: {sorted(labels)}")

    if ann["annotation_status"] == "verified":
        if not ann["verified_by"] or not ann["verified_at"]:
            res.errors.append("verified annotations require verified_by and verified_at (use scripts/verify_annotation.py)")
        if PRELABEL_MARK in (ann["verified_by"] or ""):
            res.errors.append("a pre-labelled draft must be verified by a person (verified_by is the pre-labeller)")
        if not ann["annotator"].strip():
            res.errors.append("verified annotations require an annotator")
        if ann["sport"] == "unknown":
            res.errors.append("verified annotations require sport (basketball / soccer / other)")
    elif ann["verified_by"] or ann["verified_at"]:
        res.warnings.append("verified_by/verified_at set but status is not 'verified'")
    return res


def load_annotations(ann_dir: Path = ANNOTATIONS_DIR) -> dict[str, dict[str, Any]]:
    out = {}
    for path in sorted(ann_dir.glob("*.json")):
        ann = read_json(path)
        out[ann.get("video_id", path.stem)] = ann
    return out


def load_verified(ann_dir: Path = ANNOTATIONS_DIR, schema: dict[str, Any] | None = None,
                  manifest: dict[str, Any] | None = None) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Return (verified-and-valid annotations, {video_id: exclusion reason} for everything else).

    Only these are used in the primary benchmark. Drafts, in_review and invalid files are excluded.
    """
    schema = schema or load_schema()
    by_id = {v["video_id"]: v for v in (manifest or {}).get("videos", [])}
    verified, excluded = {}, {}
    for vid, ann in load_annotations(ann_dir).items():
        status = ann.get("annotation_status")
        if status != "verified":
            excluded[vid] = f"annotation_status={status}"
            continue
        res = validate_annotation(ann, schema, by_id.get(vid))
        if not res.ok:
            excluded[vid] = f"verified but invalid: {res.errors[0]}"
            continue
        verified[vid] = ann
    return verified, excluded


def mark_verified(path: Path, verified_by: str, schema: dict[str, Any] | None = None,
                  manifest_entry: dict[str, Any] | None = None) -> ValidationResult:
    """Set status=verified after a human review. Refuses if validation fails."""
    if not verified_by.strip():
        raise ValueError("verified_by is required")
    ann = read_json(path)
    ann["annotation_status"] = "verified"
    ann["verified_by"] = verified_by.strip()
    ann["verified_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if not ann.get("annotator", "").strip():
        ann["annotator"] = verified_by.strip()
    res = validate_annotation(ann, schema, manifest_entry)
    if res.ok:
        write_json_atomic(path, ann)
        log(logger, logging.INFO, "annotation verified", video_id=ann["video_id"], verified_by=ann["verified_by"],
            shots=len(ann["shots"]))
    return res
