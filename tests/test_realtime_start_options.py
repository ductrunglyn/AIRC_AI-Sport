"""The fixed-delay options are computed from when each part of the video was verified."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "realtime_start_options", Path(__file__).resolve().parents[1] / "scripts" / "realtime_start_options.py")
opts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(opts)

RUN = {"duration": 20.0, "wall": 32.0, "shots": [{"t": 4.0}, {"t": 15.0}],
       "frontier": [[9.0, 2.8, 24.0], [22.0, 12.0, 22.0], [30.0, 20.0, 30.0]]}


def test_a_point_is_ready_when_the_analysis_passes_its_attempt():
    assert opts.ready_at(RUN["frontier"], 2.0) == 9.0
    assert opts.ready_at(RUN["frontier"], 4.0) == 22.0          # playable up to 2.8 s only: the attempt was not verified yet
    assert opts.ready_at(RUN["frontier"], 21.0) is None


def test_fixed_delay():
    o = opts.option([RUN], 10)
    # attempts play at 14 and 25 s, their points are ready at 22 and 30 s; the video ends at 30 s
    assert (o["late_max"], o["late_median"], o["on_time"]) == (8.0, 6.5, 0.0)
    assert o["videos_ending_first"] == 0
    assert opts.option([RUN], 18)["on_time"] == 1.0
    assert opts.option([RUN], 0)["wait_at_end_max"] == 10.0


def test_an_attempt_never_verified_is_refused():
    with pytest.raises(SystemExit):
        opts.option([{**RUN, "frontier": [[9.0, 2.8, 24.0]]}], 10)
