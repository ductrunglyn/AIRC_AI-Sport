"""A video, or a part of one, whose pictures cannot be decoded. Asked without pictures a model still answers ("no
attempts"), and that answer looks like a result, so nothing may be sent for frames that could not be read."""

from __future__ import annotations

import shutil
import sys
import types
from pathlib import Path

import cv2
import pytest
from factories import make_video
from test_analyze import StageAwareFake, _settings

from bball_bench import analyze as A
from bball_bench.jsonio import read_jsonl
from bball_bench.juggling.tracking import detect_video
from bball_bench.llm import runner as runner_mod
from bball_bench.llm import verify as V
from bball_bench.llm.runner import RunOptions, run_benchmark
from bball_bench.video.frames import SamplingConfig, extract_frames

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


class _Blind:
    """A capture that opens and reports its size, but decodes only the first `limit` frames (AV1 on some builds: none)."""

    def __init__(self, cap, limit: int):
        self._cap, self._limit = cap, limit

    def __getattr__(self, name):
        return getattr(self._cap, name)

    def _past(self) -> bool:
        return self._cap.get(cv2.CAP_PROP_POS_FRAMES) >= self._limit

    def read(self):
        return (False, None) if self._past() else self._cap.read()

    def grab(self):
        return False if self._past() else self._cap.grab()


def _decodes_only(monkeypatch, video: Path, limit: int) -> None:
    real = cv2.VideoCapture
    monkeypatch.setattr(cv2, "VideoCapture", lambda p, *a: _Blind(real(p, *a), limit) if Path(p) == video else real(p, *a))


class _Recorder(StageAwareFake):
    """Remembers how many pictures each request had."""

    def __init__(self, settings):
        super().__init__(settings)
        self.sent: list[tuple[str, int]] = []

    def analyze_frames(self, system, task, frames, schema):
        props = schema["properties"]
        kind = "link" if "assignments" in props else "verify" if "is_scoring_attempt" in props else "detect"
        self.sent.append((kind, len(frames)))
        return super().analyze_frames(system, task, frames, schema)


@pytest.fixture
def frame_dirs(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(runner_mod, "BENCH_FRAMES_DIR", tmp_path / "frames")
    monkeypatch.setattr(V, "VERIFY_FRAMES_DIR", tmp_path / "vframes")
    return tmp_path


@needs_ffmpeg
def test_shots_of_a_video_opencv_cannot_decode_are_read_from_a_copy(frame_dirs: Path, monkeypatch):
    video = make_video(frame_dirs / "clip.mp4", n_frames=100, fps=10.0)
    sha = A.video_entry(video)["source_sha256"]
    _decodes_only(monkeypatch, video, 0)
    provider = _Recorder(_settings())

    res = A.analyze_video(video, _settings(), frame_dirs / "out", provider_factory=lambda s: provider, workers=1,
                          keep_frames=False)

    assert [k for k, _ in provider.sent] == ["detect", "verify", "verify", "verify", "link"]
    assert all(n > 0 for _, n in provider.sent)
    assert [a["outcome"] for a in res["attempts"]] == ["made", "made", "missed"] and res["warnings"] == []
    assert res["video"]["path"] == str(video) and res["video"]["source_sha256"] == sha      # the original, not the copy
    assert not list((frame_dirs / "frames").rglob("*.mp4"))                                 # the copy goes with the frames


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_video_without_one_readable_frame_is_refused_before_any_request(frame_dirs: Path, monkeypatch, dry_run: bool):
    video = make_video(frame_dirs / "clip.mp4", n_frames=100, fps=10.0)
    _decodes_only(monkeypatch, video, 0)
    monkeypatch.setattr(shutil, "which", lambda name: None)                                 # no ffmpeg: no copy either
    provider = _Recorder(_settings())

    with pytest.raises(A.AnalysisError) as e:
        A.analyze_video(video, _settings(), frame_dirs / "out", provider_factory=lambda s: provider, dry_run=dry_run)

    assert e.value.code == "video_unreadable" and provider.sent == []
    assert not (frame_dirs / "out" / "result.json").exists()


def test_the_benchmark_records_an_unreadable_video_as_an_error(frame_dirs: Path, monkeypatch):
    good = A.video_entry(make_video(frame_dirs / "good.mp4", n_frames=100, fps=10.0))
    bad = A.video_entry(make_video(frame_dirs / "bad.mp4", n_frames=90, fps=10.0))
    _decodes_only(monkeypatch, Path(bad["relative_path"]), 0)
    provider = _Recorder(_settings())

    out = run_benchmark([bad, good], _settings(), RunOptions(mode="segmented_frames", dry_run=False, results_dir=frame_dirs / "r"),
                        provider_factory=lambda s: provider)

    assert out["summary"]["ok"] == 1 and out["summary"]["errors"] == 1 and [n > 0 for _, n in provider.sent] == [True]
    got = {r["video_id"]: r for r in read_jsonl(frame_dirs / "r" / "predictions.jsonl")}
    assert got[bad["video_id"]]["status"] == "error" and "no frame" in got[bad["video_id"]]["error"]
    assert got[good["video_id"]]["status"] == "ok"


def test_a_partly_readable_video_keeps_the_attempts_it_cannot_check(frame_dirs: Path, monkeypatch):
    video = make_video(frame_dirs / "clip.mp4", n_frames=100, fps=10.0)
    _decodes_only(monkeypatch, video, 60)                                                   # nothing after 6 s
    provider = _Recorder(_settings())

    res = A.analyze_video(video, _settings(), frame_dirs / "out", provider_factory=lambda s: provider, workers=1)

    assert all(n > 0 for _, n in provider.sent)
    assert [k for k, _ in provider.sent] == ["detect", "verify", "verify", "link"]           # not the attempt at 7 s
    assert [a["outcome"] for a in res["attempts"]] == ["made", "made", "uncertain"]          # its first answer is kept
    assert [w["code"] for w in res["warnings"]] == ["verify_partial"]


def test_frames_are_extracted_again_after_a_failed_decode(tmp_path: Path, monkeypatch):
    video = make_video(tmp_path / "v.mp4", n_frames=30, fps=10.0)
    cfg = SamplingConfig(interval_seconds=1.0)
    with monkeypatch.context() as m:
        _decodes_only(m, video, 0)
        assert extract_frames(video, "v", tmp_path / "f", 10.0, 30, cfg).frames == []

    assert len(extract_frames(video, "v", tmp_path / "f", 10.0, 30, cfg).frames) == 3


def test_the_juggling_counter_refuses_a_video_it_cannot_decode(tmp_path: Path, monkeypatch):
    video = make_video(tmp_path / "v.mp4", n_frames=30, fps=10.0)
    _decodes_only(monkeypatch, video, 0)
    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=lambda weights: None))

    with pytest.raises(RuntimeError, match="[Nn]o frame"):                                  # not "0 touches"
        detect_video(video, tmp_path / "weights.pt")
