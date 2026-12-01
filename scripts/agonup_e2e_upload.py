#!/usr/bin/env python3
"""End-to-end simulation of the mobile app against the AgonUp backoffice API, then the AI analysis.

For each video, one app user does exactly what the app does:

1. GET  /upload/url?kind=video          -> storage key + pre-signed PUT URL (S3) for this user
2. PUT  <uploadUrl>                      -> the video goes straight to the media bucket, not through the API
3. POST /items/join  {item: {idItemChallange, videoUrl: key}}
   The backoffice answers `video_not_usable` until its media job has probed the file and made the thumbnail, so
   the app retries (here every --poll seconds).
4. The accepted submission queues one `ai_analyses` row per enabled module; this script then watches those rows
   (MySQL, read-only) until the AI worker has finished them.

Users come from --tokens (JSON list of {"token": ...}; one user per video, because a user can enter a challenge
once) or from --email/--password (one video only). Uploads run --concurrency at a time. The timeline of every
upload is written to --out as JSON and summarised on screen.

  python scripts/agonup_e2e_upload.py --api http://127.0.0.1:8010 --tokens tokens.json --challenge 1 \
      --db-host 172.22.0.2 --db-name agonup_e2e --concurrency 4 videos/Data/a.mp4 videos/Data/b.mp4
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymysql
import requests

FINAL = {"completed", "failed", "not_analyzable"}
_print_lock = threading.Lock()


def say(*a) -> None:
    with _print_lock:
        print(*a, flush=True)


class Db:
    def __init__(self, args):
        self.kw = dict(host=args.db_host, port=args.db_port, user=args.db_user, password=args.db_password,
                       database=args.db_name, autocommit=True, cursorclass=pymysql.cursors.DictCursor)

    def query(self, sql: str, params=()):
        conn = pymysql.connect(**self.kw)
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall()
        finally:
            conn.close()


def run_one(i: int, video: Path, token: str, args, db: Db) -> dict:
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {token}"
    rec: dict = {"n": i, "video": video.name, "bytes": video.stat().st_size}
    t0 = time.monotonic()
    lap = lambda: round(time.monotonic() - t0, 2)  # noqa: E731

    r = s.get(f"{args.api}/upload/url", params={"kind": "video"}, timeout=30)
    r.raise_for_status()
    up = r.json()
    rec["key"] = up["key"]
    rec["t_upload_url"] = lap()

    # The API returns the signed headers as the AWS SDK gives them: {name: [value]}, Host included. An HTTP client
    # sets Host itself, so it is dropped and list values are joined.
    rec["upload_headers_raw"] = up.get("headers")
    headers = {k: ", ".join(v) if isinstance(v, list) else str(v) for k, v in (up.get("headers") or {}).items()
               if k.lower() != "host"}
    with video.open("rb") as f:
        r = requests.put(up["uploadUrl"], data=f, headers=headers, timeout=600)
    rec["upload_status"] = r.status_code
    rec["t_uploaded"] = lap()
    if r.status_code not in (200, 201, 204):
        rec["error"] = f"upload failed: HTTP {r.status_code} {r.text[:200]}"
        return rec

    body = {"item": {"idItemChallange": args.challenge, "videoUrl": up["key"]}}
    tries = 0
    while True:
        tries += 1
        r = s.post(f"{args.api}/items/join", json=body, timeout=60)
        js = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code == 200 and js.get("success"):
            rec["submission_id"] = js.get("item", {}).get("idItem") or js.get("item", {}).get("id")
            break
        reason = js.get("reason")
        if reason != "video_not_usable" or lap() > args.timeout:
            rec["error"] = f"join rejected: HTTP {r.status_code} {reason or ''} {js.get('message', r.text[:200])}"
            rec["join_tries"] = tries
            return rec
        time.sleep(args.poll)
    rec["join_tries"] = tries
    rec["t_accepted"] = lap()

    media = db.query("SELECT id, upload_state, duration_ms FROM media_assets "
                     "WHERE storage_key_hash = UNHEX(SHA2(%s, 256))", (up["key"],))
    rec["media_id"] = media[0]["id"] if media else None
    say(f"[{i}] {video.name[:40]}: uploaded {rec['t_uploaded']} s, accepted {rec['t_accepted']} s "
        f"({tries} join calls), media {rec['media_id']}")
    while True:
        rows = db.query("SELECT mo.module_code, a.analysis_state, a.model_version, a.last_error, a.attributes_json "
                        "FROM ai_analyses a JOIN ai_modules mo ON mo.id = a.ai_module_id "
                        "WHERE a.media_asset_id = %s ORDER BY mo.module_code", (rec["media_id"],))
        if rows and all(r["analysis_state"] in FINAL for r in rows):
            break
        if lap() > args.timeout:
            rec["error"] = "AI analysis did not finish in time: " + ", ".join(
                f"{r['module_code']}={r['analysis_state']}" for r in rows)
            return rec
        time.sleep(args.poll)
    rec["t_ai_done"] = lap()
    rec["modules"] = {r["module_code"]: {"state": r["analysis_state"], "error": r["last_error"],
                                         "attributes": json.loads(r["attributes_json"]) if r["attributes_json"] else None}
                      for r in rows}
    say(f"[{i}] {video.name[:40]}: AI done {rec['t_ai_done']} s -> "
        + ", ".join(f"{k}={v['state']}" for k, v in rec["modules"].items()))
    return rec


def summary(recs: list[dict], wall: float) -> dict:
    ok = [r for r in recs if "t_ai_done" in r]
    out = {"videos": len(recs), "completed_end_to_end": len(ok), "errors": [r["error"] for r in recs if "error" in r],
           "wall_seconds": round(wall, 1)}
    for k in ("t_uploaded", "t_accepted", "t_ai_done"):
        v = [r[k] for r in ok]
        if v:
            out[k] = {"median": round(statistics.median(v), 1), "max": round(max(v), 1)}
    if ok:
        out["videos_per_hour_at_this_concurrency"] = round(len(ok) / wall * 3600)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("videos", nargs="+", type=Path)
    ap.add_argument("--api", default="http://127.0.0.1:8010")
    ap.add_argument("--tokens", type=Path, help="JSON list of {token}; one user per video")
    ap.add_argument("--user-offset", type=int, default=0, help="skip this many users of --tokens (already used)")
    ap.add_argument("--email")
    ap.add_argument("--password", default=os.environ.get("AGONUP_E2E_PASSWORD"))
    ap.add_argument("--challenge", type=int, required=True, help="challenge id to join")
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--poll", type=float, default=2.0, help="seconds between join retries and DB checks")
    ap.add_argument("--timeout", type=float, default=900.0, help="give up on one video after this many seconds")
    ap.add_argument("--db-host", default="127.0.0.1")
    ap.add_argument("--db-port", type=int, default=3306)
    ap.add_argument("--db-user", default="root")
    ap.add_argument("--db-password", default=os.environ.get("AGONUP_E2E_DB_PASSWORD", ""))
    ap.add_argument("--db-name", required=True)
    ap.add_argument("--out", type=Path, default=Path("agonup_results/e2e_upload.json"))
    args = ap.parse_args()

    if args.tokens:
        tokens = [t["token"] for t in json.loads(args.tokens.read_text())][args.user_offset:]
    elif args.email:
        r = requests.post(f"{args.api}/user/login", json={"email": args.email, "pass": args.password}, timeout=30)
        tokens = [r.json()["token"]] if r.ok else []
        if not tokens:
            print(f"login failed: {r.status_code} {r.text[:200]}", file=sys.stderr)
            return 1
    else:
        ap.error("give --tokens or --email")
    if len(tokens) < len(args.videos):
        ap.error(f"{len(args.videos)} videos need {len(args.videos)} users, got {len(tokens)}")

    db = Db(args)
    t0 = time.monotonic()
    with ThreadPoolExecutor(args.concurrency) as pool:
        futs = [pool.submit(run_one, i, v, tokens[i], args, db) for i, v in enumerate(args.videos)]
        recs = []
        for f in futs:
            try:
                recs.append(f.result())
            except Exception as e:  # report and keep the others
                recs.append({"error": f"{type(e).__name__}: {e}"})
    summ = summary(recs, time.monotonic() - t0)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summ, "uploads": recs}, indent=2, ensure_ascii=False))
    print(json.dumps(summ, indent=2))
    return 0 if not summ["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
