"""The pooled brand reference and its scores (offline)."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import brand_reference as br  # noqa: E402
from build_benchmark import brand_scores  # noqa: E402


def _brand(name: str, category: str = "apparel", confidence: str = "high") -> dict:
    return {"brand": name, "category": category, "confidence": confidence, "item": "shirt", "mark_description": "text",
            "best_frame_seconds": 0, "box_in_best_frame": None}


def _run(*names) -> dict:
    return {"v": {"brands": [n if isinstance(n, dict) else _brand(n) for n in names],
                  "usage": {"input_tokens": 10, "output_tokens": 1, "cost_usd": 0.01}}}


def _row(brand: str, verdict: str, same_as: str = "", signed: str = "someone") -> dict:
    return {"video_id": "v", "brand": brand, "key": br.key(brand), "same_as": same_as, "verdict": verdict, "note": "", "proposed_by": "",
            "verified_by": signed, "verified_on": "", "models": "", "categories": ""}


def _reference(*rows) -> dict:
    return {(r["video_id"], r["key"]): r for r in rows}


def test_accents_and_case_do_not_make_another_brand():
    assert br.key("NÜTRL") == br.key("Nutrl") == "nutrl" and br.key("得物") == "得物"


def test_gemini_boxes_are_thousandths_with_y_first():
    assert br.pixel_box("gemini-3.5-flash-lite", [500, 100, 600, 200], 1000, 2000) == [100, 1000, 200, 1200]
    assert br.pixel_box("gpt-6-luna", [100, 1000, 200, 1200], 1000, 2000) == [100, 1000, 200, 1200]
    assert br.pixel_box("gpt-6-luna", [5, 5, 5, 5], 1000, 2000) is None and br.pixel_box("gpt-6-luna", None, 9, 9) is None


def test_the_pool_has_every_models_brands_without_watermarks_and_guesses():
    rows = br.pool({"a": _run("Nike", _brand("TikTok", "platform_overlay")), "b": _run("NIKE", "Puma", _brand("Maybe", confidence="low"))}, ["v"])
    assert [(r["key"], len(r["seen"])) for r in rows] == [("nike", 2), ("puma", 1)]


def test_scores_count_a_brand_once_whatever_its_name():
    ref = _reference(_row("Emirates", "correct"), _row("Fly Emirates", "correct", "emirates"), _row("Nike", "correct"), _row("Kappa", "wrong"),
                     _row("Molten", "unverifiable"))
    s = brand_scores(ref, {"a": _run("Emirates", "Fly Emirates", "Kappa", "Molten"), "b": _run("Fly Emirates", "Nike")})
    assert (s["a"]["found"], s["a"]["wrong"], s["a"]["not_judged"], s["a"]["reference_brands"]) == (1, 1, 1, 2)
    assert s["a"]["precision"] == s["a"]["recall"] == s["a"]["f1"] == 0.5
    assert s["b"]["precision"] == s["b"]["recall"] == s["b"]["f1"] == 1.0


def test_an_unsigned_proposal_counts_for_nothing():
    s = brand_scores(_reference(_row("Nike", "correct"), _row("Puma", "correct", signed="")), {"a": _run("Nike", "Puma")})["a"]
    assert (s["found"], s["reference_brands"], s["not_judged"]) == (1, 1, 1)


def test_import_takes_signed_verdicts_only(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(br, "REFERENCE", tmp_path / "brands.csv")
    monkeypatch.setattr(br.read_reference, "__defaults__", (tmp_path / "brands.csv",))
    monkeypatch.setattr(br.write_reference, "__defaults__", (tmp_path / "brands.csv",))
    br.write_reference([_row("Nike", "correct", signed="")])

    def answers(verdict: str, who: str) -> Path:
        f = tmp_path / "signed.csv"
        with open(f, "w", encoding="utf8", newline="") as h:
            w = csv.writer(h)
            w.writerows([["video_id", "key", "verdict", "note", "verified_by", "verified_on"], ["v", "nike", verdict, "a, \"b\"", who, "2026-12-27"]])
        return f

    for bad in (("correct", " "), ("maybe", "someone")):
        with pytest.raises(SystemExit):
            br.cmd_import(answers(*bad))
    assert br.read_reference()[("v", "nike")]["verified_by"] == ""
    br.cmd_import(answers("wrong", "someone"))
    r = br.read_reference()[("v", "nike")]
    assert (r["verdict"], r["note"], r["verified_by"]) == ("wrong", 'a, "b"', "someone")
