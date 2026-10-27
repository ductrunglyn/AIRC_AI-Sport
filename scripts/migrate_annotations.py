#!/usr/bin/env python3
"""Migrate annotation files from schema 1.0.0 to 1.1.0 (adds the video-level `sport`).

Verified 1.0.0 files contain human-annotated basketball shots, so they get sport="basketball"; every other file gets
sport="unknown" for the annotator to set. Shot labels are not changed. Idempotent; prints what it did.
"""

from __future__ import annotations

import _bootstrap  # noqa: F401
from bball_bench.annotation.core import SCHEMA_VERSION, migrate_annotation, validate_annotation
from bball_bench.config import ANNOTATIONS_DIR
from bball_bench.jsonio import read_json, write_json_atomic


def main() -> int:
    paths = sorted(ANNOTATIONS_DIR.glob("*.json")) + sorted((ANNOTATIONS_DIR / ".autosave").glob("*.json"))
    errors = 0
    for path in paths:
        ann, sport = migrate_annotation(read_json(path))
        if sport is None:
            print(f"{path.name}: already {SCHEMA_VERSION}")
            continue
        res = validate_annotation(ann)
        if not res.ok:
            errors += 1
            print(f"{path.name}: NOT migrated, would be invalid: {res.errors[:2]}")
            continue
        write_json_atomic(path, ann)
        print(f"{path.relative_to(ANNOTATIONS_DIR)}: -> {SCHEMA_VERSION}, sport={sport} (status={ann['annotation_status']})")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
