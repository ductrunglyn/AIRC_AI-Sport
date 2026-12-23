"""Skill score, rule verdicts with the grey zone, and the real-time helpers (offline, no API)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from bball_bench.agonup import realtime
from bball_bench.agonup.demo_server import parse_rules
from bball_bench.agonup.performance import (
    Rule, at_least, at_most, check_rules, person_names, score_juggling, score_shots, summarize_verdicts,
)
from bball_bench.agonup.realtime import cut_chunk, plan_chunks, predicted_start, required_buffer, safe_until, simulate_playback
from bball_bench.video.discovery import probe_video
from bball_bench.video.frames import keyframe_times, wide_gamut


def shots(*spec):
    return [{"t": t, "person": p, "outcome": o} for t, p, o in spec]


def test_score_formula_total_points_and_people_in_order():
    s = shots((1.0, "B", "made"), (2.0, "A", "missed"), (3.0, "B", "made"), (4.0, "B", "missed"), (5.0, "A", "made"))
    perf = score_shots(s, required_attempts=4)
    b, a = perf["people"]  # first appearance: B is "Player 1"
    assert (b["person"], b["attempts"], b["made"], b["score"], b["total_points"], b["longest_streak"]) == \
        ("Player 1", 3, 2, 50, 2, 2)                     # 100 x 2 / max(3, 4)
    assert (a["person"], a["score"]) == ("Player 2", 25)  # 100 x 1 / max(2, 4)
    assert perf["status"] == "scored"
    # The timeline gives the running total the live panel shows; it only goes up.
    assert [e["total_points"] for e in perf["timeline"] if e["person"] == "Player 1"] == [1, 2, 2]


def test_score_status_unknown_when_outcomes_unclear_or_sport_not_reliable():
    s = shots((1, "A", "made"), (2, "A", "uncertain"), (3, "A", "missed"), (4, "A", "uncertain"))
    assert score_shots(s)["status"] == "unknown"                       # 50 % uncertain > 20 %
    assert score_shots(shots((1, "A", "made")), "football_shooting")["status"] == "unknown"
    assert score_shots(shots((1, "A", "made")), "dance")["status"] == "not_applicable"


def test_person_names_keep_existing_display_names():
    assert person_names(["Player 2", "x", "y"]) == {"Player 2": "Player 2", "x": "Player 1", "y": "Player 3"}


def test_grey_zone():
    # "at least 5" with +-1: 6 is the first sure pass, 3 the last sure fail
    assert [at_least(m, 5, 1) for m in (3, 4, 5, 6)] == ["fail", "unknown", "unknown", "pass"]
    assert [at_least(m, 5, 0) for m in (4, 5)] == ["fail", "pass"]
    assert [at_most(m, 60, 1) for m in (58, 59.5, 61.5)] == ["pass", "unknown", "fail"]
    assert at_least(None, 5, 1) == "unknown"


def test_rules_from_modules_and_performance():
    modules = {"activity": {"attributes": {"activity": "basketball shooting"}, "confidence": {"activity": 0.9}},
               "people": {"attributes": {"participation": "multiple", "count": 2},
                          "confidence": {"participation": 0.95}}}
    perf = score_shots(shots((1, "A", "made"), (2, "A", "made"), (8, "B", "made"), (9, "B", "missed"),
                             (70, "B", "made"), (71, "A", "made"), (72, "A", "made")))
    rules = [Rule("activity", {"any_of": ["basketball shooting"]}), Rule("solo"), Rule("attempts", {"min": 5}),
             Rule("attempts", {"exact": 7}), Rule("min_made", {"min": 5}), Rule("time_limit", {"seconds": 60}),
             Rule("result_visible"), Rule("shot_position", {}), Rule("min_juggles", {"min": 20})]
    v = {r["rule"] + str(r["params"]): r["verdict"] for r in check_rules(rules, modules=modules, performance=perf)}
    assert v["activity{'any_of': ['basketball shooting']}"] == "pass"
    assert v["solo{}"] == "fail"
    assert v["attempts{'min': 5}"] == "pass"           # 7 - 1 >= 5
    assert v["attempts{'exact': 7}"] == "unknown"      # exact counts cannot be confirmed with a +-1 error
    assert v["min_made{'min': 5}"] == "pass"           # 6 made: 6 - 1 >= 5
    assert v["time_limit{'seconds': 60}"] == "fail"    # 71 s from first to last attempt
    assert v["result_visible{}"] == "pass"
    assert v["shot_position{}"] == "unknown" and v["min_juggles{'min': 20}"] == "unknown"
    # With labels (no error band) the same counts give firm answers.
    exact = check_rules([Rule("attempts", {"exact": 7})], performance=perf, from_labels=True)
    assert exact[0]["verdict"] == "pass"
    assert summarize_verdicts([{"verdict": "pass"}, {"verdict": "unknown"}]) == "unknown"
    assert summarize_verdicts([{"verdict": "pass"}, {"verdict": "fail"}]) == "fail"


def test_juggling_points_are_touches_and_streak_breaks_on_ground():
    ev = [{"t": 1.0, "type": "touch", "person": "P1"}, {"t": 1.5, "type": "touch", "person": "P1"},
          {"t": 2.0, "type": "ground", "person": None}, {"t": 3.0, "type": "touch", "person": "P2"}]
    perf = score_juggling(ev)
    assert [(p["person"], p["touches"]) for p in perf["people"]] == [("Player 1", 2), ("Player 2", 1)]
    assert perf["longest_streak"] == 2 and perf["grounds"] == 1 and perf["status"] == "unknown"


def test_plan_chunks_tile_the_video_with_context():
    plans = plan_chunks(90.0)
    assert plans[0].core_start == 0 and plans[0].core_end == 8.0 and plans[-1].core_end == 90.0
    assert all(a.core_end == b.core_start for a, b in zip(plans, plans[1:]))
    assert all(p.win_start == max(0, p.core_start - 1) and p.win_end == min(90, p.core_end + 4) for p in plans)
    assert [p.core_end for p in plan_chunks(10.0)] == [10.0]       # no 2-second leftover chunk
    for d in (5.0, 17.3, 33.0, 60.0, 94.0, 180.0):
        assert all(p.win_end - p.win_start <= 17.51 for p in plan_chunks(d))      # one detection request each


def test_plan_chunks_open_on_keyframes():
    keys = [0.0, 8.333, 13.0, 20.1, 28.433, 36.766]
    plans = plan_chunks(42.0, keys)
    assert [p.win_start for p in plans] == [0.0, 8.333, 20.1, 28.433, 36.766]
    assert plans[-1].core_end == 42.0 and all(a.core_end == b.core_start for a, b in zip(plans, plans[1:]))
    assert all(p.win_end - p.win_start <= 17.51 for p in plans)
    assert plan_chunks(42.0, [0.0]) == plan_chunks(42.0)           # one keyframe only: same as without


def test_required_buffer():
    # frontier reaches 8 s after 40 s of work, 23 s after 50 s, the end (30 s) after 55 s
    assert required_buffer([(40, 8), (50, 23), (55, 30)], 30) == 42.0   # playback must not pass 8 s before 50 s
    assert required_buffer([(5, 30)], 30) == 5.0


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_cut_chunk_keeps_the_frames_of_the_window(tmp_path: Path):
    import cv2
    import numpy as np

    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=20:duration=6", "-c:v", "libx264",
                    "-g", "25", "-pix_fmt", "yuv420p", str(video)], check=True)
    keys = keyframe_times(video)
    assert keys[:3] == [0.0, 1.25, 2.5]

    def frames(p: Path) -> list:
        cap, out = cv2.VideoCapture(str(p)), []
        while (got := cap.read())[0]:
            out.append(got[1].astype(int))
        return out

    src = frames(video)
    for k, (start, end, at_key) in enumerate(((0.0, 2.0, False), (2.5, 4.5, True), (1.0, 3.0, False))):
        cut_chunk(video, tmp_path / f"{k}.mp4", start, end, at_key)
        got = frames(tmp_path / f"{k}.mp4")
        assert abs(len(got) - 40) <= 3
        err = [float(np.abs(got[0] - src[i]).mean()) for i in range(len(src))]
        assert int(np.argmin(err)) == round(start * 20)             # its first frame is the window's first frame


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_wide_gamut_videos_are_cut_as_ordinary_colour(tmp_path: Path):
    """An iPhone's Display P3 tag makes OpenCV 5 convert every frame 20 times slower."""
    video = tmp_path / "p3.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=20:duration=5", "-c:v", "libx264", "-g", "25",
                    "-pix_fmt", "yuv420p", "-bsf:v", "h264_metadata=colour_primaries=12", str(video)], check=True)
    assert wide_gamut(video)
    for k, (start, at_key) in enumerate(((0.0, False), (1.25, True), (1.0, False))):
        cut_chunk(video, tmp_path / f"{k}.mp4", start, start + 2, at_key, retag=True)
        assert not wide_gamut(tmp_path / f"{k}.mp4") and probe_video(tmp_path / f"{k}.mp4")["readable"]


def test_safe_until_stops_one_second_before_the_first_unverified_attempt():
    first, second = plan_chunks(30.0)[:2]                              # cores 0-8 (clip from 0) and 8-23 (clip from 7)
    assert safe_until(first, []) == 8.0                                # nothing found: the whole core can be played
    assert safe_until(first, [5.5, 7.0]) == 4.5                        # verification can move a release by up to 1 s
    assert safe_until(first, [0.4]) == 0.0
    assert safe_until(first, [11.0]) == 8.0                            # it belongs to the next chunk
    assert safe_until(second, [0.0, 10.0]) == 8.0                      # 7.0 s is within reach of this core
    assert safe_until(second, [6.0]) == 12.0


def test_predicted_start_waits_only_for_what_playback_would_reach(monkeypatch):
    monkeypatch.setattr(realtime, "DETECT_SECONDS", 10.0)
    monkeypatch.setattr(realtime, "VERIFY_SECONDS", 10.0)
    plans = [realtime.ChunkPlan(0, 0, 8, 0, 12), realtime.ChunkPlan(1, 8, 23, 7, 27), realtime.ChunkPlan(2, 23, 30, 22, 30)]
    started = {0: 1.0, 1: 1.0, 2: 1.0}
    # detection done at 11 s: chunk 0 is playable to 5 s; all chunks expected at 21 s
    assert predicted_start(plans, set(), {0: 5.0}, started, {0: 11.0}, 11.0, 6, margin=0.0) == 16.0
    assert predicted_start(plans, set(), {}, started, {}, 11.0, 6, margin=0.0) == 21.0      # nothing playable yet
    assert predicted_start(plans, {0, 1}, {}, started, {}, 22.0, 6, margin=0.0) == 22.0     # 23 s ahead already
    # detected late: verified at 25 s, so playback (8 s behind it) starts at 17 s
    assert predicted_start(plans, {0}, {}, started, {1: 15.0}, 15.0, 6, margin=0.0) == 17.0
    # two at a time: the third chunk starts when one of the first two ends (21 s), so it is ready at 41 s
    assert predicted_start(plans, set(), {0: 8.0}, {0: 1.0, 1: 1.0}, {0: 11.0}, 11.0, 2, margin=0.0) == 18.0


def test_simulate_playback_start_and_pauses():
    ev = [{"type": "frontier", "wall": 11.0, "seconds": 5.0, "start_at": 15.0},
          {"type": "frontier", "wall": 19.0, "seconds": 23.0, "start_at": 19.0},
          {"type": "frontier", "wall": 24.0, "seconds": 30.0}, {"type": "done", "wall": 40.0}]
    assert simulate_playback(ev, 30.0) == {"start": 15.0, "pauses": 0, "paused_seconds": 0.0}
    ev[1]["wall"] = 26.0                                               # late: playback stops at 5 s (20 s) until 26 s
    ev[2]["wall"] = 28.0
    assert simulate_playback(ev, 30.0) == {"start": 15.0, "pauses": 1, "paused_seconds": 6.0}
    assert simulate_playback([{"type": "frontier", "wall": 9.0, "seconds": 30.0}], 30.0)["start"] == 9.0


def test_parse_rules_drops_unknown_templates_and_bad_params():
    rules = parse_rules([{"rule": "min_made", "params": {"min": 3, "evil": {"x": 1}}}, {"rule": "drop_table"},
                         "x", {"rule": "activity", "params": {"any_of": ["basketball shooting"]}}])
    assert [(r.kind, r.params) for r in rules] == [("min_made", {"min": 3}),
                                                   ("activity", {"any_of": ["basketball shooting"]})]


def test_count_rules_are_unknown_when_the_score_is_not_reliable():
    s = shots((1, "A", "made"), (2, "A", "made"), (3, "A", "made"), (4, "A", "made"), (5, "A", "made"))
    football = check_rules([Rule("min_made", {"min": 2}), Rule("attempts", {"min": 2})],
                           performance=score_shots(s, "football_shooting"))
    assert [r["verdict"] for r in football] == ["unknown", "unknown"] and football[0]["measured"] == 5
    unclear = score_shots(s + shots((6, "A", "uncertain"), (7, "A", "uncertain")))   # 2/7 unclear > 20 %
    assert check_rules([Rule("min_made", {"min": 2})], performance=unclear)[0]["verdict"] == "unknown"
    assert check_rules([Rule("attempts", {"min": 2})], performance=unclear)[0]["verdict"] == "pass"


def test_live_linking_keeps_identity_numbers_by_appearance_and_splits_simultaneous(monkeypatch, tmp_path):
    from bball_bench.agonup import realtime as rt
    from bball_bench.llm.types import ProviderResult, Usage

    class Rec:
        path, timestamp_seconds = "f.jpg", 0.0

    monkeypatch.setattr(rt, "extract_window", lambda *a, **k: [Rec()])
    answers: list = []

    class FakeProvider:
        def analyze_frames(self, system, task, frames, schema):
            return ProviderResult(text="", parsed={"assignments": answers.pop(0)}, usage=Usage(), request_id=None,
                                  model_version=None, finish_reason=None)

    runner = rt.Runner.__new__(rt.Runner)
    runner._lp = FakeProvider()
    job = rt.Job("j", tmp_path / "v.mp4", "basketball_shooting", [])
    v = {"video_id": "v", "fps": 30.0, "total_frames": 900}
    a = lambda *pids: [{"attempt": k, "person_id": p, "description": ""} for k, p in enumerate(pids, 1)]  # noqa: E731
    later = [{"uid": "1:0", "t": 20.0, "stage1": "c1:P1"}, {"uid": "1:1", "t": 25.0, "stage1": "c1:P2"}]
    answers.append(a("a", "b"))
    assert runner._link(job, v, later) == {"1:0": "Player 1", "1:1": "Player 2"}
    # The first chunk finishes later: its attempt (t=3) is by the person of t=25; one more attempt at t=25.1 is a
    # different stage-1 person whom linking wrongly merges with t=25.
    allshots = [{"uid": "0:0", "t": 3.0, "stage1": "c0:P1"}, *later, {"uid": "1:2", "t": 25.1, "stage1": "c1:P3"}]
    answers.append(a("x", "y", "x", "x"))
    out = runner._link(job, v, allshots)
    assert out["0:0"] == out["1:1"] == "Player 1"          # same person, numbered by first appearance
    assert out["1:0"] == "Player 2"
    assert out["1:2"] == "Player 3"                         # simultaneous attempt: a new person, not someone else
