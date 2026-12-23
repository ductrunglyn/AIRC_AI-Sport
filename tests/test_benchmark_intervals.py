"""The bootstrap behind benchmark/v*/intervals.md (offline)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from benchmark_intervals import bootstrap, interval, totals  # noqa: E402

A = {"v1": (4, 0, 0, 4, 4), "v2": (3, 1, 1, 2, 3), "v3": (0, 2, 2, 0, 0)}


def test_totals_pool_the_attempts():
    f1, right = totals(list(A.values()))
    assert f1 == pytest.approx(14 / 20) and right == pytest.approx(6 / 7)
    assert totals([(0, 0, 0, 0, 0)]) == (0.0, 0.0)


def test_configurations_are_compared_on_the_same_draws():
    d = bootstrap({"a": A, "b": A}, {"v1": "x", "v2": "y", "v3": "y"}, 200)
    assert len(d["a"]) == 200 and d["a"] == d["b"]                      # paired: identical answers never differ
    assert len({x[0] for x in d["a"]}) == 3                             # x+x, x+y, y+y: v2 and v3 are drawn together
    lo, hi = interval([x[0] for x in d["a"]])
    assert lo == pytest.approx(6 / 12) and hi == 1.0
