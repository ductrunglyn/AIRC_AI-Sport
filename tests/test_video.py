from __future__ import annotations

import shutil
from pathlib import Path

from factories import make_video

from bball_bench.annotation.core import write_templates
from bball_bench.jsonio import read_json
from bball_bench.video.discovery import build_manifest, discover_videos, make_video_id, probe_video
from bball_bench.video.frames import SamplingConfig, extract_frames, subsample_evenly, uniform_indices


def test_discovery_ignores_generated_and_env_dirs(tmp_path: Path):
    make_video(tmp_path / "a.MP4")
    (tmp_path / "sub").mkdir()
    make_video(tmp_path / "sub" / "b.mov")
    for d in (".venv", "frames", "benchmark_results", ".git", "node_modules"):
        (tmp_path / d).mkdir()
        make_video(tmp_path / d / "x.mp4")
    (tmp_path / "notes.txt").write_text("x")
    found = [p.relative_to(tmp_path).as_posix() for p in discover_videos(tmp_path)]
    assert found == ["a.MP4", "sub/b.mov"]


def test_probe_metadata(video_file: Path):
    meta = probe_video(video_file)
    assert meta["readable"] and meta["fps"] == 10.0 and meta["total_frames"] == 30
    assert (meta["width"], meta["height"]) == (64, 48)
    assert abs(meta["duration_seconds"] - 3.0) < 1e-6


def test_manifest_detects_duplicates_and_templates_do_not_overwrite(tmp_path: Path):
    make_video(tmp_path / "a.mp4")
    shutil.copy(tmp_path / "a.mp4", tmp_path / "copy.mp4")
    m = build_manifest(tmp_path)
    assert m["video_count"] == 2 and m["unique_video_count"] == 1
    dup = [v for v in m["videos"] if v["duplicate_of"]]
    assert len(dup) == 1 and dup[0]["duplicate_of"] == "a"
    ann_dir = tmp_path / "ann"
    created, skipped = write_templates(m, ann_dir)
    assert created == ["a"] and skipped == ["copy"]
    path = ann_dir / "a.json"
    data = read_json(path)
    assert data["shots"] == [] and data["annotation_status"] == "draft"
    path.write_text(path.read_text().replace('"notes": ""', '"notes": "human edit"'))
    created2, _ = write_templates(m, ann_dir)
    assert created2 == [] and read_json(path)["notes"] == "human edit"


def test_video_id_collision_gets_hash_suffix():
    taken: set[str] = set()
    assert make_video_id(Path("x/Clip 1.mp4"), "abcdef0123", taken) == "clip_1"
    assert make_video_id(Path("y/Clip 1.mp4"), "abcdef0123", taken) == "clip_1_abcdef01"


def test_uniform_indices_and_subsample():
    assert uniform_indices(30, 10.0, 1.0) == [0, 10, 20]
    assert uniform_indices(0, 10.0, 1.0) == []
    assert uniform_indices(31, 29.97, 0.5)[:3] == [0, 15, 30]
    items = list(range(100))
    s = subsample_evenly(items, 10)
    assert len(s) == 10 and s[0] == 0 and s[-1] == 99 and s == subsample_evenly(items, 10)
    assert subsample_evenly([1, 2], 5) == [1, 2]


def test_extract_frames_deterministic_budget_and_aspect(tmp_path: Path):
    v = make_video(tmp_path / "v.mp4", n_frames=50, size=(96, 48))
    cfg = SamplingConfig(interval_seconds=0.2, max_frames=5, max_side=48, dedup_threshold=0.0)
    fs1 = extract_frames(v, "v", tmp_path / "out", 10.0, 50, cfg, force=True)
    fs2 = extract_frames(v, "v", tmp_path / "out2", 10.0, 50, cfg, force=True)
    assert [f.frame_index for f in fs1.frames] == [f.frame_index for f in fs2.frames]
    assert fs1.candidate_frames == 25 and fs1.submitted_frames == 5
    assert all((f.width, f.height) == (48, 24) for f in fs1.frames)       # aspect 2:1 preserved
    assert [f.timestamp_seconds for f in fs1.frames] == [f.frame_index / 10.0 for f in fs1.frames]
    assert (tmp_path / "out" / "v" / cfg.key() / "index.json").exists()


def test_near_duplicate_frames_are_dropped(tmp_path: Path):
    v = make_video(tmp_path / "s.mp4", n_frames=40, static=True)
    fs = extract_frames(v, "s", tmp_path / "o", 10.0, 40, SamplingConfig(interval_seconds=0.5, dedup_threshold=2.0))
    assert fs.candidate_frames == 8 and fs.submitted_frames == 1 and fs.dropped_near_duplicates == 7


def test_extract_window_in_parallel_never_sees_half_written_frames(tmp_path: Path):
    """Two attempts close together share frames; their windows are decoded by different threads."""
    from concurrent.futures import ThreadPoolExecutor

    import cv2

    from bball_bench.video.frames import extract_window

    video = make_video(tmp_path / "v.mp4", n_frames=60, size=(640, 480))

    def window(k: int) -> int:
        recs = extract_window(video, "v", tmp_path / "f", 10.0, 60, 0.1 * (k % 4), 4.0, 0.1, 768)
        assert all(cv2.imread(str(tmp_path / "f" / "v" / r.path)) is not None for r in recs)
        return len(recs)

    with ThreadPoolExecutor(8) as ex:
        assert min(ex.map(window, range(16))) >= 37
    assert not list((tmp_path / "f" / "v").glob("part_*"))
