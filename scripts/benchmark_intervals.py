#!/usr/bin/env python3
"""95 % intervals for a built benchmark: is one configuration better than another, or is it the choice of videos?

Paired bootstrap over sources (account, venue or series: videos of one source are alike, so they are drawn together).
Each draw scores every configuration on the same videos. It covers which videos are in the set, not that a model asked
twice can answer differently: every configuration was run once. No API call.

  python scripts/benchmark_intervals.py --version 1.0 --realtime benchmark/v1.0/runs/realtime_aws_2026-12-23.json
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

import _bootstrap  # noqa: F401
import brand_reference
from build_benchmark import SHOT_CONFIGS, TOLERANCE, brand_sets, quantile, realtime_records, shot_records

from bball_bench.annotation.core import load_verified
from bball_bench.config import MANIFEST_PATH, PROJECT_ROOT
from bball_bench.evaluation.metrics import evaluate
from bball_bench.jsonio import read_json

BASE = "gpt-6-luna"


def counts(label: dict, pred: dict) -> tuple[int, int, int, int, int]:
    """One video: attempts found, wrong, missed; made/missed answers that are right, and how many are judged."""
    o = next(iter(evaluate({label["video_id"]: label}, {}, [pred], [], TOLERANCE)["groups"].values()))["overall"]
    acc, d = o["made_missed"]["accuracy"], o["detection"]
    return d["tp"], d["fp"], d["fn"], round((acc["value"] or 0) * acc["n"]), acc["n"]


def totals(rows: list[tuple]) -> tuple[float, float]:
    tp, fp, fn, right, judged = (sum(r[i] for r in rows) for i in range(5))
    return (2 * tp / (2 * tp + fp + fn) if tp else 0.0), (right / judged if judged else 0.0)


def bootstrap(per_video: dict[str, dict[str, tuple]], source: dict[str, str], draws: int, seed: int = 0) -> dict[str, list[tuple]]:
    """{configuration: [(F1, made/missed) of each draw]}, the same drawn sources for every configuration."""
    groups: dict[str, list[str]] = {}
    for vid, s in sorted(source.items()):
        groups.setdefault(s, []).append(vid)
    names, rng = sorted(groups), random.Random(seed)
    out: dict[str, list[tuple]] = {c: [] for c in per_video}
    for _ in range(draws):
        vids = [v for s in rng.choices(names, k=len(names)) for v in groups[s]]
        for c, rows in per_video.items():
            out[c].append(totals([rows[v] for v in vids]))
    return out


def brand_lines(ds: dict, published: dict, draws: int) -> list[str]:
    """The same bootstrap for the brands: F1 of every model and its difference to the default."""
    reference = brand_reference.read_reference(PROJECT_ROOT / "ground_truth" / "brands.csv")
    right, wrong, got = brand_sets(reference, brand_reference.load_models())
    # (right, wrong, missed) per video; the two last numbers are for made/missed, which brands do not have
    per_video = {m: {v: (len(r := {k for k in g & right if k[0] == v}), sum(k[0] == v for k in g & wrong),
                         sum(k[0] == v for k in right) - len(r), 0, 0) for v in ds} for m, g in got.items()}
    f1 = {m: totals(list(rows.values()))[0] for m, rows in per_video.items()}
    for m in f1:
        if abs(f1[m] - published[m]["f1"]) > 5e-4:
            raise SystemExit(f"brands, {m}: {f1[m]:.4f} here, {published[m]['f1']} in results.json")
    drawn = bootstrap(per_video, {v: ds[v]["source"] for v in ds}, draws)
    lines = ["", "## Brands", "", "| Model | F1 (95 % interval) | F1 minus default |", "|---|---|---|"]
    for m in per_video:
        lo, hi = interval([x[0] for x in drawn[m]])
        dl, dh = interval([x[0] - y[0] for x, y in zip(drawn[m], drawn[BASE])])
        diff = "–" if m == BASE else f"{f1[m] - f1[BASE]:+.3f} ({dl:+.3f} to {dh:+.3f}), {'clear' if dl > 0 or dh < 0 else 'not clear'}"
        lines.append(f"| {m} | {f1[m]:.3f} ({lo:.3f}–{hi:.3f}) | {diff} |")
    return lines


def interval(values: list[float]) -> tuple[float, float]:
    return quantile(values, .025), quantile(values, .975)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--realtime", type=Path)
    ap.add_argument("--draws", type=int, default=10_000)
    a = ap.parse_args()
    out = PROJECT_ROOT / "benchmark" / f"v{a.version}"
    ds = {v["video_id"]: v for v in read_json(out / "dataset.json")["videos"]}
    manifest = read_json(MANIFEST_PATH)
    verified = {k: v for k, v in load_verified(manifest=manifest)[0].items() if k in ds and ds[k]["label_status"] == "verified"}
    by_sha = {v["video_sha256"]: k for k, v in ds.items()}
    configs = {cid: (name, shot_records(PROJECT_ROOT / folder, by_sha, stage)[0]) for cid, name, folder, stage in SHOT_CONFIGS}
    if a.realtime:
        files = {k.lower(): v["video_id"] for v in manifest["videos"]
                 for k in (v["video_id"], Path(v["relative_path"]).stem, Path(v["source_filename"]).stem)}
        configs["realtime"] = ("gpt-6-luna, real-time path on AWS (deployed)", realtime_records(a.realtime, by_sha, files)[0])
    per_video = {c: {v: counts(verified[v], preds[v]) for v in verified} for c, (_, preds) in configs.items()}
    results = read_json(out / "results.json")
    published = results["configs"]
    for c, rows in per_video.items():           # the videos one by one must add up to the published score
        want = published["gpt-6-luna-realtime" if c == "realtime" else c]["scores"]["all"]
        f1, right = totals(list(rows.values()))
        if abs(f1 - want["f1"]) > 5e-4 or abs(right - want["made_missed"]) > 5e-4:
            raise SystemExit(f"{c}: {f1:.4f} / {right:.4f} here, {want['f1']} / {want['made_missed']} in results.json")
    source = {v: ds[v]["source"] for v in verified}
    draws = bootstrap(per_video, source, a.draws)
    lines = [f"# Intervals for benchmark v{a.version}", "",
             f"Written by `scripts/benchmark_intervals.py`: paired bootstrap, {a.draws:,} draws over the {len(set(source.values()))} sources of the "
             f"{len(verified)} labelled videos. The scores are those of `results.json`.", "",
             "A difference is clear when its interval does not contain 0. The intervals cover the choice of videos, not that a model asked",
             "twice can answer differently: every configuration was run once.", "",
             "| Configuration | F1 (95 % interval) | Made/missed (95 % interval) | F1 minus default | Made/missed minus default |", "|---|---|---|---|---|"]
    for c, (name, _) in configs.items():
        f1, right = totals(list(per_video[c].values()))
        (fl, fh), (rl, rh) = interval([x[0] for x in draws[c]]), interval([x[1] for x in draws[c]])
        row = f"| {name} | {f1:.3f} ({fl:.3f}–{fh:.3f}) | {right:.0%} ({rl:.0%}–{rh:.0%}) |"
        if c == BASE:
            row += " – | – |"
        else:
            base = totals(list(per_video[BASE].values()))
            for i, now in enumerate((f1, right)):
                lo, hi = interval([x[i] - y[i] for x, y in zip(draws[c], draws[BASE])])
                clear = "clear" if lo > 0 or hi < 0 else "not clear"
                row += (f" {now - base[i]:+.3f} ({lo:+.3f} to {hi:+.3f}), {clear} |" if i == 0
                        else f" {100 * (now - base[i]):+.0f} points ({100 * lo:+.0f} to {100 * hi:+.0f}), {clear} |")
        lines.append(row)
    if "f1" in next(iter(results["brands"].values())):     # since v1.2
        lines += brand_lines(ds, results["brands"], a.draws)
    (out / "intervals.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[8:]))


if __name__ == "__main__":
    main()
