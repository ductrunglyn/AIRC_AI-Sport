"""Test data factories (synthetic videos and annotations)."""

from __future__ import annotations

from pathlib import Path

import numpy as np


def make_video(path: Path, n_frames: int = 30, fps: float = 10.0, size=(64, 48), static: bool = False) -> Path:
    """Write a small synthetic MP4: a moving white square (or a static image if static=True)."""
    import cv2

    w, h = size
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(n_frames):
        img = np.zeros((h, w, 3), np.uint8)
        x = 5 if static else (i * 3) % (w - 10)
        img[10:20, x:x + 10] = 255
        vw.write(img)
    vw.release()
    return path


def valid_annotation(**over) -> dict:
    ann = {
        "schema_version": "1.1.0", "video_id": "vid1", "source_filename": "vid1.mp4", "source_sha256": "a" * 64,
        "duration_seconds": 10.0, "fps": 30.0, "width": 576, "height": 1024, "total_frames": 300, "sport": "basketball",
        "environment": "unknown", "context": "unknown", "annotation_status": "draft", "annotator": "tester",
        "verified_by": None, "verified_at": None, "notes": "", "shots": [],
    }
    ann.update(over)
    return ann


def shot(shot_id="S01", **over) -> dict:
    s = {
        "shot_id": shot_id, "shooter_id": "P1", "shooter_label": "unknown", "attempt_start_seconds": 1.0,
        "release_seconds": 1.5, "rim_contact_seconds": None, "backboard_contact_seconds": None, "other_contacts": [],
        "made_missed": "made", "outcome_evidence": "ball passes through net", "first_ground_contact_seconds": 2.5,
        "release_to_ground_seconds": 1.0, "ground_contact_status": "observed", "shooting_zone": "three_point",
        "body_movement_notes": "", "evidence_timestamps_seconds": [1.5, 2.0], "confidence": "high", "notes": "",
    }
    s.update(over)
    return s
