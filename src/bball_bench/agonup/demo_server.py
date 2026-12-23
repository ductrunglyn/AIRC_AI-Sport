"""Local web server for the real-time demo page (stdlib only).

Routes:
    GET  /                          the page (scripts/agonup_demo.html)
    GET  /api/videos                videos offered (project videos/ and demo_uploads/)
    POST /api/upload?name=x.mp4     upload a video (raw body, video/* content type), saved to demo_uploads/
    POST /api/jobs                  start an analysis job {video, challenge_type, rules, parallel}
    GET  /api/jobs/<id>/events?after=N   long-poll: events after N (waits up to 15 s)
    GET  /video/<id>                the video, with HTTP Range support

Listens on 127.0.0.1 only and answers only Host: localhost, like the labelling server. POST requests need a
non-simple content type, so other websites cannot start paid jobs through the browser.

Public mode (token set, for a tunnel such as cloudflared): any Host is accepted but every request needs the access
key, given once as /?key=... (it is then kept in an HttpOnly cookie); at most max_running jobs run at once, videos
longer than max_job_seconds are refused and uploads are capped, so a leaked link cannot run up a large API bill.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
import uuid
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from ..config import VIDEO_EXTENSIONS
from ..juggling.label_server import ALLOWED_HOSTS, CHUNK, parse_range
from ..video.discovery import probe_video
from .evalset import short_id
from .performance import TEMPLATES, Rule
from .realtime import Job, Runner

MAX_UPLOAD = 300_000_000
COOKIE = "agonup_demo_key"
NEED_KEY_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark">
<title>AgonUp demo</title>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#090a09;color:#f7f5ed;
font:16px/1.5 -apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;padding:16px;box-sizing:border-box">
<form action="/" method="get" style="max-width:420px;width:100%;background:#12130f;border:1px solid #303027;
border-radius:13px;padding:24px">
<div style="font-size:26px;font-weight:800;letter-spacing:-1.4px">Agon<span style="color:#e8bc43">Up</span></div>
<p style="color:#abae9d">{note}This demo needs an access key. Open the full link you were sent, or enter the key
here. Some chat apps cut the key off a shared link.</p>
<input name="key" autocomplete="off" placeholder="Access key" aria-label="Access key" required
style="width:100%;box-sizing:border-box;min-height:44px;padding:0 12px;border-radius:13px;border:1px solid #303027;
background:#0d0f0c;color:#f7f5ed;font:inherit">
<button style="margin-top:12px;min-height:44px;padding:0 24px;border-radius:999px;border:1px solid #e9cf7966;
background:#3b3320;color:#f9e7ae;font:inherit;font-weight:600;cursor:pointer">Open the demo</button>
</form></body></html>"""


@dataclass(frozen=True)
class PublicLimits:
    """Only used when the server is reachable from outside (token set)."""
    token: str
    max_running: int = 2
    max_job_seconds: float = 180.0
    max_upload: int = 150_000_000
    max_uploads: int = 40
ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
CHALLENGE_TYPES = {"basketball_shooting", "football_shooting", "football_juggling", "other"}


class Catalog:
    def __init__(self, dirs: list[Path], titles: dict[str, str] | None = None):
        self.dirs = dirs
        self.titles = titles or {}
        self._meta: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()

    def scan(self) -> list[dict[str, Any]]:
        out = []
        with self.lock:
            for d in self.dirs:
                if not d.is_dir():
                    continue
                for p in sorted(d.iterdir()):
                    if p.suffix.lower() not in VIDEO_EXTENSIONS or not ID_RE.match(p.stem):
                        continue
                    if p.stem not in self._meta:
                        m = probe_video(p)
                        if not m.get("readable"):
                            continue
                        uploaded = d.name == "demo_uploads"
                        self._meta[p.stem] = {"id": p.stem, "file": p.name, "path": p,
                                              "label": self.titles.get(p.stem) or (p.stem if uploaded else short_id(p.stem)),
                                              "duration_seconds": m["duration_seconds"], "uploaded": uploaded}
                    out.append(self._meta[p.stem])
        return out

    def get(self, vid: str) -> dict[str, Any] | None:
        if not ID_RE.match(vid):
            return None
        for v in self.scan():
            if v["id"] == vid:
                return v
        return None


def parse_rules(raw: Any) -> list[Rule]:
    rules = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict) or r.get("rule") not in TEMPLATES:
            continue
        params = {k: v for k, v in (r.get("params") or {}).items()
                  if isinstance(k, str) and (isinstance(v, (int, float)) and not isinstance(v, bool)
                                             or (isinstance(v, list) and all(isinstance(x, str) for x in v)))}
        rules.append(Rule(r["rule"], params, str(r.get("text", ""))[:200]))
    return rules[:12]


def make_handler(page: Path, catalog: Catalog, uploads: Path, runner: Runner, jobs: dict[str, Job],
                 public: PublicLimits | None = None):
    max_upload = public.max_upload if public else MAX_UPLOAD

    class Handler(BaseHTTPRequestHandler):
        server_version = "AgonUpDemo/1.0"

        def log_message(self, fmt: str, *args: Any) -> None:
            if not (self.path.startswith("/video/") or "/events" in self.path):
                super().log_message(fmt, *args)

        def _host_name(self) -> str:
            host = (self.headers.get("Host") or "").strip().lower()
            return host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"

        def _host_ok(self) -> bool:
            # public mode: the access key below stands in for the Host check (a DNS-rebinding page has no key)
            return public is not None or self._host_name() in ALLOWED_HOSTS

        def _key_ok(self) -> bool:
            if public is None:
                return True
            try:
                c = SimpleCookie(self.headers.get("Cookie") or "")
            except CookieError:
                return False
            got = c[COOKIE].value if COOKIE in c else ""
            return hmac.compare_digest(got.encode(), public.token.encode())

        def _guard(self) -> bool:
            """Host and access-key checks shared by GET and POST. Sends the error itself and returns False."""
            if not self._host_ok():
                self.send_error(HTTPStatus.FORBIDDEN, "only localhost")
                return False
            if not self._key_ok():
                self._need_key()
                return False
            return True

        def _need_key(self, wrong: bool = False) -> None:
            """401 page with a key field: chat apps (Zalo...) often drop the query string of a shared link."""
            if not self.path.startswith(("/api/", "/video/")) and self.command == "GET":
                note = "That key is not right. " if wrong else ""
                raw = NEED_KEY_PAGE.replace("{note}", note).encode()
                ctype = "text/html; charset=utf-8"
            else:
                raw, ctype = json.dumps({"error": "access key needed"}).encode(), "application/json"
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def _login(self, url: Any) -> bool:
            """/k/<token> or /?key=<token>: store the key in a cookie and redirect to / so the key leaves the address
            bar. The path form survives chat apps that rewrite the query string of a shared link."""
            if public is None:
                return False
            if url.path.startswith("/k/"):
                key = unquote(url.path[3:]).strip("/")
            elif url.path in ("/", "/index.html"):
                key = parse_qs(url.query).get("key", [""])[0].strip()
            else:
                return False
            if not key:
                return False
            if not hmac.compare_digest(key.encode(), public.token.encode()):
                self._need_key(wrong=True)
                return True
            secure = "" if self._host_name() in ALLOWED_HOSTS else "; Secure"
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Set-Cookie", f"{COOKIE}={public.token}; Path=/; HttpOnly; SameSite=Lax; "
                                           f"Max-Age=604800{secure}")
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            return True

        def _json(self, status: int, body: Any) -> None:
            raw = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            if self._host_ok() and self._login(url):
                return
            if not self._guard():
                return
            path = url.path
            if path in ("/", "/index.html"):
                raw = page.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(raw)
            elif path == "/api/videos":
                self._json(HTTPStatus.OK, {"videos": [{k: v[k] for k in ("id", "label", "duration_seconds", "uploaded")}
                                                      for v in catalog.scan()]})
            elif m := re.fullmatch(r"/api/jobs/([0-9a-f]{12})/events", path):
                job = jobs.get(m.group(1))
                if job is None:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "no such job"})
                    return
                try:
                    after = max(0, int(parse_qs(url.query).get("after", ["0"])[0]))
                except ValueError:
                    after = 0
                events = job.wait(after)
                self._json(HTTPStatus.OK, {"events": events, "done": job.done})
            elif path.startswith("/video/"):
                v = catalog.get(unquote(path[len("/video/"):]))
                if v is None:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                self._send_video(v["path"])
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            if not self._guard():
                return
            url = urlparse(self.path)
            ctype = (self.headers.get("Content-Type") or "").lower()
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if url.path == "/api/upload":
                if not ctype.startswith("video/"):
                    self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "a video file is needed"})
                    return
                if not 0 < length <= max_upload:
                    self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                               {"error": f"the file is empty or larger than {max_upload // 1_000_000} MB"})
                    return
                if public and uploads.is_dir() and sum(1 for _ in uploads.iterdir()) >= public.max_uploads:
                    self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "the demo has reached its upload limit"})
                    return
                name = (parse_qs(url.query).get("name", ["video.mp4"])[0])
                ext = Path(name).suffix.lower()
                if ext not in VIDEO_EXTENSIONS:
                    self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "only mp4, mov, mkv, avi or webm files"})
                    return
                uploads.mkdir(parents=True, exist_ok=True)
                h = hashlib.sha256()
                tmp = uploads / f".upload-{uuid.uuid4().hex}"
                left = length
                with open(tmp, "wb") as fh:
                    while left > 0:
                        buf = self.rfile.read(min(CHUNK, left))
                        if not buf:
                            break
                        h.update(buf)
                        fh.write(buf)
                        left -= len(buf)
                if left:
                    tmp.unlink(missing_ok=True)
                    self._json(HTTPStatus.BAD_REQUEST, {"error": "the upload was interrupted"})
                    return
                stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(name).stem)[:40].strip("_") or "video"
                dest = uploads / f"{stem}_{h.hexdigest()[:8]}{ext}"
                tmp.replace(dest)
                meta = probe_video(dest)
                if not meta.get("readable") or not meta.get("fps"):
                    dest.unlink(missing_ok=True)
                    self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "the video file could not be read"})
                    return
                self._json(HTTPStatus.OK, {"id": dest.stem, "duration_seconds": meta["duration_seconds"]})
            elif url.path == "/api/jobs":
                if not ctype.startswith("application/json") or not 0 < length <= 100_000:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": "JSON body needed"})
                    return
                try:
                    body = json.loads(self.rfile.read(length))
                except ValueError:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": "the JSON could not be read"})
                    return
                v = catalog.get(str(body.get("video", "")))
                kind = body.get("challenge_type")
                if v is None or kind not in CHALLENGE_TYPES:
                    self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "unknown video or challenge type"})
                    return
                if public and (v["duration_seconds"] or 0) > public.max_job_seconds:
                    self._json(HTTPStatus.UNPROCESSABLE_ENTITY,
                               {"error": f"the demo accepts videos up to {public.max_job_seconds:.0f} seconds"})
                    return
                if public and sum(not j.done for j in list(jobs.values())) >= public.max_running:
                    self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "the server is busy with other videos, try again in a few minutes"})
                    return
                parallel = body.get("parallel", 8)
                parallel = parallel if isinstance(parallel, int) and 1 <= parallel <= 12 else 8
                job = Job(uuid.uuid4().hex[:12], v["path"], kind, parse_rules(body.get("rules")), parallel=parallel)
                jobs[job.id] = job
                runner.start(job)
                self._json(HTTPStatus.OK, {"id": job.id})
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def _send_video(self, path: Path) -> None:
            size = path.stat().st_size
            try:
                rng = parse_range(self.headers.get("Range"), size)
            except ValueError:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, end = rng if rng else (0, size - 1)
            self.send_response(HTTPStatus.PARTIAL_CONTENT if rng else HTTPStatus.OK)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if rng:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            try:
                with open(path, "rb") as fh:
                    fh.seek(start)
                    left = end - start + 1
                    while left > 0:
                        buf = fh.read(min(CHUNK, left))
                        if not buf:
                            break
                        self.wfile.write(buf)
                        left -= len(buf)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


def serve(page: Path, video_dirs: list[Path], uploads: Path, runner: Runner, port: int,
          public: PublicLimits | None = None, titles: dict[str, str] | None = None) -> ThreadingHTTPServer:
    catalog = Catalog([*video_dirs, uploads], titles)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(page, catalog, uploads, runner, {}, public))
    httpd.daemon_threads = True
    return httpd
