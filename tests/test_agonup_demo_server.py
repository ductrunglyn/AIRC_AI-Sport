"""Demo server endpoints with a fake runner (no API, no detector)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from factories import make_video

from bball_bench.agonup.demo_server import serve


class FakeRunner:
    def start(self, job):
        def run():
            job.emit("start", video={"duration_seconds": 3.0})
            job.emit("frontier", seconds=3.0)
            job.emit("done", wall_seconds=0.0, required_buffer_seconds=0.0)
            with job.cond:
                job.done = True
                job.cond.notify_all()
        th = threading.Thread(target=run, daemon=True)
        th.start()
        return th


def test_upload_job_events_and_guards(tmp_path: Path):
    videos, uploads = tmp_path / "videos", tmp_path / "demo_uploads"
    videos.mkdir()
    make_video(videos / "clip.mp4")
    page = tmp_path / "page.html"
    page.write_text("<!doctype html><title>t</title>")
    httpd = serve(page, [videos], uploads, FakeRunner(), 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def req(path, method="GET", body=None, headers=None):
        r = urllib.request.Request(base + path, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    try:
        st, body = req("/api/videos")
        assert st == 200 and [v["id"] for v in json.loads(body)["videos"]] == ["clip"]
        # upload: needs a video content type and a video file that can be read
        raw = (videos / "clip.mp4").read_bytes()
        assert req("/api/upload?name=a.mp4", "POST", raw, {"Content-Type": "text/plain"})[0] == 415
        assert req("/api/upload?name=a.exe", "POST", raw, {"Content-Type": "video/mp4"})[0] == 415
        assert req("/api/upload?name=bad.mp4", "POST", b"not a video", {"Content-Type": "video/mp4"})[0] == 422
        st, body = req("/api/upload?name=..%2F..%2Fevil%20name.mp4", "POST", raw, {"Content-Type": "video/mp4"})
        uid = json.loads(body)["id"]
        assert st == 200 and uid.startswith("evil_name_") and (uploads / f"{uid}.mp4").is_file()
        assert not list(tmp_path.glob("evil*"))                          # stayed inside demo_uploads/
        # jobs: JSON only, known video and challenge type
        job = json.dumps({"video": uid, "challenge_type": "basketball_shooting",
                          "rules": [{"rule": "min_made", "params": {"min": 3}}]}).encode()
        assert req("/api/jobs", "POST", job, {"Content-Type": "text/plain"})[0] == 400
        bad = json.dumps({"video": "nope", "challenge_type": "basketball_shooting"}).encode()
        assert req("/api/jobs", "POST", bad, {"Content-Type": "application/json"})[0] == 422
        st, body = req("/api/jobs", "POST", job, {"Content-Type": "application/json"})
        jid = json.loads(body)["id"]
        events, after = [], 0
        for _ in range(5):
            data = json.loads(req(f"/api/jobs/{jid}/events?after={after}")[1])
            events += data["events"]
            after = len(events)
            if data["done"]:
                break
        assert [e["type"] for e in events] == ["start", "frontier", "done"]
        # video streaming with ranges, and the localhost guard
        r = urllib.request.Request(base + f"/video/{uid}", headers={"Range": "bytes=0-9"})
        with urllib.request.urlopen(r, timeout=10) as resp:
            assert resp.status == 206 and resp.read() == raw[:10]
        assert req("/api/videos", headers={"Host": "attacker.example"})[0] == 403
    finally:
        httpd.shutdown()
        httpd.server_close()


class BlockingRunner:
    """Jobs stay running until release is set (to test the running-jobs cap)."""
    def __init__(self):
        self.release = threading.Event()

    def start(self, job):
        def run():
            self.release.wait(10)
            with job.cond:
                job.done = True
                job.cond.notify_all()
        th = threading.Thread(target=run, daemon=True)
        th.start()
        return th


def test_public_mode_needs_the_key_and_enforces_limits(tmp_path: Path):
    from bball_bench.agonup.demo_server import PublicLimits

    videos, uploads = tmp_path / "videos", tmp_path / "demo_uploads"
    videos.mkdir()
    make_video(videos / "clip.mp4")
    make_video(videos / "long.mp4", n_frames=150)          # 15 s at 10 fps
    page = tmp_path / "page.html"
    page.write_text("<!doctype html><title>t</title>")
    runner = BlockingRunner()
    limits = PublicLimits(token="s3cret-key", max_running=1, max_job_seconds=4.0, max_upload=1_000, max_uploads=5)
    httpd = serve(page, [videos], uploads, runner, 0, public=limits, titles={"clip": "clip · Title"})
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)

    def req(path, method="GET", body=None, headers=None):
        r = urllib.request.Request(base + path, data=body, method=method, headers=headers or {})
        try:
            with opener.open(r, timeout=10) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    tunnel = {"Host": "random-words.trycloudflare.com"}
    try:
        # no key: nothing is served, whatever the Host
        assert req("/")[0] == 401
        assert req("/api/videos", headers=tunnel)[0] == 401
        assert req("/video/clip", headers=tunnel)[0] == 401
        job = json.dumps({"video": "clip", "challenge_type": "basketball_shooting"}).encode()
        assert req("/api/jobs", "POST", job, {**tunnel, "Content-Type": "application/json"})[0] == 401
        assert req("/?key=wrong", headers=tunnel)[0] == 401
        # the key sets an HttpOnly cookie (Secure through the tunnel) and redirects to /
        st, _, h = req("/?key=s3cret-key", headers=tunnel)
        cookie = h["Set-Cookie"]
        assert st == 303 and h["Location"] == "/" and "HttpOnly" in cookie and "Secure" in cookie
        assert "Secure" not in req("/?key=s3cret-key")[2]["Set-Cookie"]   # plain http on localhost
        # path form: survives chat apps that rewrite the query string (Zalo adds ?zarsrc=...&utm_source=zalo)
        st, _, h = req("/k/s3cret-key", headers=tunnel)
        assert st == 303 and h["Location"] == "/" and "HttpOnly" in h["Set-Cookie"]
        assert req("/k/wrong", headers=tunnel)[0] == 401
        st, body, h = req("/?zarsrc=31&utm_source=zalo", headers=tunnel)
        assert st == 401 and b'name="key"' in body and h["Content-Type"].startswith("text/html")
        ok = {**tunnel, "Cookie": cookie.split(";")[0]}
        assert req("/", headers=ok)[0] == 200
        st, body, _ = req("/api/videos", headers=ok)
        assert st == 200 and {v["id"]: v["label"] for v in json.loads(body)["videos"]}["clip"] == "clip · Title"
        assert req("/api/videos", headers={**tunnel, "Cookie": "agonup_demo_key=s3cret-kez"})[0] == 401
        # limits: video length, running jobs, upload size
        long_job = json.dumps({"video": "long", "challenge_type": "basketball_shooting"}).encode()
        assert req("/api/jobs", "POST", long_job, {**ok, "Content-Type": "application/json"})[0] == 422
        assert req("/api/jobs", "POST", job, {**ok, "Content-Type": "application/json"})[0] == 200
        assert req("/api/jobs", "POST", job, {**ok, "Content-Type": "application/json"})[0] == 429
        runner.release.set()
        raw = (videos / "clip.mp4").read_bytes()
        assert len(raw) > limits.max_upload
        assert req("/api/upload?name=a.mp4", "POST", raw, {**ok, "Content-Type": "video/mp4"})[0] == 413
    finally:
        runner.release.set()
        httpd.shutdown()
        httpd.server_close()
