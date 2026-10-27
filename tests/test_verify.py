from __future__ import annotations

from pathlib import Path

from factories import make_video

from bball_bench.jsonio import read_jsonl
from bball_bench.llm import verify as V
from bball_bench.llm.providers.mock import MockProvider
from bball_bench.video.frames import extract_window


def s1(t=5.0, mm="uncertain"):
    return {"event_id": "E1", "shooter_id": "P1", "shooter_label": "red shirt", "attempt_start_seconds": None,
            "release_seconds": t, "made_missed": mm, "outcome_evidence": "s1", "rim_contact_seconds": None,
            "backboard_contact_seconds": None, "first_ground_contact_seconds": None, "ground_contact_status": "uncertain",
            "shooting_zone": "unknown"}


def ans(**over):
    a = {"is_scoring_attempt": "yes", "last_frame_in_hand_seconds": 5.2, "first_frame_ball_free_seconds": 5.35,
         "made_missed": "made", "outcome_seconds": 6.4, "outcome_evidence": "through the net", "rim_contact_seconds": None,
         "backboard_contact_seconds": None, "first_ground_contact_seconds": 7.0, "ground_contact_status": "observed",
         "confidence": "high", "reasoning": "r"}
    a.update(over)
    return a


def test_merge_rules():
    out, act = V.merge_verification(s1(), ans())
    assert act == "verified" and out["release_seconds"] == 5.275 and out["made_missed"] == "made"
    assert out["release_to_ground_seconds"] == 1.725 and out["stage1"]["made_missed"] == "uncertain"
    assert V.merge_verification(s1(), ans(is_scoring_attempt="no")) == (None, "dropped")
    out, _ = V.merge_verification(s1(mm="missed"), ans(made_missed="uncertain"))
    assert out["made_missed"] == "missed" and out["outcome_evidence"] == "s1"          # keep decisive stage-1 value
    out, _ = V.merge_verification(s1(), ans(last_frame_in_hand_seconds=7.0, first_frame_ball_free_seconds=7.15))
    assert out["release_seconds"] == 5.0                                                # >1 s away: another attempt
    out, act = V.merge_verification(s1(), None)
    assert act == "unverified" and out["release_seconds"] == 5.0


def test_extract_window_shared_and_deterministic(tmp_path: Path):
    v = make_video(tmp_path / "v.mp4", n_frames=60, fps=10.0, size=(96, 48))
    a = extract_window(v, "v", tmp_path / "w", 10.0, 60, 1.0, 2.0, 0.2, 48)
    b = extract_window(v, "v", tmp_path / "w", 10.0, 60, 1.0, 2.0, 0.2, 48)
    assert [f.frame_index for f in a] == [10, 12, 14, 16, 18, 20] == [f.frame_index for f in b]
    assert all((f.width, f.height) == (48, 24) for f in a)
    assert extract_window(v, "v", tmp_path / "w", 10.0, 60, 5.5, 9.0, 0.2, 48)[-1].frame_index == 59   # clipped


def test_run_verification_with_mock(tmp_path: Path, monkeypatch):
    make_video(tmp_path / "v.mp4", n_frames=100, fps=10.0)
    monkeypatch.setattr(V, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(V, "VERIFY_FRAMES_DIR", tmp_path / "frames")
    video = {"video_id": "v", "relative_path": "v.mp4", "source_sha256": "c" * 64, "fps": 10.0, "total_frames": 100,
             "duration_seconds": 10.0}
    stage1 = {"v": {"run_id": "r1", "video_id": "v", "cache_key": "ck", "prompt_version": "v1.3", "sampling_key": "k",
                    "sampling": {"interval_seconds": 0.5}, "inference_settings": {},
                    "prediction": {"video_summary": "", "sport": "basketball", "attempt_count": 2,
                                   "shots": [s1(3.0), s1(7.0)]}}}
    from bball_bench.config import BenchmarkSettings

    settings = BenchmarkSettings(provider="mock", model="mock-model", max_frames=8, frame_interval_seconds=1.0,
                                 frame_max_side=64, max_retries=0, request_timeout_seconds=5, temperature=None,
                                 max_output_tokens=100, native_video_fps=1.0, gemini_media_resolution="")
    prov = MockProvider(settings, ans(is_scoring_attempt="no"))
    summ = V.run_verification([video], stage1, prov, V.VerifyConfig(0.5, 1.0, 0.25, 64), 0, results_dir=tmp_path / "res",
                              workers=2)
    assert prov.calls == 2 and summ["dropped"] == 2
    rec = list(read_jsonl(tmp_path / "res" / "predictions.jsonl"))[-1]
    assert rec["mode"] == "two_stage" and rec["prediction"]["shots"] == [] and rec["verification_actions"] == ["dropped"] * 2
    u = list(read_jsonl(tmp_path / "res" / "usage.jsonl"))[-1]
    assert u["incurred_this_run"] and u["cost"]["stage2_cost_usd"] is None   # mock has no pricing entry
    # second run hits the stage-2 cache: no new provider calls
    V.run_verification([video], stage1, prov, V.VerifyConfig(0.5, 1.0, 0.25, 64), 0, results_dir=tmp_path / "res")
    assert prov.calls == 2


def test_unanchored_candidates_dropped_and_links_applied():
    sh = s1()
    sh["release_seconds"] = None
    assert V.merge_verification(sh, None) == (None, "dropped_unanchored")
    shots = [s1(1.0), s1(4.0), s1(8.0)]
    out = V.apply_links(shots, [{"attempt": 1, "person_id": "A", "description": "white shirt"},
                                {"attempt": 3, "person_id": "B", "description": "black cap"}])
    assert [s["shooter_id"] for s in out] == ["LA", "P1", "LB"] and out[0]["shooter_id_stage1"] == "P1"
    assert V.apply_links(shots, None) == shots
