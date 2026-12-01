"""Juggling counter: event logic on synthetic ball paths (offline, no detector)."""

from __future__ import annotations

import math

import numpy as np

from bball_bench.juggling.evaluate import match_times, score_video
from bball_bench.juggling.events import (
    GROUND, TOUCH, Params, PersonTracker, build_streaks, detect_events, fill_gaps, is_physical, person_stats,
)
from bball_bench.juggling.tracking import mark_static, select_ball

FPS = 30.0
H = 1024
FEET_Y = 900.0  # bottom of the player's box = ground line
PERSON = [200.0, 560.0, 380.0, FEET_Y]  # 340 px tall -> 200 px per metre for a 1.7 m person
G_PX = 9.81 * (FEET_Y - 560.0) / 1.7
BALL = 30.0


def flight(y0: float, apex_rise: float, y1: float) -> np.ndarray:
    """Ball centre y while it rises `apex_rise` px above y0 and falls to y1, under gravity, sampled at FPS."""
    v0 = math.sqrt(2 * G_PX * apex_rise)
    t_up = v0 / G_PX
    t_down = math.sqrt(2 * (y1 - (y0 - apex_rise)) / G_PX)
    t = np.arange(0, t_up + t_down, 1 / FPS)
    return y0 - v0 * t + 0.5 * G_PX * t**2


def juggling_track(n_touches: int, drop: bool) -> dict:
    """Foot juggling at foot height (ball bottom well above the ground), optionally ending with a ground bounce."""
    foot_y = FEET_Y - 60  # ball centre at the touch
    ys = [np.linspace(foot_y - 200, foot_y, 10)]  # the ball comes down onto the first touch
    for _ in range(n_touches - 1):
        ys.append(flight(foot_y, 150, foot_y)[1:])
    ground_y = FEET_Y - BALL / 2
    if drop:
        ys.append(flight(foot_y, 150, ground_y)[1:])  # last touch, the ball falls to the ground...
        ys.append(flight(ground_y, 60, ground_y)[1:])  # ...bounces back low (0.3 of the fall)...
        ys.append(np.full(20, ground_y))  # ...and rests
    else:
        ys.append(flight(foot_y, 150, foot_y - 120)[1:])  # caught in the air
    cy = np.concatenate(ys)
    n = len(cy)
    return {
        "fps": FPS, "height": H, "frames": n,
        "cx": [300.0] * n, "cy": [float(v) for v in cy], "bw": [BALL] * n, "bh": [BALL] * n,
        "cuts": [False] * n, "persons": [[[1, *PERSON]] for _ in range(n)],
    }


def test_fill_gaps_fills_short_gaps_only():
    y = np.array([0, np.nan, 2, np.nan, np.nan, np.nan, np.nan, 7], dtype=float)
    out = fill_gaps(y, max_gap=2)
    assert out[1] == 1
    assert np.isnan(out[3:7]).all()


def test_counts_every_touch_of_a_steady_juggle():
    events = detect_events(juggling_track(8, drop=False), Params())
    touches = [e for e in events if e["type"] == TOUCH]
    assert len(touches) == 8
    assert {e["person"] for e in touches} == {"P1"}
    assert not [e for e in events if e["type"] == GROUND]


def test_ground_bounce_is_not_a_touch_and_ends_the_streak():
    events = detect_events(juggling_track(6, drop=True), Params())
    kinds = [e["type"] for e in events]
    assert kinds.count(TOUCH) == 6
    assert kinds.count(GROUND) == 1
    assert kinds.index(GROUND) > max(i for i, k in enumerate(kinds) if k == TOUCH)
    streaks = build_streaks(events, Params().streak_gap_s)
    assert streaks[0]["touches"] == 6 and streaks[0]["ended_by"] == GROUND


def test_two_frame_jitter_is_not_physical():
    cy = np.array([500, 500, 500, 560, 500, 500, 500], dtype=float)  # 60 px "fall" in one frame
    assert not is_physical(cy, 3, None, None, 10, FPS, G_PX, 0.5)
    real = flight(800, 150, 800)
    f = len(real) - 1
    path = np.concatenate([real, flight(800, 150, 800)[1:]])
    assert is_physical(path, f, None, None, 30, FPS, G_PX, 0.5)


def test_streaks_end_on_pause_and_per_person_runs():
    ev = [{"t": t, "type": TOUCH, "person": p} for t, p in
          [(0.0, "P1"), (0.5, "P1"), (1.0, "P2"), (1.5, "P2"), (2.0, "P2"), (5.0, "P1")]]
    streaks = build_streaks(ev, streak_gap_s=1.5)
    assert [s["touches"] for s in streaks] == [5, 1]
    assert streaks[0]["ended_by"] == "pause"
    stats = {s["person"]: s for s in person_stats(ev, streaks)}
    assert stats["P1"]["touches"] == 3 and stats["P1"]["longest_streak"] == 2
    assert stats["P2"]["longest_streak"] == 3


def test_person_tracker_keeps_id_when_the_box_changes_shape():
    tr = PersonTracker()
    a = tr.update(0, [[100, 100, 200, 400]])
    b = tr.update(1, [[60, 120, 260, 400]])  # legs out: low overlap, same centre area
    c = tr.update(2, [[600, 100, 700, 400]])  # someone else
    assert a == b and c != a


def test_static_ball_and_icon_are_ignored():
    frames = 31
    cands = []
    for i in range(frames):
        moving = [300.0, 800.0 - 10 * i, BALL, BALL, 0.5]
        icon = [50.0, 50.0, BALL, BALL, 0.9]  # printed on the video, never moves, higher confidence
        cands.append(np.array([icon, moving]))
    static = mark_static(cands, FPS)
    picked = select_ball(cands, static, FPS, H)
    assert np.allclose(picked[:, 0], 300.0)


def test_match_and_score_against_labels():
    assert match_times([1.0, 2.05, 3.5], [1.1, 2.0, 9.0], tol=0.2) == [(0, 0), (1, 1)]
    pred = [{"t": t, "type": TOUCH, "person": "P1"} for t in (1.0, 1.5, 2.0, 2.6)]
    labels = [{"t": t, "type": TOUCH, "person": "P1"} for t in (1.05, 1.5, 2.0)] + [{"t": 3.0, "type": GROUND}]
    s = score_video(pred, labels, touch_tol=0.2, ground_tol=0.3, streak_gap_s=1.5)
    assert s["touch"]["matched"] == 3 and s["touch"]["count_error"] == 1
    assert s["ground"]["labelled"] == 1 and s["ground"]["recall"] == 0
    assert s["people"] == [{"person": "P1", "labelled": 3, "predicted": 4, "error": 1}]
