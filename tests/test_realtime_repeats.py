"""The spread between passes, and the figures given for one pass or for all of them."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("realtime_repeats", SCRIPTS / "realtime_repeats.py")
rep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rep)


def run(start: float, paused: float = 0.0, errors: tuple = ()) -> dict:
    return {"play": {"start": start, "pauses": int(paused > 0), "paused_seconds": paused}, "wall": start + 10,
            "cost_shots": 0.01, "cost_modules": 0.002, "errors": list(errors)}


def test_timing_counts_pauses_apart_from_the_start_delay():
    t = rep.timing([run(20), run(22, 1.5), run(30, 13, ("x",))])
    assert (t["start"], t["with_pauses"]) == ("22.0 / 30.0 / 30.0 s", "23.5 / 43.0 / 43.0 s")
    assert (t["paused"], t["paused_over_2s"], t["longest_pause"], t["failed"]) == (2, 1, 13, 1)
    assert abs(t["cost"] - 0.012) < 1e-9


def test_between_passes_compares_the_same_video():
    assert rep.between_passes([{"a": run(20), "b": run(30)}, {"a": run(21), "b": run(25)}]) == (3.0, 5.0)
