"""Local web server for the juggling labelling page (stdlib only).

It serves ``scripts/juggle_label.html``, streams the project videos with HTTP Range support (so seeking works) and
saves labels straight to ``ground_truth/juggling/<video_id>.json``. A label that is replaced is first copied to
``ground_truth/juggling/history/``, which ``juggle_eval.py`` does not read.

Safety: the server listens on 127.0.0.1 only and answers only requests whose Host is localhost, because the videos are
for research use and must not be reachable from the network. Over VS Code Remote-SSH the port is forwarded to the
user's own machine. Labels are written only from what the person marked on the page; nothing here produces labels.
"""

from __future__ import annotations

import json
import math
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from ..jsonio import read_json, sha256_file, write_json_atomic

SCHEMA = "juggling-labels-1.0"
EVENT_TYPES = {"touch", "ground", "end"}
KINDS = {"juggling", "aerial_passing", "first_touch_control", "other"}
PERSON_RE = re.compile(r"^P[1-9]$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}
MAX_BODY = 2_000_000
CHUNK = 1 << 20


@dataclass(frozen=True)
class VideoEntry:
    video_id: str
    path: Path
    sha256: str
    expected_sha256: str | None
    fps: float | None
    duration_seconds: float | None
    sport: str | None
    context: str | None

    @property
    def short(self) -> str:
        # e.g. v24044gl0000d44ar8vog65ie7v4hucg -> d44ar8, the code used in the project notes
        return self.video_id[12:18] if len(self.video_id) >= 18 else self.video_id

    def public(self, labels_dir: Path) -> dict[str, Any]:
        label = labels_dir / f"{self.video_id}.json"
        info: dict[str, Any] = {
            "video_id": self.video_id,
            "short": self.short,
            "file": self.path.name,
            "sha256": self.sha256,
            "sha256_matches_annotation": self.expected_sha256 in (None, self.sha256),
            "fps": self.fps,
            "duration_seconds": self.duration_seconds,
            "sport": self.sport,
            "context": self.context,
            "has_label": label.exists(),
        }
        if label.exists():
            try:
                saved = read_json(label)
                info["label_saved_at"] = saved.get("saved_at") or saved.get("labeled_at")
                info["label_touches"] = sum(1 for e in saved.get("events", []) if e.get("type") == "touch")
            except (OSError, ValueError):
                info["label_unreadable"] = True
        return info


def build_catalog(videos_dir: Path, annotations_dir: Path, *, only_skill: bool = True,
                  video_ids: list[str] | None = None) -> dict[str, VideoEntry]:
    """Videos to offer, from the shot annotations (which carry fps, duration and the expected SHA-256)."""
    catalog: dict[str, VideoEntry] = {}
    for ann_path in sorted(annotations_dir.glob("*.json")):
        ann = read_json(ann_path)
        vid = ann.get("video_id") or ann_path.stem
        if video_ids:
            if not any(vid == v or vid[12:18] == v for v in video_ids):
                continue
        elif only_skill and not (ann.get("sport") == "soccer" and ann.get("context") == "skill_challenge"):
            continue
        name = ann.get("source_filename") or f"{vid}.MP4"
        path = videos_dir / name
        if not path.is_file():
            continue
        catalog[vid] = VideoEntry(
            video_id=vid, path=path, sha256=sha256_file(path), expected_sha256=ann.get("source_sha256"),
            fps=ann.get("fps"), duration_seconds=ann.get("duration_seconds"),
            sport=ann.get("sport"), context=ann.get("context"),
        )
    return catalog


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Byte range for a single-range ``Range`` header; None means the whole file. Raises ValueError if unsatisfiable."""
    if not header:
        return None
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", header)
    if not m or (m.group(1) == "" and m.group(2) == ""):
        raise ValueError("bad range")
    first, last = m.groups()
    if first == "":                      # suffix: the last N bytes
        n = int(last)
        if n == 0:
            raise ValueError("empty suffix")
        return max(0, size - n), size - 1
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        raise ValueError("unsatisfiable")
    return start, end


def validate_label(data: Any, entry: VideoEntry) -> list[str]:
    """Problems with a label sent by the page; an empty list means it can be saved."""
    if not isinstance(data, dict):
        return ["nhãn phải là một đối tượng JSON"]
    errs: list[str] = []
    if data.get("schema_version") != SCHEMA:
        errs.append(f"schema_version phải là {SCHEMA}")
    if data.get("video_id") != entry.video_id:
        errs.append("video_id không khớp video đang mở")
    if data.get("source_sha256") != entry.sha256:
        errs.append("SHA-256 không khớp file video trên máy chủ")
    annotator = data.get("annotator")
    if not isinstance(annotator, str) or not annotator.strip():
        errs.append("chưa nhập tên người gán")
    if data.get("challenge_kind") not in KINDS:
        errs.append("loại thử thách không hợp lệ")
    persons = data.get("persons", {})
    if not isinstance(persons, dict) or any(
            not PERSON_RE.match(str(k)) or not isinstance(v, str) or len(v) > 200 for k, v in persons.items()):
        errs.append("danh sách người không hợp lệ")
    notes = data.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 10_000:
        errs.append("ghi chú không hợp lệ")
    events = data.get("events")
    if not isinstance(events, list):
        return errs + ["thiếu danh sách mốc"]
    limit = (entry.duration_seconds or math.inf) + 1.0
    for i, e in enumerate(events, 1):
        if not isinstance(e, dict):
            errs.append(f"mốc {i}: không phải đối tượng")
            continue
        t = e.get("t")
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t) or not 0 <= t <= limit:
            errs.append(f"mốc {i}: thời điểm không hợp lệ")
        if e.get("type") not in EVENT_TYPES:
            errs.append(f"mốc {i}: loại không hợp lệ")
        elif e["type"] == "touch" and not PERSON_RE.match(str(e.get("person"))):
            errs.append(f"mốc {i}: lần chạm thiếu người")
        elif e["type"] != "touch" and e.get("person") is not None:
            errs.append(f"mốc {i}: chỉ lần chạm mới có người")
        if len(errs) > 20:
            errs.append("…")
            break
    return errs


def save_label(data: dict[str, Any], entry: VideoEntry, labels_dir: Path) -> Path:
    """Write the label atomically; the previous version, if any, is kept in history/."""
    out = labels_dir / f"{entry.video_id}.json"
    now = datetime.now(timezone.utc)
    if out.exists():
        hist = labels_dir / "history"
        hist.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out, hist / f"{entry.video_id}.{now.strftime('%Y%m%dT%H%M%S%fZ')}.json")
    record = dict(data)
    record["events"] = sorted(data["events"], key=lambda e: e["t"])
    record["source_filename"] = entry.path.name
    record["saved_at"] = now.isoformat(timespec="seconds")
    write_json_atomic(out, record)
    return out


def make_handler(page: Path, catalog: dict[str, VideoEntry], labels_dir: Path, project_root: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "JuggleLabel/1.0"

        def log_message(self, fmt: str, *args: Any) -> None:  # quieter: no per-chunk video lines
            if not self.path.startswith("/video/"):
                super().log_message(fmt, *args)

        # -- helpers -------------------------------------------------------------------------------------------
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
            return name in ALLOWED_HOSTS

        def _json(self, status: int, body: Any) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def _entry(self, prefix: str) -> VideoEntry | None:
            vid = unquote(urlparse(self.path).path[len(prefix):])
            return catalog.get(vid) if ID_RE.match(vid) else None

        # -- routes --------------------------------------------------------------------------------------------
        def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
            if not self._host_ok():
                self.send_error(HTTPStatus.FORBIDDEN, "only localhost")
                return
            path = urlparse(self.path).path
            if path in ("/", "/index.html", "/juggle_label.html"):
                raw = page.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(raw)
            elif path == "/api/videos":
                self._json(HTTPStatus.OK, {"videos": [e.public(labels_dir) for e in catalog.values()],
                                           "labels_dir": str(labels_dir.relative_to(project_root))})
            elif path.startswith("/api/labels/"):
                entry = self._entry("/api/labels/")
                if entry is None:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "không có video này"})
                    return
                label = labels_dir / f"{entry.video_id}.json"
                if not label.exists():
                    self._json(HTTPStatus.NOT_FOUND, {"error": "chưa có nhãn"})
                    return
                self._json(HTTPStatus.OK, read_json(label))
            elif path.startswith("/video/"):
                entry = self._entry("/video/")
                if entry is None:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                self._send_video(entry)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        do_HEAD = do_GET

        def do_PUT(self) -> None:  # noqa: N802
            if not self._host_ok():
                self.send_error(HTTPStatus.FORBIDDEN, "only localhost")
                return
            # A JSON PUT needs a CORS preflight, which this server never grants, so other sites cannot write here.
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "cần application/json"})
                return
            entry = self._entry("/api/labels/") if urlparse(self.path).path.startswith("/api/labels/") else None
            if entry is None:
                self._json(HTTPStatus.NOT_FOUND, {"error": "không có video này"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 < length <= MAX_BODY:
                self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "nội dung rỗng hoặc quá lớn"})
                return
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self._json(HTTPStatus.BAD_REQUEST, {"error": "JSON không đọc được"})
                return
            errs = validate_label(data, entry)
            if errs:
                self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "; ".join(errs)})
                return
            out = save_label(data, entry, labels_dir)
            touches = sum(1 for e in data["events"] if e["type"] == "touch")
            self.log_message("saved %s (%d touches)", out.name, touches)
            self._json(HTTPStatus.OK, {"ok": True, "path": str(out.relative_to(project_root)), "touches": touches,
                                       "events": len(data["events"])})

        def _send_video(self, entry: VideoEntry) -> None:
            size = entry.path.stat().st_size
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
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                with open(entry.path, "rb") as fh:
                    fh.seek(start)
                    left = end - start + 1
                    while left > 0:
                        buf = fh.read(min(CHUNK, left))
                        if not buf:
                            break
                        self.wfile.write(buf)
                        left -= len(buf)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the browser cancels range requests all the time while seeking

    return Handler


def serve(page: Path, catalog: dict[str, VideoEntry], labels_dir: Path, project_root: Path,
          port: int) -> ThreadingHTTPServer:
    labels_dir.mkdir(parents=True, exist_ok=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(page, catalog, labels_dir, project_root))
    httpd.daemon_threads = True
    return httpd
