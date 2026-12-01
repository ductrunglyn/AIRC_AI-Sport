"""Videos OpenCV cannot decode (AV1 with some OpenCV builds) are analysed from an H.264 copy made with ffmpeg."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from factories import make_video

from bball_bench.agonup.analyzer import AnalyzerConfig, ModuleAnalyzer
from bball_bench.config import BenchmarkSettings
from bball_bench.llm.types import ProviderResult, Usage
from bball_bench.video import frames as frames_mod
from bball_bench.video.discovery import probe_video
from bball_bench.video.frames import can_decode, decodable_copy

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def _pretend_undecodable(monkeypatch, original: Path) -> None:
    """OpenCV 'cannot decode' this one file; every other file is checked for real."""
    real = frames_mod.can_decode
    monkeypatch.setattr(frames_mod, "can_decode", lambda p: False if Path(p) == original else real(p))


def test_a_decodable_video_is_used_as_is(tmp_path: Path):
    video = make_video(tmp_path / "v.mp4")
    assert decodable_copy(video, tmp_path / "copies", "x") == video
    assert not (tmp_path / "copies").exists()


@needs_ffmpeg
def test_an_undecodable_video_is_converted_once_keeping_every_frame(tmp_path: Path, monkeypatch):
    video = make_video(tmp_path / "v.mp4", n_frames=30, fps=10.0)
    _pretend_undecodable(monkeypatch, video)

    copy = decodable_copy(video, tmp_path / "copies", "x")
    mtime = copy.stat().st_mtime_ns

    assert copy == tmp_path / "copies" / "x.mp4" and can_decode(copy)
    assert probe_video(copy)["total_frames"] == 30 and probe_video(copy)["fps"] == 10.0
    assert decodable_copy(video, tmp_path / "copies", "x").stat().st_mtime_ns == mtime   # reused, not redone


def test_without_ffmpeg_the_original_is_returned(tmp_path: Path, monkeypatch):
    video = make_video(tmp_path / "v.mp4")
    _pretend_undecodable(monkeypatch, video)
    monkeypatch.setattr(shutil, "which", lambda name: None)

    assert decodable_copy(video, tmp_path / "copies", "x") == video


@needs_ffmpeg
def test_a_real_av1_video_becomes_readable(tmp_path: Path):
    encoders = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    if "libsvtav1" not in encoders:
        pytest.skip("ffmpeg has no AV1 encoder")
    video = tmp_path / "av1.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=128x96:rate=10", "-t", "2",
                    "-c:v", "libsvtav1", "-pix_fmt", "yuv420p", str(video)], check=True)

    out = decodable_copy(video, tmp_path / "copies", "av1")

    assert can_decode(out)                      # the original when this OpenCV reads AV1, otherwise the copy
    assert probe_video(out)["total_frames"] == 20


class _Provider:
    """Answers the scene and brand requests; records the frames it was sent."""

    def __init__(self):
        self.frames: list[Path] = []

    def analyze_frames(self, system, task, frames, schema):
        self.frames += [f.path for f in frames]
        if "brands" in schema["properties"]:
            parsed = {"brands": [], "unidentified_marks": []}
        else:
            parsed = {"setting": "outdoor", "context": "court", "participation": "solo", "performer_count": 1,
                      "activity": "basketball shooting", "products": ["basketball"],
                      "confidence": dict.fromkeys(("setting", "context", "participation", "count", "activity",
                                                   "products"), 0.9)}
        return ProviderResult(text="", parsed=parsed, usage=Usage(input_tokens_total=10, output_tokens_total=5),
                              request_id="r", model_version="fake", finish_reason="stop")


@needs_ffmpeg
def test_the_analyzer_reads_frames_from_the_copy_and_keeps_the_original_hash(tmp_path: Path, monkeypatch):
    video = make_video(tmp_path / "clip.mp4", n_frames=30, fps=10.0)
    _pretend_undecodable(monkeypatch, video)
    provider = _Provider()
    cfg = AnalyzerConfig(cache_dir=tmp_path / "cache", frames_dir=tmp_path / "frames", workers=1)
    settings = BenchmarkSettings.from_env()

    result = ModuleAnalyzer(cfg, settings, provider_factory=lambda s: provider).analyze(video)

    assert result["modules"]["environment"]["attributes"] == {"setting": "outdoor", "context": "court"}
    assert provider.frames and all(p.parts[-3].endswith("__h264") for p in provider.frames)
    sha = result["video"]["source_sha256"]
    assert all(p.name.startswith(sha[:16]) for p in (tmp_path / "cache").glob("*.json"))
