#!/usr/bin/env python3
"""Brand-recognition probe: ask the best benchmarked model (gpt-6-luna) which brands are visible in each video.

Frames are sampled at native resolution (1 per second, near-duplicates dropped) and sent in chunks with
image detail=high; the model lists every visible brand with the item it is on, the mark it saw, timestamps and a
pixel box. Per-chunk answers are merged per video. Responses are cached in brand_results/raw/, so a re-run is free.

  python scripts/brand_probe.py --dry-run                 # frames and requests per video, no API call
  python scripts/brand_probe.py --yes --videos <video_id>  # one video first
  python scripts/brand_probe.py --yes                      # all videos in the manifest
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time

import _bootstrap  # noqa: F401
import cv2

os.environ["BENCHMARK_OPENAI_IMAGE_DETAIL"] = "high"  # read by OpenAIProvider at init; logos are small

from bball_bench.config import MANIFEST_PATH, PROJECT_ROOT, BenchmarkSettings
from bball_bench.jsonio import read_json, write_json_atomic
from bball_bench.llm.pricing import estimate_cost, find_entry, load_pricing
from bball_bench.llm.providers import get_provider, validate_config
from bball_bench.llm.retry import call_with_retries
from bball_bench.llm.runner import replace_settings
from bball_bench.llm.types import FrameInput
from bball_bench.logging_setup import setup_logging
from bball_bench.video.frames import SamplingConfig, extract_frames

PROMPT_VERSION = "brand-v1"
OUT = PROJECT_ROOT / "brand_results"
FRAMES = PROJECT_ROOT / "frames" / "brand"
SAMPLING = SamplingConfig(strategy="uniform", interval_seconds=1.0, max_frames=100_000, max_side=1024, jpeg_quality=90)
CHUNK = 24
CATEGORIES = ["footwear", "apparel", "ball", "equipment", "venue_signage", "club_or_team", "kit_sponsor",
              "onscreen_graphic", "platform_overlay", "other"]
CONF_RANK = {"low": 0, "medium": 1, "high": 2}

SYSTEM = (
    "You are a brand-recognition assistant for sports videos. You are given timestamped still frames from one short "
    "video. Identify every commercial brand, club/team or sponsor whose logo, symbol or name is actually visible in "
    "the frames: on footwear, clothing, balls, equipment, the venue (banners, walls, floor, hoop) or on-screen graphics. "
    "Report only marks you can see; never infer a brand from colour, silhouette or style alone. If a logo is visible "
    "but you cannot tell which brand it is, list it under unidentified_marks. The social-media platform watermark "
    "(e.g. TikTok) and the uploader's username are platform overlays: report them with category platform_overlay. "
    "Return valid JSON following the requested schema."
)

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["brands", "unidentified_marks"],
    "properties": {
        "brands": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["brand", "category", "item", "mark_type", "mark_description", "frame_timestamps_seconds",
                         "best_frame_seconds", "box_in_best_frame", "confidence"],
            "properties": {
                "brand": {"type": "string", "description": "Canonical name, e.g. 'Nike', 'Adidas', 'AS Roma'."},
                "category": {"type": "string", "enum": CATEGORIES},
                "item": {"type": "string", "description": "Object/person it is on, e.g. 'shoes of the player in white'."},
                "mark_type": {"type": "string", "enum": ["wordmark_text", "logo_symbol", "crest_or_badge", "symbol_and_text"]},
                "mark_description": {"type": "string", "description": "Exactly what is visible."},
                "frame_timestamps_seconds": {"type": "array", "items": {"type": "number"}},
                "best_frame_seconds": {"type": "number"},
                "box_in_best_frame": {"type": ["array", "null"], "items": {"type": "number"},
                                      "description": "[x_min, y_min, x_max, y_max] in pixels of that frame."},
                "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            }}},
        "unidentified_marks": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["description", "best_frame_seconds", "box_in_best_frame"],
            "properties": {
                "description": {"type": "string"},
                "best_frame_seconds": {"type": "number"},
                "box_in_best_frame": {"type": ["array", "null"], "items": {"type": "number"}},
            }}},
    },
}


def task_text(v: dict, frames: list, w: int, h: int) -> str:
    return (
        f"Video metadata: duration {v['duration_seconds']:.1f} s, resolution {w}x{h}. You are given {len(frames)} "
        f"frames from t={frames[0].timestamp_seconds:.1f}-{frames[-1].timestamp_seconds:.1f} s, each preceded by its "
        "exact timestamp.\n"
        "For each distinct brand seen in these frames return one entry in `brands`:\n"
        "- brand: canonical name (e.g. 'Nike', 'Adidas', 'Puma', 'AS Roma', 'Toyota').\n"
        f"- category: one of {', '.join(CATEGORIES)}. A club crest is club_or_team; a sponsor printed on a kit is "
        "kit_sponsor; the maker's logo on a kit or shoe is apparel or footwear.\n"
        "- item: which object or person it is on.\n"
        "- mark_type and mark_description: what exactly is visible (e.g. 'swoosh on the side of the shoe', "
        "'text TOYOTA across the chest').\n"
        "- frame_timestamps_seconds: every frame where it is visible; best_frame_seconds: the clearest one; "
        f"box_in_best_frame: pixel box [x_min, y_min, x_max, y_max] in that frame ({w}x{h}), or null.\n"
        "- confidence: high = name or logo clearly legible; medium = recognizable but small or partly hidden; "
        "low = uncertain.\n"
        "The same brand on different items (e.g. Nike shoes and a Nike shirt) = separate entries. "
        "If no brand is visible, return empty lists."
    )


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def merge(chunks: list[dict]) -> list[dict]:
    """Merge per-chunk entries by (brand, category); keep the most confident evidence."""
    out: dict[tuple, dict] = {}
    for c in chunks:
        for b in c["brands"]:
            k = (norm(b["brand"]), b["category"])
            cur = out.get(k)
            ts = sorted(set((cur or {}).get("frame_timestamps_seconds", []) + b["frame_timestamps_seconds"]))
            if cur is None or CONF_RANK[b["confidence"]] > CONF_RANK[cur["confidence"]]:
                out[k] = {**b, "frame_timestamps_seconds": ts, "chunks": sorted(set((cur or {}).get("chunks", []) + [c["chunk"]]))}
            else:
                cur["frame_timestamps_seconds"] = ts
                cur["chunks"] = sorted(set(cur["chunks"] + [c["chunk"]]))
    return sorted(out.values(), key=lambda b: (-CONF_RANK[b["confidence"]], b["brand"].lower()))


def crop(fs, t: float, box, out_path) -> None:
    """Save the frame nearest to t, cropped to box (+margin) for visual verification."""
    fr = min(fs.frames, key=lambda f: abs(f.timestamp_seconds - t))
    img = cv2.imread(str(FRAMES / fs.video_id / fs.config_key / fr.path))
    if img is None:
        return
    h, w = img.shape[:2]
    if box and len(box) == 4:
        x0, y0, x1, y1 = (int(round(v)) for v in box)
        m = 60
        x0, y0, x1, y1 = max(0, min(x0, x1) - m), max(0, min(y0, y1) - m), min(w, max(x0, x1) + m), min(h, max(y0, y1) + m)
        if x1 - x0 > 10 and y1 - y0 > 10:
            img = img[y0:y1, x0:x1]
    cv2.imwrite(str(out_path), img)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--videos", nargs="*", help="video_ids (default: all)")
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="send frames without asking")
    args = ap.parse_args()
    setup_logging("WARNING")

    manifest = read_json(MANIFEST_PATH)
    videos = [v for v in manifest["videos"] if not v.get("duplicate_of") and (not args.videos or v["video_id"] in args.videos)]
    settings = replace_settings(BenchmarkSettings.from_env(), provider="openai", model=args.model)
    settings = replace_settings(settings, request_timeout_seconds=max(settings.request_timeout_seconds, 300.0),
                                max_output_tokens=16000)
    price = find_entry(load_pricing(), "openai", args.model)

    framesets = {}
    for v in videos:
        fs = extract_frames(PROJECT_ROOT / v["relative_path"], v["video_id"], FRAMES, v["fps"], v["total_frames"], SAMPLING)
        if not fs.frames:
            print(f"{v['video_id']}: no frames extracted (missing or unreadable video?)")
            return 2
        framesets[v["video_id"]] = fs
    n_req = sum((len(fs.frames) + CHUNK - 1) // CHUNK for fs in framesets.values())
    n_fr = sum(len(fs.frames) for fs in framesets.values())
    print(f"{len(videos)} videos, {n_fr} frames at native size, {n_req} requests of <= {CHUNK} frames "
          f"to openai:{args.model} (detail=high)")
    if args.dry_run:
        print("DRY RUN - no API requests were made.")
        return 0
    problems = validate_config(settings)
    if problems:
        print("Configuration error: " + "; ".join(problems))
        return 2
    if not args.yes and (not sys.stdin.isatty() or input("Type 'yes' to send the frames: ").strip().lower() != "yes"):
        print("cancelled; nothing was sent")
        return 1

    provider = get_provider(settings)
    (OUT / "raw").mkdir(parents=True, exist_ok=True)
    (OUT / "crops").mkdir(parents=True, exist_ok=True)
    summary, rows = {}, []
    for v in videos:
        vid, fs = v["video_id"], framesets[v["video_id"]]
        w, h = fs.frames[0].width, fs.frames[0].height
        chunks, usage = [], {"requests": 0, "input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0,
                             "reasoning_tokens": 0, "cost_usd": 0.0, "latency_s": 0.0}
        for k in range(0, len(fs.frames), CHUNK):
            part = fs.frames[k:k + CHUNK]
            raw_path = OUT / "raw" / f"{vid}__{PROMPT_VERSION}__{args.model}__c{k // CHUNK}.json"
            if raw_path.exists():
                rec = read_json(raw_path)
            else:
                frames = [FrameInput(FRAMES / vid / fs.config_key / f.path, f.timestamp_seconds) for f in part]
                t0 = time.monotonic()
                res, stats = call_with_retries(lambda: provider.analyze_frames(SYSTEM, task_text(v, part, w, h), frames, SCHEMA),
                                               max_retries=settings.max_retries)
                cost = estimate_cost(res.usage, price)
                rec = {"video_id": vid, "chunk": k // CHUNK, "frames": [f.timestamp_seconds for f in part],
                       "prompt_version": PROMPT_VERSION, "model": args.model, "image_detail": provider.detail,
                       "prediction": res.parsed, "usage": res.usage.to_json(), "cost_usd": cost.total_cost_usd,
                       "latency_s": round(time.monotonic() - t0, 2), "attempts": stats.attempts, "request_id": res.request_id}
                write_json_atomic(raw_path, rec)
            chunks.append({**rec["prediction"], "chunk": rec["chunk"]})
            u = rec["usage"]
            usage["requests"] += 1
            for key, src in (("input_tokens", "input_tokens_total"), ("cached_input_tokens", "cached_input_tokens"),
                             ("output_tokens", "output_tokens_total"), ("reasoning_tokens", "reasoning_tokens")):
                usage[key] += u.get(src) or 0
            usage["cost_usd"] += rec["cost_usd"] or 0
            usage["latency_s"] += rec["latency_s"]
        brands = merge(chunks)
        unidentified = [m | {"chunk": c["chunk"]} for c in chunks for m in c["unidentified_marks"]]
        for i, b in enumerate(brands):
            name = f"{vid}__{i:02d}_{norm(b['brand'])[:20]}_{b['category']}.jpg"
            crop(fs, b["best_frame_seconds"], b["box_in_best_frame"], OUT / "crops" / name)
            b["crop"] = f"crops/{name}"
            rows.append({"video_id": vid, "brand": b["brand"], "category": b["category"], "item": b["item"],
                         "mark_type": b["mark_type"], "mark_description": b["mark_description"],
                         "confidence": b["confidence"], "best_frame_seconds": b["best_frame_seconds"],
                         "n_frames_seen": len(b["frame_timestamps_seconds"]), "crop": b["crop"]})
        usage["cost_usd"] = round(usage["cost_usd"], 6)
        usage["latency_s"] = round(usage["latency_s"], 1)
        summary[vid] = {"duration_seconds": v["duration_seconds"], "frames_sent": len(fs.frames), "usage": usage,
                        "brands": brands, "unidentified_marks": unidentified}
        print(f"  {vid}: {len(brands)} brands, {len(unidentified)} unidentified marks, "
              f"${usage['cost_usd']:.4f}, {usage['latency_s']:.0f}s - "
              + ", ".join(f"{b['brand']} ({b['category']}, {b['confidence']})" for b in brands))
    write_json_atomic(OUT / "brands_per_video.json", {"model": args.model, "prompt_version": PROMPT_VERSION,
                                                      "sampling": SAMPLING.__dict__, "chunk_frames": CHUNK,
                                                      "image_detail": "high", "videos": summary})
    with open(OUT / "brands.csv", "w", newline="", encoding="utf8") as f:
        wtr = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["video_id"])
        wtr.writeheader()
        wtr.writerows(rows)
    tot = sum(s["usage"]["cost_usd"] for s in summary.values())
    dur = sum(s["duration_seconds"] for s in summary.values())
    print(f"total ${tot:.4f} for {dur:.0f} s of video; results in {OUT.relative_to(PROJECT_ROOT)}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
