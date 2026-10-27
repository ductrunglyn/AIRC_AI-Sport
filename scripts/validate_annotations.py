#!/usr/bin/env python3
"""Validate every annotation against the JSON schema and logical-consistency rules. Exit code 1 on errors."""

from __future__ import annotations

import argparse
import sys
from collections import Counter

import _bootstrap  # noqa: F401
from bball_bench.annotation.core import load_annotations, load_schema, validate_annotation
from bball_bench.config import ANNOTATIONS_DIR, MANIFEST_PATH
from bball_bench.jsonio import read_json


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quiet", action="store_true", help="hide warnings")
    args = ap.parse_args()
    schema = load_schema()
    manifest = {v["video_id"]: v for v in read_json(MANIFEST_PATH)["videos"]} if MANIFEST_PATH.exists() else {}
    anns = load_annotations(ANNOTATIONS_DIR)
    status = Counter()
    n_err = 0
    for vid, ann in anns.items():
        res = validate_annotation(ann, schema, manifest.get(vid))
        status[ann.get("annotation_status", "?")] += 1
        mark = "OK " if res.ok else "ERR"
        print(f"[{mark}] {vid} status={ann.get('annotation_status')} shots={len(ann.get('shots', []))}")
        for e in res.errors:
            print(f"      error: {e}")
        if not args.quiet:
            for w in res.warnings:
                print(f"      warning: {w}")
        n_err += len(res.errors)
    print(f"\n{len(anns)} files; status counts: {dict(status)}; errors: {n_err}")
    if status.get("verified", 0) == 0:
        print("NOTE: no verified annotations yet - the benchmark cannot report accuracy until a human verifies some.")
    return 1 if n_err else 0


if __name__ == "__main__":
    sys.exit(main())
