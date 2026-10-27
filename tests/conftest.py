from __future__ import annotations

from pathlib import Path

import pytest
from factories import make_video


@pytest.fixture
def video_file(tmp_path: Path) -> Path:
    return make_video(tmp_path / "clip.mp4")
