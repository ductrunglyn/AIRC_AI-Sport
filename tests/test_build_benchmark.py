"""The benchmark builder's own arithmetic (offline)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_benchmark import TIMES_31, clean_times, quantile, shot_records  # noqa: E402

from bball_bench.jsonio import append_jsonl, write_json_atomic  # noqa: E402


def test_split_v2_never_puts_one_source_on_both_sides():
    split = yaml.safe_load((ROOT / "config" / "split_v2.yaml").read_text())
    tuning, test = split["tuning"], split["test"]
    assert not set(tuning) & set(test) and len(tuning) + len(test) == 33
    assert not {v["source"] for v in tuning.values()} & {v["source"] for v in test.values()}
    assert {v["customer"] for v in [*tuning.values(), *test.values()]} == {"original", "agonup"}


def test_quantile_is_the_nearest_rank():
    vals = [float(v) for v in range(1, 21)]
    assert quantile(vals, 0.95) == 19.0 and quantile(vals, 0.5) == 10.0 and quantile([7.0], 0.95) == 7.0
    assert quantile([], 0.95) is None


def _run(folder: Path, sha: str, frames: int, attempts: list) -> None:
    folder.mkdir(parents=True)
    write_json_atomic(folder / "result.json", {"video": {"source_sha256": sha}, "analyzed_at": "2026-12-24", "sport": "basketball",
                                               "attempts": attempts})
    append_jsonl(folder / "usage.jsonl", {"mode": "segmented_frames", "status": "ok", "submitted_frames": frames,
                                          "latency_seconds": 1.0, "cost": {"total_cost_usd": 0.01},
                                          "usage": {"input_tokens_total": 2000 + 1000 * frames, "output_tokens_total": 100}})


def test_a_run_that_was_sent_no_picture_is_not_a_result(tmp_path: Path):
    """An unreadable video once gave two models "no attempts" for a video they had never been shown."""
    _run(tmp_path / "seen", "a" * 64, 40, [])                      # really no attempt in it
    _run(tmp_path / "not_seen", "b" * 64, 0, [])

    preds, use = shot_records(tmp_path, {"a" * 64: "video_a", "b" * 64: "video_b"}, "final")

    assert set(preds) == set(use) == {"video_a"}                   # video_b is missing, so its configuration is refused


def test_gemini_31_times_leave_out_waits_for_our_own_limit_but_keep_a_slow_service():
    runs = json.loads(TIMES_31.read_text())
    assert len(runs) == 33 and sum(bool(r["failed"]) for r in runs.values()) == 2
    times = clean_times("gemini-3.1-flash-lite")
    assert len(times) == 21 and max(times) > 500        # the slowest waited for an overloaded service (503), not for a limit (429)
    assert clean_times("gpt-6-luna") is None            # no such limits: all its runs count
