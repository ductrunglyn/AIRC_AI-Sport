#!/usr/bin/env python3
"""Serve the juggling labelling page with the project videos, and save labels to ground_truth/juggling/.

Use this when the videos are on another machine (for example over VS Code Remote-SSH): the page then picks videos
from this server instead of your own disk, and "Lưu nhãn" writes the file here. Listens on 127.0.0.1 only.

  python scripts/juggle_label_server.py                 # the 4 soccer skill videos, http://localhost:8790/
  python scripts/juggle_label_server.py --port 8800
  python scripts/juggle_label_server.py --videos d44ar8 d4afq9
"""

from __future__ import annotations

import argparse
import sys

import _bootstrap  # noqa: F401

from bball_bench.config import ANNOTATIONS_DIR, GROUND_TRUTH_DIR, PROJECT_ROOT
from bball_bench.juggling.label_server import build_catalog, serve

PAGE = PROJECT_ROOT / "scripts" / "juggle_label.html"
VIDEOS = PROJECT_ROOT / "videos"
LABELS = GROUND_TRUTH_DIR / "juggling"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--videos", nargs="+", help="video ids or short codes (default: the soccer skill videos)")
    ap.add_argument("--all", action="store_true", help="offer all annotated videos")
    args = ap.parse_args()

    catalog = build_catalog(VIDEOS, ANNOTATIONS_DIR, only_skill=not args.all, video_ids=args.videos)
    if not catalog:
        print(f"No videos found in {VIDEOS} for this selection.", file=sys.stderr)
        return 2
    for e in catalog.values():
        flag = "" if e.expected_sha256 in (None, e.sha256) else "  (SHA-256 KHÁC nhãn cú ném!)"
        print(f"  {e.short}  {e.path.name}  {e.duration_seconds} s{flag}")

    httpd = serve(PAGE, catalog, LABELS, PROJECT_ROOT, args.port)
    print(f"Mở http://localhost:{args.port}/   (nhãn lưu vào {LABELS.relative_to(PROJECT_ROOT)}/, Ctrl+C để dừng)",
          flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
