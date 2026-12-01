#!/usr/bin/env python3
"""AgonUp AI worker: takes queued rows from the backoffice table `ai_analyses` and writes the four module results.

Database settings come from .env (never committed): AGONUP_DB_HOST, AGONUP_DB_PORT, AGONUP_DB_USER,
AGONUP_DB_PASSWORD, AGONUP_DB_NAME. API key: OPENAI_API_KEY. Videos are read by media_assets.storage_key either
from the backoffice's S3 media bucket (--s3-bucket; AWS credentials from the usual AWS chain) or from a local
folder (--media-root; --map gives an explicit {storage_key: path} JSON instead).

  python scripts/agonup_worker.py --s3-bucket agonup-media --loop  # production: S3, keep polling
  python scripts/agonup_worker.py --media-root videos              # local folder: empty the queue, then stop
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path

import _bootstrap  # noqa: F401

from bball_bench.agonup.analyzer import AnalyzerConfig, ModuleAnalyzer
from bball_bench.agonup.worker import DbConfig, MediaResolver, S3MediaSource, Worker
from bball_bench.logging_setup import setup_logging


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--s3-bucket", help="read videos from this S3 bucket (the backoffice media disk)")
    src.add_argument("--media-root", type=Path, help="read videos from this local folder")
    ap.add_argument("--s3-endpoint", help="S3-compatible endpoint URL (tests only; default AWS)")
    ap.add_argument("--s3-region", help="bucket region (default: AWS_DEFAULT_REGION)")
    ap.add_argument("--s3-prefix", default="", help="key prefix of the media disk on S3 (its `root`), if any")
    ap.add_argument("--map", type=Path, help="JSON object {storage_key: path relative to --media-root}")
    ap.add_argument("--loop", action="store_true", help="keep polling the queue")
    ap.add_argument("--limit", type=int, help="stop after this many videos")
    ap.add_argument("--workers", type=int, default=4, help="parallel API requests per video")
    ap.add_argument("--stale-after", type=int, default=900, help="seconds before a stuck 'processing' row is re-queued")
    args = ap.parse_args()
    setup_logging("WARNING")

    try:
        db = DbConfig.from_env()
    except RuntimeError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        return 2
    if args.s3_bucket:
        source = S3MediaSource(args.s3_bucket, region=args.s3_region, endpoint_url=args.s3_endpoint,
                               prefix=args.s3_prefix)
    else:
        source = MediaResolver(args.media_root, json.loads(args.map.read_text()) if args.map else {})
    worker = Worker(db.connect, ModuleAnalyzer(AnalyzerConfig(workers=args.workers)), source,
                    stale_after_seconds=args.stale_after)

    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)

    def on_video(claim, counts):
        done = ", ".join(f"{k} {v}" for k, v in counts.items() if v)
        print(f"media {claim.media_id} ({claim.storage_key}): {done}", flush=True)

    try:
        totals = worker.run(limit=args.limit, loop=args.loop, on_video=on_video)
    except KeyboardInterrupt:
        print("stopped")
        return 0
    print("total: " + ", ".join(f"{k} {v}" for k, v in totals.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
