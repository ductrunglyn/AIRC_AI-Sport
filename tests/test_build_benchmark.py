"""The benchmark builder's own arithmetic (offline)."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_benchmark import quantile  # noqa: E402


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
