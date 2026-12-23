"""The annotation tool on a pre-filled draft: jump buttons, no silent edits, and a person has to sign it (offline)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from factories import make_video, shot, valid_annotation

import bball_bench.config as config
from bball_bench.annotation.core import PRELABEL_MARK, mark_verified
from bball_bench.jsonio import read_json, write_json_atomic

testing = pytest.importorskip("streamlit.testing.v1")
APP = Path(__file__).resolve().parents[1] / "scripts" / "annotate_app.py"
sys.path.insert(0, str(APP.parent))
DRAFTER = f"Assistant {PRELABEL_MARK}"


def by_label(widgets, start: str):
    return next(w for w in widgets if w.label.startswith(start))


@pytest.fixture
def app(tmp_path: Path, monkeypatch):
    ann_dir = tmp_path / "ground_truth" / "annotations"
    ann_dir.mkdir(parents=True)
    make_video(tmp_path / "clip.mp4", n_frames=60, fps=10.0)
    meta = {"source_sha256": "a" * 64, "fps": 10.0, "total_frames": 60, "duration_seconds": 6.0, "width": 64, "height": 48}
    no_ground = {"first_ground_contact_seconds": None, "release_to_ground_seconds": None, "ground_contact_status": "uncertain",
                 "attempt_start_seconds": None}
    shots = [shot("S01", evidence_timestamps_seconds=[2.1, 2.5]),            # result, then the observed ground contact
             shot("S02", release_seconds=3.2, evidence_timestamps_seconds=[4.0], **no_ground)]
    drafts = {"done": {"annotator": "Alice", "annotation_status": "verified", "verified_by": "Alice", "verified_at": "2026-11-05"},
              "draft1": {"annotator": DRAFTER, "notes": "P1 wears a grey shirt"}, "draft2": {"annotator": DRAFTER}}
    for vid, over in drafts.items():
        write_json_atomic(ann_dir / f"{vid}.json", valid_annotation(video_id=vid, shots=shots, **meta, **over))
    write_json_atomic(tmp_path / "manifest.json", {"videos": [{"video_id": v, "relative_path": "clip.mp4", **meta} for v in drafts]})
    for name, value in {"PROJECT_ROOT": tmp_path, "ANNOTATIONS_DIR": ann_dir, "RESULTS_DIR": tmp_path / "results",
                        "MANIFEST_PATH": tmp_path / "manifest.json"}.items():
        monkeypatch.setattr(config, name, value)
    at = testing.AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    return at, ann_dir


def test_prefilled_draft_is_reviewed_with_the_jump_buttons_and_signed_by_a_person(app):
    at, ann_dir = app
    assert by_label(at.text_input, "Reviewer name").value == "Alice"          # an ordinary file: the annotator signs
    before = read_json(ann_dir / "draft1.json")
    at.sidebar.selectbox[0].select("draft1").run()
    assert "P1 wears a grey shirt" in at.info[0].value
    assert by_label(at.text_input, "Reviewer name").value == ""               # neither the drafter nor the previous file's reviewer

    for sid, frames in (("S01", (15, 21)), ("S02", (32, 40))):                # release and result frame of each shot
        by_label(at.selectbox, "Edit shot").select(sid).run()
        for key, frame in zip(("show_release", "show_result"), frames):
            at.button(key=key).click().run()
            assert at.slider(key="frame:draft1").value == frame
    assert by_label(at.button, "💾 Save").disabled                            # looking at the shots changed nothing
    assert read_json(ann_dir / "draft1.json") == before

    by_label(at.checkbox, "I personally reviewed").check().run()
    assert by_label(at.button, "✅ Mark verified").disabled                   # still unsigned
    by_label(at.text_input, "Reviewer name").input("Trung").run()
    by_label(at.button, "✅ Mark verified").click().run()
    assert not at.exception
    after = read_json(ann_dir / "draft1.json")
    assert (after["annotation_status"], after["verified_by"], after["annotator"]) == ("verified", "Trung", DRAFTER)
    assert after["shots"] == before["shots"]

    at.sidebar.selectbox[0].select("draft2").run()
    assert by_label(at.text_input, "Reviewer name").value == "Trung"          # typed once per session
    assert read_json(ann_dir / "draft2.json")["annotation_status"] == "draft"


def test_a_release_moved_earlier_keeps_the_result_button_on_the_result(app):
    at, ann_dir = app
    at.sidebar.selectbox[0].select("draft1").run()
    by_label(at.selectbox, "Edit shot").select("S02").run()
    at.button(key="show_release").click().run()
    at.button(key="step-1").click().run()
    next(b for b in at.button if (b.key or "").endswith(":S02:release_seconds:set")).click().run()
    by_label(at.button, "💾 Save").click().run()
    assert not at.exception
    saved = read_json(ann_dir / "draft1.json")
    assert (saved["shots"][1]["release_seconds"], saved["annotation_status"], saved["annotator"]) == (3.1, "draft", DRAFTER)
    at.button(key="show_result").click().run()
    assert at.slider(key="frame:draft1").value == 40


def test_the_drafter_cannot_verify_its_own_labels(tmp_path: Path):
    p = tmp_path / "vid1.json"
    write_json_atomic(p, valid_annotation(annotator=DRAFTER, shots=[shot()]))
    res = mark_verified(p, DRAFTER)
    assert not res.ok and "by a person" in res.errors[0] and read_json(p)["annotation_status"] == "draft"
    assert mark_verified(p, "Trung").ok
