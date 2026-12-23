"""Project paths and environment-driven settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(os.environ.get("BBALL_BENCH_ROOT", Path(__file__).resolve().parents[2]))

GROUND_TRUTH_DIR = PROJECT_ROOT / "ground_truth"
MANIFEST_PATH = GROUND_TRUTH_DIR / "manifest.json"
ANNOTATIONS_DIR = GROUND_TRUTH_DIR / "annotations"
SCHEMA_PATH = GROUND_TRUTH_DIR / "schemas" / "ground_truth.schema.json"
FRAMES_DIR = PROJECT_ROOT / "frames"
RESULTS_DIR = PROJECT_ROOT / "benchmark_results"
CACHE_DIR = RESULTS_DIR / "cache"
PRICING_PATH = PROJECT_ROOT / "config" / "pricing.yaml"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
IGNORED_DIRS = {
    ".git", ".venv", "venv", "env", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "node_modules", "frames", "benchmark_results", "ground_truth",
    "build", "dist", ".idea", ".vscode", ".cache",
}


def load_env() -> None:
    """Load .env from the project root if python-dotenv is installed. Never overrides real env vars."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover
        return
    load_dotenv(PROJECT_ROOT / ".env", override=False)


def _env_float(name: str, default: float | None) -> float | None:
    raw = os.environ.get(name, "").strip()
    return float(raw) if raw else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


@dataclass(frozen=True)
class BenchmarkSettings:
    provider: str
    model: str
    max_frames: int
    frame_interval_seconds: float
    frame_max_side: int
    max_retries: int
    request_timeout_seconds: float
    temperature: float | None
    max_output_tokens: int
    native_video_fps: float
    gemini_media_resolution: str  # "", "low", "medium", "high"
    segment_seconds: float = 15.0          # segmented_frames: core window length per request
    reasoning_effort: str = ""             # OpenAI reasoning models; "" = model default
    segment_overlap_seconds: float = 2.0   # segmented_frames: context frames added on each side

    @classmethod
    def from_env(cls) -> "BenchmarkSettings":
        load_env()
        return cls(
            provider=os.environ.get("LLM_PROVIDER", "").strip().lower(),
            model=os.environ.get("LLM_MODEL", "").strip(),
            max_frames=_env_int("BENCHMARK_MAX_FRAMES", 64),
            frame_interval_seconds=_env_float("BENCHMARK_FRAME_INTERVAL_SECONDS", 1.0) or 1.0,
            frame_max_side=_env_int("BENCHMARK_FRAME_MAX_SIDE", 768),
            max_retries=_env_int("BENCHMARK_MAX_RETRIES", 3),
            request_timeout_seconds=_env_float("BENCHMARK_REQUEST_TIMEOUT_SECONDS", 120.0) or 120.0,
            temperature=_env_float("BENCHMARK_TEMPERATURE", None),
            max_output_tokens=_env_int("BENCHMARK_MAX_OUTPUT_TOKENS", 16000),
            native_video_fps=_env_float("BENCHMARK_NATIVE_VIDEO_FPS", 1.0) or 1.0,
            gemini_media_resolution=os.environ.get("BENCHMARK_GEMINI_MEDIA_RESOLUTION", "").strip().lower(),
            segment_seconds=_env_float("BENCHMARK_SEGMENT_SECONDS", 15.0) or 15.0,
            segment_overlap_seconds=_env_float("BENCHMARK_SEGMENT_OVERLAP_SECONDS", 2.0) or 0.0,
        )


def effective_effort(settings: BenchmarkSettings) -> str:
    """Reasoning effort a run uses: the settings' own value, else BENCHMARK_OPENAI_REASONING_EFFORT ("" = default)."""
    return (settings.reasoning_effort or os.environ.get("BENCHMARK_OPENAI_REASONING_EFFORT", "")).strip()
