#!/usr/bin/env python3
"""Mark an annotation as human-verified (only after you have reviewed every shot in the video yourself).

Refuses if validation fails. Use --unverify to send a file back to in_review.
"""

from __future__ import annotations

import argparse
import sys

import _bootstrap  # noqa: F401
from bball_bench.annotation.core import mark_verified
from bball_bench.config import ANNOTATIONS_DIR, MANIFEST_PATH
from bball_bench.jsonio import read_json, write_json_atomic


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("video_id")
    ap.add_argument("--by", required=True, help="name of the human reviewer")
    ap.add_argument("--yes", action="store_true", help="skip the interactive confirmation")
    ap.add_argument("--unverify", action="store_true")
    args = ap.parse_args()
    path = ANNOTATIONS_DIR / f"{args.video_id}.json"
    if not path.exists():
        print(f"no annotation file {path}")
        return 2
    if args.unverify:
        ann = read_json(path)
        ann.update(annotation_status="in_review", verified_by=None, verified_at=None)
        write_json_atomic(path, ann)
        print(f"{args.video_id}: set back to in_review")
        return 0
    ann = read_json(path)
    print(f"{args.video_id}: {len(ann['shots'])} shots, annotator={ann['annotator']!r}, status={ann['annotation_status']}")
    if not args.yes:
        reply = input("Confirm you personally reviewed every shot against the video (type the video_id): ").strip()
        if reply != args.video_id:
            print("not confirmed; nothing changed")
            return 1
    manifest = {v["video_id"]: v for v in read_json(MANIFEST_PATH)["videos"]}
    res = mark_verified(path, args.by, manifest_entry=manifest.get(args.video_id))
    if not res.ok:
        print("validation failed; file NOT marked verified:")
        for e in res.errors:
            print(f"  error: {e}")
        return 1
    print(f"{args.video_id}: verified by {args.by}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
