from __future__ import annotations

from pathlib import Path

import pytest
from factories import shot, valid_annotation

from bball_bench.annotation.core import (
    load_verified, mark_verified, new_shot, new_template, release_to_ground, validate_annotation,
)
from bball_bench.config import SCHEMA_PATH
from bball_bench.jsonio import read_json, write_json_atomic


def errors(ann):
    return validate_annotation(ann).errors


def test_template_and_valid_shot_pass():
    assert errors(valid_annotation()) == []
    assert errors(valid_annotation(shots=[shot()])) == []
    tmpl = new_template({"video_id": "v", "source_filename": "v.mp4", "source_sha256": "b" * 64,
                         "duration_seconds": 3.0, "fps": 30.0, "width": 10, "height": 10, "total_frames": 90})
    assert errors(tmpl) == [] and tmpl["shots"] == []
    assert errors(valid_annotation(shots=[new_shot("S01")])) == []   # all-null/uncertain shot is valid


def test_release_to_ground_calculation():
    assert release_to_ground(1.5, 2.5, "observed") == 1.0
    assert release_to_ground(1.5, 2.5, "occluded") is None
    assert release_to_ground(None, 2.5, "observed") is None
    assert release_to_ground(1.5, None, "observed") is None
    assert release_to_ground(2.5, 1.5, "observed") is None   # invalid (negative) -> null


@pytest.mark.parametrize("dur", [0, -1.0])
def test_invalid_duration_rejected(dur):
    assert any("duration_seconds" in e for e in errors(valid_annotation(duration_seconds=dur)))


def test_negative_timestamp_rejected():
    assert errors(valid_annotation(shots=[shot(release_seconds=-0.5, attempt_start_seconds=None)]))


def test_release_to_ground_must_match_and_be_null_when_unobserved():
    assert any("should be 1.0" in e for e in errors(valid_annotation(shots=[shot(release_to_ground_seconds=0.7)])))
    bad = shot(ground_contact_status="not_in_clip", first_ground_contact_seconds=None, release_to_ground_seconds=1.0)
    assert any("must be null" in e for e in errors(valid_annotation(shots=[bad])))
    ok = shot(ground_contact_status="occluded", first_ground_contact_seconds=None, release_to_ground_seconds=None)
    assert errors(valid_annotation(shots=[ok])) == []


def test_ground_status_consistency():
    assert errors(valid_annotation(shots=[shot(first_ground_contact_seconds=None, release_to_ground_seconds=None)]))
    assert errors(valid_annotation(shots=[shot(ground_contact_status="not_in_clip", release_to_ground_seconds=None)]))


def test_order_and_range_checks():
    assert any("precedes release" in e for e in errors(valid_annotation(shots=[shot(rim_contact_seconds=1.0)])))
    assert any("precedes attempt_start" in e for e in errors(valid_annotation(shots=[shot(attempt_start_seconds=2.0)])))
    assert any("beyond video duration" in e for e in errors(valid_annotation(
        shots=[shot(first_ground_contact_seconds=11.0, release_to_ground_seconds=9.5)])))


def test_made_requires_evidence_and_duplicate_ids():
    assert errors(valid_annotation(shots=[shot(outcome_evidence="  ")]))
    assert errors(valid_annotation(shots=[shot(made_missed="uncertain", outcome_evidence="")])) == []
    assert any("duplicate" in e for e in errors(valid_annotation(shots=[shot(), shot()])))


def test_unknown_fields_and_bad_enums_rejected():
    assert errors(valid_annotation(shots=[shot(made_missed="probably")]))
    assert errors(valid_annotation(extra_field=1))


def test_verified_requires_reviewer():
    assert errors(valid_annotation(annotation_status="verified"))
    ok = valid_annotation(annotation_status="verified", verified_by="Alice", verified_at="2026-10-17T00:00:00+00:00")
    assert errors(ok) == []


def test_mark_verified_refuses_invalid(tmp_path: Path):
    p = tmp_path / "vid1.json"
    write_json_atomic(p, valid_annotation(shots=[shot(release_to_ground_seconds=5.0)]))
    res = mark_verified(p, "Alice")
    assert not res.ok and read_json(p)["annotation_status"] == "draft"
    write_json_atomic(p, valid_annotation(shots=[shot()]))
    assert mark_verified(p, "Alice").ok
    d = read_json(p)
    assert d["annotation_status"] == "verified" and d["verified_by"] == "Alice" and d["verified_at"]
    with pytest.raises(ValueError):
        mark_verified(p, "  ")


def test_load_verified_excludes_drafts_and_invalid(tmp_path: Path):
    write_json_atomic(tmp_path / "a.json", valid_annotation(video_id="a"))
    write_json_atomic(tmp_path / "b.json", valid_annotation(video_id="b", annotation_status="in_review"))
    write_json_atomic(tmp_path / "c.json", valid_annotation(video_id="c", annotation_status="verified",
                                                          verified_by="X", verified_at="2026-10-17"))
    write_json_atomic(tmp_path / "d.json", valid_annotation(video_id="d", annotation_status="verified"))  # missing reviewer
    verified, excluded = load_verified(tmp_path, read_json(SCHEMA_PATH))
    assert list(verified) == ["c"]
    assert set(excluded) == {"a", "b", "d"} and "invalid" in excluded["d"]


def test_sha_mismatch_with_manifest_is_error():
    res = validate_annotation(valid_annotation(), manifest_entry={"source_sha256": "c" * 64, "duration_seconds": 10.0})
    assert any("sha256" in e for e in res.errors)


def test_sport_required_for_verification_and_basketball_fields_warned():
    from factories import shot as mk_shot
    res = validate_annotation(valid_annotation(sport="unknown", annotation_status="verified", verified_by="A",
                                               verified_at="2026-10-20"))
    assert any("require sport" in e for e in res.errors)
    res = validate_annotation(valid_annotation(sport="soccer", shots=[mk_shot(rim_contact_seconds=2.0, shooting_zone="three_point")]))
    assert res.ok and any("basketball-only" in w for w in res.warnings) and any("basketball zone" in w for w in res.warnings)
    assert validate_annotation(valid_annotation(sport="hockey")).errors   # not in the enum


def test_migration_from_1_0_0():
    from bball_bench.annotation.core import migrate_annotation
    old = valid_annotation(annotation_status="verified", verified_by="A", verified_at="2026-10-20")
    old.pop("sport")
    old["schema_version"] = "1.0.0"
    new, sport = migrate_annotation(old)
    assert sport == "basketball" and new["schema_version"] == "1.1.0" and list(new).index("sport") == list(new).index("total_frames") + 1
    draft = {**old, "annotation_status": "draft", "verified_by": None, "verified_at": None}
    assert migrate_annotation(draft)[1] == "unknown"
    assert migrate_annotation(new) == (new, None)
    assert validate_annotation(new).ok


def test_zero_attempt_skill_challenge_can_be_verified():
    ann = valid_annotation(sport="soccer", context="skill_challenge", shots=[], annotation_status="verified",
                           verified_by="A", verified_at="2026-10-20", notes="juggling challenge; no scoring attempts")
    assert validate_annotation(ann).ok
