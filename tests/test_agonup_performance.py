"""Skill score, rule verdicts with the grey zone, and the real-time helpers (offline, no API)."""

from __future__ import annotations

from bball_bench.agonup.demo_server import parse_rules
from bball_bench.agonup.performance import (
    Rule, at_least, at_most, check_rules, person_names, score_juggling, score_shots, summarize_verdicts,
)
from bball_bench.agonup.realtime import plan_chunks, required_buffer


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


def test_required_buffer():
    # frontier reaches 8 s after 40 s of work, 23 s after 50 s, the end (30 s) after 55 s
    assert required_buffer([(40, 8), (50, 23), (55, 30)], 30) == 42.0   # playback must not pass 8 s before 50 s
    assert required_buffer([(5, 30)], 30) == 5.0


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
