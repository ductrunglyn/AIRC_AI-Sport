#!/usr/bin/env python3
"""Real-time demo page: pick or upload a video, choose the challenge type and rules, watch the results play along.

The page waits ("uploading / processing") while the service works ahead of playback, then plays the video from 0
with a live panel: points per person going up at each made shot or touch, the 0-100 score, rule verdicts and the
four modules. Paid API calls for shooting videos and the modules (about $0.02-0.06 per video); answers are cached,
so replaying the same video is free. Listens on 127.0.0.1 only (VS Code forwards the port).

  python scripts/agonup_demo.py              # http://localhost:8791/
  python scripts/agonup_demo.py --public     # for a tunnel: prints a link with an access key (<url>/k/<key>)

--public (put a tunnel in front, e.g. `cloudflared tunnel --url http://127.0.0.1:8791`): every request needs the
access key (AGONUP_DEMO_KEY in .env, or a new random one each start), at most 2 jobs at a time, videos up to 180 s,
uploads up to 95 MB (Cloudflare's free limit is 100 MB). Only the client's own videos (videos/Data/) and uploads are
offered: the 13 research videos stay local unless --public-all-videos is given.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

import _bootstrap  # noqa: F401

from bball_bench.agonup.analyzer import AnalyzerConfig, ModuleAnalyzer
from bball_bench.agonup.demo_server import PublicLimits, serve
from bball_bench.agonup.evalset import short_id
from bball_bench.agonup.realtime import Runner
from bball_bench.config import MANIFEST_PATH, PROJECT_ROOT, load_env
from bball_bench.jsonio import read_json
from bball_bench.logging_setup import setup_logging


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--no-modules", action="store_true", help="skip the four modules (no API call for them)")
    ap.add_argument("--public", action="store_true", help="serve through a tunnel: access key + limits")
    ap.add_argument("--public-all-videos", action="store_true", help="with --public, also offer the 13 research videos")
    args = ap.parse_args()
    setup_logging("WARNING")

    titles = {}
    if MANIFEST_PATH.exists():
        for v in read_json(MANIFEST_PATH)["videos"]:
            stem, src = Path(v["relative_path"]).stem, Path(v["source_filename"]).stem
            short = short_id(v["video_id"])
            titles[stem] = short if src.lower() == stem.lower() else f"{short} · {src[:42]}"
    dirs = [PROJECT_ROOT / "videos" / "Data"]
    if not args.public or args.public_all_videos:
        dirs.insert(0, PROJECT_ROOT / "videos")
    public = None
    if args.public:
        load_env()
        key = os.environ.get("AGONUP_DEMO_KEY") or secrets.token_urlsafe(18)
        public = PublicLimits(token=key, max_upload=95_000_000)
    runner = Runner(module_analyzer=None if args.no_modules else ModuleAnalyzer(AnalyzerConfig(workers=4)))
    httpd = serve(PROJECT_ROOT / "scripts" / "agonup_demo.html", dirs, PROJECT_ROOT / "demo_uploads", runner,
                  args.port, public=public, titles=titles)
    if public:
        print(f"Chế độ public. Link: <địa chỉ tunnel>/k/{public.token}\n"
              f"Trên máy này: http://localhost:{args.port}/k/{public.token}   (Ctrl+C để dừng)", flush=True)
    else:
        print(f"Mở http://localhost:{args.port}/   (Ctrl+C để dừng)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
