#!/usr/bin/env python3
"""Create a local demo database with the client's schema and queue our videos for the AI worker.

For local testing only (a MySQL you run yourself, e.g. in Docker); it refuses to touch an existing database unless
--recreate is given. The schema comes from the client repo (database/schema/agonup-baseline.sql), so the worker is
tested against the exact tables the backoffice uses. Only media_assets, ai_modules and ai_analyses get rows.

  python scripts/agonup_seed_demo_db.py --schema ../agonup-backoffice/database/schema/agonup-baseline.sql \
      --videos videos/v09044g40000c5m6nbrc77ud9rlcedv0.MP4 videos/v0f044gc0000ch0h30jc77u3rqs89t00.MP4
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import _bootstrap  # noqa: F401

from bball_bench.agonup.modules import MODULES
from bball_bench.agonup.worker import DbConfig
from bball_bench.video.discovery import probe_video


def split_sql(sql: str) -> list[str]:
    """Split a schema file into statements on ';' outside quotes (COMMENT strings contain ';')."""
    out, buf, quote, i = [], [], None, 0
    while i < len(sql):
        ch = sql[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and i + 1 < len(sql):
                buf.append(sql[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
        elif ch == "-" and sql.startswith("--", i):
            while i < len(sql) and sql[i] != "\n":
                i += 1
            continue
        elif ch == ";":
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    out.append("".join(buf).strip())
    return [s for s in out if s]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--schema", type=Path, required=True)
    ap.add_argument("--videos", type=Path, nargs="+", required=True)
    ap.add_argument("--recreate", action="store_true", help="drop the database first if it exists")
    args = ap.parse_args()

    import pymysql

    db = DbConfig.from_env()
    admin = pymysql.connect(host=db.host, port=db.port, user=db.user, password=db.password, autocommit=True)
    with admin.cursor() as cur:
        cur.execute("SHOW DATABASES LIKE %s", (db.database,))
        if cur.fetchone():
            if not args.recreate:
                print(f"database {db.database} exists; pass --recreate to drop it", file=sys.stderr)
                return 2
            cur.execute(f"DROP DATABASE `{db.database}`")
        cur.execute(f"CREATE DATABASE `{db.database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    conn = db.connect()
    with conn.cursor() as cur:
        for stmt in split_sql(args.schema.read_text(encoding="utf-8")):
            if stmt.split(None, 1)[0].upper() in ("USE", "CREATE") and stmt.upper().startswith(("USE", "CREATE DATABASE")):
                continue  # the schema file selects its own database; keep everything in the demo database
            cur.execute(stmt)
        cur.executemany("INSERT INTO ai_modules (module_code) VALUES (%s)", [(m,) for m in MODULES])
        for v in args.videos:
            meta = probe_video(v)
            cur.execute("INSERT INTO media_assets (storage_key, media_kind, mime_type, upload_state, byte_size, "
                        "duration_ms, width_px, height_px) VALUES (%s, 'video', 'video/mp4', 'usable', %s, %s, %s, %s)",
                        (v.name, v.stat().st_size, int(meta["duration_seconds"] * 1000), meta["width"], meta["height"]))
            cur.execute("INSERT INTO ai_analyses (media_asset_id, ai_module_id) SELECT %s, id FROM ai_modules",
                        (cur.lastrowid,))
    conn.commit()
    print(f"{db.database}: schema loaded, {len(args.videos)} videos queued for {len(MODULES)} modules")
    return 0


if __name__ == "__main__":
    sys.exit(main())
