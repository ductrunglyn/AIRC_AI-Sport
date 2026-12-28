"""Brand-recognition prompt (brand-v1), shared by scripts/brand_probe.py and the AgonUp service.

Unchanged from the benchmarked probe: on 13 videos, 75 of 80 reported brands were right when Claude
checked their pictures (brand_results/verification.csv; no person has checked them). Changing any text here needs a new PROMPT_VERSION.
"""

from __future__ import annotations

import re

PROMPT_VERSION = "brand-v1"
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
