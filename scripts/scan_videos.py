#!/usr/bin/env python3
"""Discover videos, write ground_truth/manifest.json and create empty annotation templates (never overwrites)."""

from __future__ import annotations

import argparse

import _bootstrap  # noqa: F401
from bball_bench.annotation.core import write_templates
from bball_bench.config import ANNOTATIONS_DIR, MANIFEST_PATH, PROJECT_ROOT
from bball_bench.jsonio import write_json_atomic
from bball_bench.logging_setup import setup_logging
from bball_bench.video.discovery import build_manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-templates", action="store_true", help="only write the manifest")
    args = ap.parse_args()
    setup_logging()
    manifest = build_manifest(PROJECT_ROOT)
    write_json_atomic(MANIFEST_PATH, manifest)
    print(f"Manifest: {MANIFEST_PATH.relative_to(PROJECT_ROOT)} - {manifest['video_count']} videos "
          f"({manifest['unique_video_count']} unique), total {manifest['total_duration_seconds']:.1f} s")
    for v in manifest["videos"]:
        dup = f"  DUPLICATE of {v['duplicate_of']}" if v["duplicate_of"] else ""
        print(f"  {v['video_id']}: {v['duration_seconds']} s, {v['fps']} fps, {v['width']}x{v['height']}, "
              f"{v['total_frames']} frames, {v['file_size_bytes'] / 1e6:.1f} MB{dup}")
    if not args.no_templates:
        created, skipped = write_templates(manifest, ANNOTATIONS_DIR)
        print(f"Annotation templates: {len(created)} created, {len(skipped)} left untouched (existing/duplicate)")


if __name__ == "__main__":
    main()
