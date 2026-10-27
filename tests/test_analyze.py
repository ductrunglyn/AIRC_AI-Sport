from __future__ import annotations

import json
from pathlib import Path

from factories import make_video

from bball_bench import analyze as A
from bball_bench.config import BenchmarkSettings
from bball_bench.llm import runner as runner_mod
from bball_bench.llm import verify as V
from bball_bench.llm.providers.mock import MockProvider
from bball_bench.llm.types import ProviderResult, Usage


def _shot(t, pid, mm="uncertain"):
    return {"event_id": f"E{t}", "shooter_id": pid, "shooter_label": "unknown", "attempt_start_seconds": None,
            "release_seconds": t, "release_basis": "seen_in_frame", "last_frame_in_hand_seconds": None,
            "first_frame_ball_free_seconds": None, "rim_contact_seconds": None, "backboard_contact_seconds": None,
            "made_missed": mm, "outcome_evidence": "", "first_ground_contact_seconds": None,
            "ground_contact_status": "uncertain", "shooting_zone": "unknown", "evidence_timestamps_seconds": [t],
            "confidence": "low", "reasoning": ""}


class StageAwareFake(MockProvider):
    """Answers stage 1 / verification / linking requests according to the schema it is given."""

    def analyze_frames(self, system, task, frames, schema):
        self.calls += 1
        props = schema["properties"]
        if "assignments" in props:
            ans = {"assignments": [{"attempt": 1, "person_id": "A", "description": "red"},
                                   {"attempt": 2, "person_id": "B", "description": "blue"},
                                   {"attempt": 3, "person_id": "A", "description": "red"}]}
        elif "is_scoring_attempt" in props:
            t = float(task.split("released at about t=")[1].split(" s")[0])
            ans = {"is_scoring_attempt": "yes", "last_frame_in_hand_seconds": t, "first_frame_ball_free_seconds": t + 0.1,
                   "made_missed": "missed" if t > 5 else "made", "outcome_seconds": t + 1, "outcome_evidence": "seen",
                   "rim_contact_seconds": None, "backboard_contact_seconds": None, "first_ground_contact_seconds": None,
                   "ground_contact_status": "uncertain", "confidence": "high", "reasoning": "r"}
        else:   # stage 1, one segment (whole 10 s clip)
            ans = {"video_summary": "two players", "sport": "basketball", "attempt_count": 3,
                   "shots": [_shot(2.0, "P1"), _shot(4.0, "P2"), _shot(7.0, "P1")]}
        return ProviderResult(text=json.dumps(ans), parsed=ans, usage=Usage(input_tokens_total=1000, output_tokens_total=100),
                              request_id=f"r{self.calls}", model_version="fake", finish_reason="stop")


def test_analyze_video_end_to_end(tmp_path: Path, monkeypatch):
    video = make_video(tmp_path / "Clip One.mp4", n_frames=100, fps=10.0)
    monkeypatch.setattr(runner_mod, "BENCH_FRAMES_DIR", tmp_path / "frames")
    monkeypatch.setattr(V, "VERIFY_FRAMES_DIR", tmp_path / "vframes")
    st = BenchmarkSettings(provider="mock", model="fake", max_frames=64, frame_interval_seconds=1.0, frame_max_side=64,
                           max_retries=0, request_timeout_seconds=5, temperature=None, max_output_tokens=100,
                           native_video_fps=1.0, gemini_media_resolution="")
    prov = StageAwareFake(st)
    out = tmp_path / "out"
    assert A.analyze_video(video, st, out, dry_run=True, provider_factory=lambda s: prov)["dry_run"] and prov.calls == 0
    res = A.analyze_video(video, st, out, provider_factory=lambda s: prov, workers=1)
    assert prov.calls == 1 + 3 + 1                                   # 1 segment + 3 verifications + 1 linking request
    assert res["sport"] == "basketball" and res["pipeline"]["stages"] == ["detect", "verify", "link"]
    assert [a["outcome"] for a in res["attempts"]] == ["made", "made", "missed"]
    assert [a["shooter_id"] for a in res["attempts"]] == ["LA", "LB", "LA"]
    assert res["attempts"][0]["release_seconds"] == 2.05             # midpoint of the verification bracket
    assert res["scoreboard"]["LA"]["attempts"] == 2 and res["winner"] is None   # LB has only one attempt
    assert res["usage"]["input_tokens"] == 5000 and (out / "result.json").exists()
    assert A.video_entry(video)["video_id"].startswith("clip_one_")
    # re-running reuses every cached answer: no new requests
    A.analyze_video(video, st, out, provider_factory=lambda s: prov, workers=1)
    assert prov.calls == 5


def _settings():
    return BenchmarkSettings(provider="mock", model="fake", max_frames=64, frame_interval_seconds=1.0, frame_max_side=64,
                             max_retries=0, request_timeout_seconds=5, temperature=None, max_output_tokens=100,
                             native_video_fps=1.0, gemini_media_resolution="")


def _code(fn, *a, **kw) -> str:
    try:
        fn(*a, **kw)
    except A.AnalysisError as e:
        return e.code
    raise AssertionError("no AnalysisError raised")


def test_check_input_error_codes(tmp_path: Path):
    assert _code(A.check_input, tmp_path / "missing.mp4") == "video_not_found"
    (tmp_path / "notes.txt").write_text("x")
    assert _code(A.check_input, tmp_path / "notes.txt") == "unsupported_format"
    (tmp_path / "broken.mp4").write_bytes(b"not a video")
    assert _code(A.check_input, tmp_path / "broken.mp4") == "video_unreadable"
    video = make_video(tmp_path / "clip.mp4", n_frames=100, fps=10.0)          # 10 s
    assert _code(A.check_input, video, A.AnalysisLimits(max_duration_seconds=5)) == "video_too_long"
    assert _code(A.check_input, video, A.AnalysisLimits(min_duration_seconds=20)) == "video_too_short"
    assert _code(A.check_input, video, A.AnalysisLimits(max_file_bytes=10)) == "file_too_large"
    assert A.check_input(video)["duration_seconds"] == 10.0
    err = A.AnalysisError("video_too_long", "m")
    assert err.to_json()["category"] == "input"


def test_analyze_video_contract_progress_and_cleanup(tmp_path: Path, monkeypatch):
    video = make_video(tmp_path / "clip.mp4", n_frames=100, fps=10.0)
    monkeypatch.setattr(runner_mod, "BENCH_FRAMES_DIR", tmp_path / "frames")
    monkeypatch.setattr(V, "VERIFY_FRAMES_DIR", tmp_path / "vframes")
    events = []
    res = A.analyze_video(video, _settings(), tmp_path / "out", provider_factory=lambda s: StageAwareFake(s), workers=1,
                          progress=lambda stage, info: events.append((stage, info["status"])), keep_frames=False)
    A.validate_result(res)
    assert res["schema_version"] == A.RESULT_VERSION and res["status"] == "ok" and res["warnings"] == []
    assert events[0] == ("input", "finished") and events[-1] == ("done", "finished")
    assert [e for e in events if e[1] == "started"] == [("detect", "started"), ("verify", "started"), ("link", "started")]
    vid = res["video"]["video_id"]
    assert not (tmp_path / "frames" / vid).exists() and not (tmp_path / "vframes" / vid).exists()
    bad = dict(res, attempts=[{"n": 1}])
    assert _code(A.validate_result, bad) == "invalid_result"


class FailingVerifyFake(StageAwareFake):
    def analyze_frames(self, system, task, frames, schema):
        if "is_scoring_attempt" in schema["properties"]:
            from bball_bench.llm.types import ProviderError
            raise ProviderError("boom", retryable=False)
        return super().analyze_frames(system, task, frames, schema)


def test_stage2_failure_becomes_warning(tmp_path: Path, monkeypatch):
    video = make_video(tmp_path / "clip.mp4", n_frames=100, fps=10.0)
    monkeypatch.setattr(runner_mod, "BENCH_FRAMES_DIR", tmp_path / "frames")
    monkeypatch.setattr(V, "VERIFY_FRAMES_DIR", tmp_path / "vframes")
    res = A.analyze_video(video, _settings(), tmp_path / "out", provider_factory=lambda s: FailingVerifyFake(s), workers=1)
    assert [w["code"] for w in res["warnings"]] == ["verify_partial"]
    assert [a["outcome"] for a in res["attempts"]] == ["uncertain"] * 3       # stage-1 values kept


class Stage1FailFake(StageAwareFake):
    def analyze_frames(self, system, task, frames, schema):
        from bball_bench.llm.types import ProviderError
        raise ProviderError("upstream down", retryable=False, status_code=500)


def test_stage1_failure_and_config_error_codes(tmp_path: Path, monkeypatch):
    from bball_bench.llm.types import ConfigurationError

    video = make_video(tmp_path / "clip.mp4", n_frames=100, fps=10.0)
    monkeypatch.setattr(runner_mod, "BENCH_FRAMES_DIR", tmp_path / "frames")
    st = _settings()
    assert _code(A.analyze_video, video, st, tmp_path / "o1", provider_factory=lambda s: Stage1FailFake(s)) == "provider_error"

    def no_key(s):
        raise ConfigurationError("no API key")
    assert _code(A.analyze_video, video, st, tmp_path / "o2", provider_factory=no_key) == "config_error"


def test_eval_analyze_scores_result_json():
    import importlib.util
    import sys

    from factories import shot, valid_annotation

    from bball_bench.evaluation.metrics import evaluate

    scripts = Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location("eval_analyze", scripts / "eval_analyze.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    res = {"analyzed_at": "2026-10-27T00:00:00+00:00", "sport": "basketball",
           "pipeline": {"provider": "openai", "model": "m", "prompt": "p", "frame_interval_seconds": 0.5},
           "attempts": [{"release_seconds": 1.6, "outcome": "made", "shooter_id": "LA", "shooter_label": "x",
                         "first_ground_contact_seconds": None},
                        {"release_seconds": 8.0, "outcome": "missed", "shooter_id": "LA", "shooter_label": "x",
                         "first_ground_contact_seconds": None}]}
    gt = valid_annotation(annotation_status="verified", shots=[shot("S01"), shot("S02", release_seconds=5.0,
                                                                                      first_ground_contact_seconds=6.0)])
    m = evaluate({"vid1": gt}, {}, [mod.as_prediction("vid1", res)], [], 1.0)
    o = next(iter(m["groups"].values()))["overall"]
    assert (o["detection"]["tp"], o["detection"]["fp"], o["detection"]["fn"]) == (1, 1, 1)
    assert o["made_missed"]["accuracy"]["value"] == 1.0 and o["shooter"]["accuracy"]["value"] == 1.0


def test_scoreboard_winner_needs_two_contenders():
    shots = [{"shooter_id": "A", "made_missed": "made"}, {"shooter_id": "A", "made_missed": "missed"},
             {"shooter_id": "B", "made_missed": "made"}, {"shooter_id": "B", "made_missed": "made"}]
    board, winner = A.scoreboard(shots)
    assert board["B"]["made"] == 2 and winner == {"people": ["B"], "made": 2}
    assert A.scoreboard(shots[:2])[1] is None
