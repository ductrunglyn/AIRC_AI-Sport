"""Labelling server: range parsing, label validation, saving with history, and a real round trip on localhost."""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from bball_bench.juggling.label_server import (
    SCHEMA, build_catalog, parse_range, save_label, serve, validate_label,
)

VID = "v24044gl0000d44ar8vog65ie7v4hucg"


@pytest.fixture
def project(tmp_path: Path):
    videos, ann, labels = tmp_path / "videos", tmp_path / "annotations", tmp_path / "labels"
    videos.mkdir(), ann.mkdir()
    data = bytes(range(256)) * 40  # 10 240 bytes stand in for an MP4
    (videos / f"{VID}.MP4").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    base = {"source_filename": f"{VID}.MP4", "source_sha256": sha, "fps": 30.0, "duration_seconds": 78.6}
    (ann / f"{VID}.json").write_text(json.dumps({**base, "video_id": VID, "sport": "soccer",
                                                  "context": "skill_challenge"}))
    other = "v0f044gc0000ch0h30jc77u3rqs89t00"
    (videos / f"{other}.MP4").write_bytes(b"x")
    (ann / f"{other}.json").write_text(json.dumps({**base, "video_id": other, "source_filename": f"{other}.MP4",
                                                    "sport": "basketball", "context": "shooting_challenge"}))
    page = tmp_path / "page.html"
    page.write_text("<!doctype html><title>t</title>")
    return tmp_path, videos, ann, labels, page, data, sha


def label(sha: str, **over):
    d = {"schema_version": SCHEMA, "video_id": VID, "source_sha256": sha, "annotator": "trung",
         "challenge_kind": "first_touch_control", "persons": {"P1": "áo đỏ"}, "notes": "",
         "events": [{"t": 2.5, "type": "touch", "person": "P1"}, {"t": 1.0, "type": "ground", "person": None}]}
    d.update(over)
    return d


def test_parse_range():
    assert parse_range(None, 100) is None
    assert parse_range("bytes=0-", 100) == (0, 99)
    assert parse_range("bytes=10-19", 100) == (10, 19)
    assert parse_range("bytes=90-500", 100) == (90, 99)
    assert parse_range("bytes=-10", 100) == (90, 99)
    for bad in ("bytes=100-", "bytes=20-10", "bytes=-", "items=0-1", "bytes=0-1,5-6", "bytes=-0"):
        with pytest.raises(ValueError):
            parse_range(bad, 100)


def test_catalog_keeps_only_skill_videos(project):
    _, videos, ann, *_ , sha = project
    cat = build_catalog(videos, ann)
    assert list(cat) == [VID] and cat[VID].short == "d44ar8" and cat[VID].sha256 == sha
    assert len(build_catalog(videos, ann, only_skill=False)) == 2
    assert list(build_catalog(videos, ann, video_ids=["d44ar8"])) == [VID]


def test_validate_label(project):
    _, videos, ann, *_ , sha = project
    entry = build_catalog(videos, ann)[VID]
    assert validate_label(label(sha), entry) == []
    assert any("SHA-256" in e for e in validate_label(label("0" * 64), entry))
    assert any("người gán" in e for e in validate_label(label(sha, annotator="  "), entry))
    assert any("thiếu người" in e for e in validate_label(label(sha, events=[{"t": 1, "type": "touch"}]), entry))
    assert any("thời điểm" in e for e in validate_label(label(sha, events=[{"t": 500, "type": "end"}]), entry))
    assert any("loại không" in e for e in validate_label(label(sha, events=[{"t": 1, "type": "kick"}]), entry))
    assert validate_label([], entry)


def test_save_keeps_history_and_sorts(project):
    _, videos, ann, labels, *_ , sha = project
    entry = build_catalog(videos, ann)[VID]
    out = save_label(label(sha), entry, labels)
    first = json.loads(out.read_text())
    assert [e["t"] for e in first["events"]] == [1.0, 2.5] and first["saved_at"]
    save_label(label(sha, notes="lần 2"), entry, labels)
    assert json.loads(out.read_text())["notes"] == "lần 2"
    assert len(list((labels / "history").glob(f"{VID}.*.json"))) == 1
    assert sorted(p.name for p in labels.glob("*.json")) == [f"{VID}.json"]  # juggle_eval never sees history/


def test_round_trip_on_localhost(project):
    root, videos, ann, labels, page, data, sha = project
    httpd = serve(page, build_catalog(videos, ann), labels, root, 0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def req(path, method="GET", body=None, headers=None):
        r = urllib.request.Request(base + path, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    try:
        assert req("/")[0] == 200
        st, _, body = req("/api/videos")
        assert st == 200 and json.loads(body)["videos"][0]["has_label"] is False
        st, hdr, body = req(f"/video/{VID}", headers={"Range": "bytes=100-199"})
        assert st == 206 and body == data[100:200] and hdr["Content-Range"] == f"bytes 100-199/{len(data)}"
        assert req(f"/video/{VID}")[2] == data
        assert req(f"/video/{VID}", headers={"Range": "bytes=999999-"})[0] == 416
        assert req("/video/..%2f..%2fetc%2fpasswd")[0] == 404
        assert req("/api/videos", headers={"Host": "evil.example:80"})[0] == 403

        raw = json.dumps(label(sha)).encode()
        assert req(f"/api/labels/{VID}", "PUT", raw, {"Content-Type": "text/plain"})[0] == 415
        st, _, body = req(f"/api/labels/{VID}", "PUT", json.dumps(label("1" * 64)).encode(),
                          {"Content-Type": "application/json"})
        assert st == 422 and "SHA-256" in json.loads(body)["error"]
        st, _, body = req(f"/api/labels/{VID}", "PUT", raw, {"Content-Type": "application/json"})
        assert st == 200 and json.loads(body)["touches"] == 1
        st, _, body = req(f"/api/labels/{VID}")
        assert st == 200 and json.loads(body)["annotator"] == "trung"
        assert json.loads(req("/api/videos")[2])["videos"][0]["label_touches"] == 1
    finally:
        httpd.shutdown()
        httpd.server_close()
