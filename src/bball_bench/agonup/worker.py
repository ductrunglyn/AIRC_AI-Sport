"""Queue worker for the client's `ai_analyses` table (MySQL 8.4, schema agonup-baseline.sql).

Same contract as the client's PHP worker (app/Domain/Ai/ProcessAnalyses.php), so both can run side by side:

- Claims `queued` rows with `FOR UPDATE SKIP LOCKED`, sets `processing` and increments `attempt_count`.
- On success writes `completed`, `attributes_json`, `confidence_json`, `model_version`, `analyzed_at`.
- A video that cannot be analyzed becomes `not_analyzable`. A provider error puts the row back to `queued` until
  MAX_ATTEMPTS, then `failed` (the backoffice retry button re-queues it).
- It never touches submissions, votes or rankings.

Differences, on purpose:
- All queued modules of one video are claimed together and answered from one analysis (one set of API calls).
- Rows of media that is still `pending` are not claimed (they would burn attempts); `failed` media is marked
  `not_analyzable`.
- Rows left in `processing` by a crashed worker are re-queued after `stale_after_seconds` (review finding T6).
- Every result is normalized and validated against the module schema before it is written (review finding T6).
- Writes are guarded with `analysis_state = 'processing'`, so a row re-queued meanwhile is not overwritten.

Video files: `S3MediaSource` downloads `media_assets.storage_key` from the backoffice's S3 media bucket to a
temporary file for one analysis (production). `MediaResolver` maps the key to a local file under one root folder
(or through an explicit mapping) and refuses paths outside that root (development).
"""

from __future__ import annotations

import json
import logging
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, ContextManager, Iterator, Protocol

from .modules import MODULES, validate

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3


class Analyzer(Protocol):
    def analyze(self, path: Path) -> dict[str, Any]: ...


class NotAnalyzable(Exception):
    """The video itself cannot be analyzed (missing, not a video, unreadable). Not retried."""


class MediaSource(Protocol):
    """Gives a local file for a storage key for the duration of the `with` block."""

    def open(self, storage_key: str) -> ContextManager[Path]: ...


@dataclass
class MediaResolver:
    root: Path
    mapping: dict[str, str] = field(default_factory=dict)

    def resolve(self, storage_key: str) -> Path:
        root = self.root.resolve()
        target = self.mapping.get(storage_key, storage_key)
        path = (root / target).resolve() if not Path(target).is_absolute() else Path(target).resolve()
        if root not in path.parents and path != root:
            raise NotAnalyzable("storage key points outside the media root")
        if not path.is_file():
            raise NotAnalyzable("video file not found")
        return path

    @contextmanager
    def open(self, storage_key: str) -> Iterator[Path]:
        yield self.resolve(storage_key)


@dataclass
class S3MediaSource:
    """Reads `media_assets.storage_key` from the backoffice's S3 media bucket (the `media` disk with MEDIA_DISK=s3).

    The object is downloaded to a temporary file for the duration of one analysis, then deleted. Credentials come
    from the standard AWS chain (instance/task role in production, AWS_ACCESS_KEY_ID/... locally); `endpoint_url`
    is only for S3-compatible test servers.
    """

    bucket: str
    region: str | None = None
    endpoint_url: str | None = None
    max_bytes: int = 600 * 1024 * 1024
    client: Any = None
    prefix: str = ""  # the media disk's `root` on S3, put before every storage key

    def __post_init__(self) -> None:
        if self.client is None:
            import boto3

            self.client = boto3.client("s3", region_name=self.region, endpoint_url=self.endpoint_url)

    @contextmanager
    def open(self, storage_key: str) -> Iterator[Path]:
        if not storage_key or storage_key.startswith("/") or ".." in storage_key.split("/"):
            raise NotAnalyzable("invalid storage key")
        from botocore.exceptions import ClientError

        object_key = self.prefix + storage_key
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=object_key)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                raise NotAnalyzable("video file not found") from e
            raise  # access or network problem: retried by the worker
        if head.get("ContentLength", 0) > self.max_bytes:
            raise NotAnalyzable(f"video file is larger than {self.max_bytes // (1024 * 1024)} MB")
        with tempfile.TemporaryDirectory(prefix="agonup-ai-") as tmp:
            path = Path(tmp) / ("video" + (Path(storage_key).suffix or ".mp4"))
            self.client.download_file(self.bucket, object_key, str(path))
            yield path


@dataclass(frozen=True)
class DbConfig:
    host: str
    port: int
    user: str
    password: str
    database: str

    @classmethod
    def from_env(cls) -> "DbConfig":
        import os

        from ..config import load_env

        load_env()
        missing = [k for k in ("AGONUP_DB_HOST", "AGONUP_DB_USER", "AGONUP_DB_NAME") if not os.environ.get(k)]
        if missing:
            raise RuntimeError("set " + ", ".join(missing) + " (and AGONUP_DB_PASSWORD, AGONUP_DB_PORT) in .env")
        return cls(os.environ["AGONUP_DB_HOST"], int(os.environ.get("AGONUP_DB_PORT") or 3306),
                   os.environ["AGONUP_DB_USER"], os.environ.get("AGONUP_DB_PASSWORD", ""), os.environ["AGONUP_DB_NAME"])

    def connect(self):
        import pymysql

        conn = pymysql.connect(host=self.host, port=self.port, user=self.user, password=self.password,
                               database=self.database, autocommit=False, charset="utf8mb4",
                               cursorclass=pymysql.cursors.DictCursor)
        with conn.cursor() as cur:
            cur.execute("SET time_zone = '+00:00'")  # the backoffice stores UTC
        conn.commit()
        return conn


@dataclass
class Claim:
    media_id: int
    storage_key: str
    media_kind: str
    upload_state: str
    rows: list[dict[str, Any]]  # id, module_code, attempt_count (after increment)


class Worker:
    def __init__(self, connect: Callable[[], Any], analyzer: Analyzer, resolver: MediaSource, *,
                 stale_after_seconds: int = 900, max_attempts: int = MAX_ATTEMPTS, retry_delay_seconds: float = 60):
        self.conn = connect()
        self.analyzer = analyzer
        self.resolver = resolver
        self.stale_after = stale_after_seconds
        self.max_attempts = max_attempts
        # A row that failed waits retry_delay * 2^(attempts-1) before it is claimed again, so a provider outage or
        # rate limit does not burn all attempts within a second (the PHP ProcessAnalyses loop re-claims at once).
        self.retry_delay = retry_delay_seconds

    # -- queue ------------------------------------------------------------------------------------------------------
    def recover_stale(self) -> int:
        """Re-queue rows stuck in `processing` (worker crashed); fail them once the attempts are used up."""
        with self.conn.cursor() as cur:
            n = cur.execute(
                "UPDATE ai_analyses SET analysis_state = IF(attempt_count >= %s, 'failed', 'queued'), "
                "last_error = 'The worker stopped while processing this video.', "
                "updated_at = updated_at "  # keep the old time: it has waited long enough, no retry delay
                "WHERE analysis_state = 'processing' AND updated_at < NOW(6) - INTERVAL %s SECOND",
                (self.max_attempts, self.stale_after))
        self.conn.commit()
        return n

    def claim(self) -> Claim | None:
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT a.id, a.media_asset_id FROM ai_analyses a JOIN media_assets m ON m.id = a.media_asset_id "
                "WHERE a.analysis_state = 'queued' AND m.upload_state IN ('usable', 'failed') "
                "AND (a.attempt_count = 0 OR a.updated_at <= NOW(6) - INTERVAL %s * POW(2, a.attempt_count - 1) SECOND) "
                "ORDER BY a.id LIMIT 1 FOR UPDATE OF a SKIP LOCKED", (self.retry_delay,))
            first = cur.fetchone()
            if first is None:
                self.conn.commit()
                return None
            cur.execute(
                "SELECT a.id, a.attempt_count, mo.module_code FROM ai_analyses a "
                "JOIN ai_modules mo ON mo.id = a.ai_module_id "
                "WHERE a.media_asset_id = %s AND a.analysis_state = 'queued' "
                "AND (a.attempt_count = 0 OR a.updated_at <= NOW(6) - INTERVAL %s * POW(2, a.attempt_count - 1) SECOND) "
                "ORDER BY a.id FOR UPDATE OF a SKIP LOCKED",
                (first["media_asset_id"], self.retry_delay))
            rows = cur.fetchall()
            ids = [r["id"] for r in rows]
            cur.execute(
                f"UPDATE ai_analyses SET analysis_state = 'processing', attempt_count = attempt_count + 1 "
                f"WHERE id IN ({','.join(['%s'] * len(ids))})", ids)
            cur.execute("SELECT storage_key, media_kind, upload_state FROM media_assets WHERE id = %s",
                        (first["media_asset_id"],))
            media = cur.fetchone()
        self.conn.commit()
        for r in rows:
            r["attempt_count"] += 1
        return Claim(first["media_asset_id"], media["storage_key"], media["media_kind"], media["upload_state"], rows)

    # -- processing -------------------------------------------------------------------------------------------------
    def process(self, claim: Claim) -> dict[str, int]:
        counts = {"completed": 0, "not_analyzable": 0, "queued": 0, "failed": 0}
        try:
            if claim.media_kind != "video" or claim.upload_state != "usable":
                raise NotAnalyzable(f"media is {claim.media_kind}/{claim.upload_state}, not a usable video")
            with self.resolver.open(claim.storage_key) as path:
                result = self.analyzer.analyze(path)
        except NotAnalyzable as e:
            for r in claim.rows:
                self._finish(r["id"], "not_analyzable", error=str(e))
                counts["not_analyzable"] += 1
            return counts
        except Exception as e:  # provider or internal error: retry until the attempt limit
            code = getattr(e, "code", None)
            if code in {"video_not_found", "unsupported_format", "file_too_large", "video_unreadable",
                        "video_too_short", "video_too_long"}:
                for r in claim.rows:
                    self._finish(r["id"], "not_analyzable", error=f"{code}: {e}")
                    counts["not_analyzable"] += 1
                return counts
            msg = f"{type(e).__name__}: {e}"[:1000]
            for r in claim.rows:
                state = "failed" if r["attempt_count"] >= self.max_attempts else "queued"
                self._finish(r["id"], state, error=msg)
                counts[state] += 1
            log.warning("media %s: %s", claim.media_id, msg)
            return counts

        modules = result.get("modules", {})
        for r in claim.rows:
            code = r["module_code"]
            m = modules.get(code)
            if code not in MODULES or m is None:
                self._finish(r["id"], "not_analyzable", error=f"module {code!r} is not supported by this worker")
                counts["not_analyzable"] += 1
                continue
            problems = validate(code, m["attributes"])
            if problems:  # normalize() should make this impossible; never store an invalid result
                self._finish(r["id"], "failed", error="invalid result: " + "; ".join(problems))
                counts["failed"] += 1
                continue
            self._finish(r["id"], "completed", attributes=m["attributes"], confidence=m["confidence"],
                         model_version=m["model_version"])
            counts["completed"] += 1
        return counts

    def _finish(self, row_id: int, state: str, *, error: str | None = None, attributes: dict | None = None,
                confidence: dict | None = None, model_version: str | None = None) -> None:
        with self.conn.cursor() as cur:
            if state == "completed":
                cur.execute(
                    "UPDATE ai_analyses SET analysis_state = 'completed', attributes_json = %s, confidence_json = %s, "
                    "model_version = %s, analyzed_at = NOW(6), last_error = NULL "
                    "WHERE id = %s AND analysis_state = 'processing'",
                    (json.dumps(attributes, ensure_ascii=False), json.dumps(confidence), (model_version or "")[:120],
                     row_id))
            else:
                cur.execute("UPDATE ai_analyses SET analysis_state = %s, last_error = %s "
                            "WHERE id = %s AND analysis_state = 'processing'", (state, error, row_id))
        self.conn.commit()

    # -- loop -------------------------------------------------------------------------------------------------------
    def run(self, *, limit: int | None = None, loop: bool = False, idle_seconds: float = 5.0,
            on_video: Callable[[Claim, dict[str, int]], None] | None = None) -> dict[str, int]:
        """Process videos until the queue is empty (or `limit` videos); with loop=True keep polling."""
        totals = {"videos": 0, "completed": 0, "not_analyzable": 0, "queued": 0, "failed": 0, "recovered": 0}
        last_recover = 0.0
        while limit is None or totals["videos"] < limit:
            if time.monotonic() - last_recover > 60:
                totals["recovered"] += self.recover_stale()
                last_recover = time.monotonic()
            claim = self.claim()
            if claim is None:
                if not loop:
                    break
                time.sleep(idle_seconds)
                continue
            counts = self.process(claim)
            totals["videos"] += 1
            for k, v in counts.items():
                totals[k] += v
            if on_video:
                on_video(claim, counts)
        return totals
