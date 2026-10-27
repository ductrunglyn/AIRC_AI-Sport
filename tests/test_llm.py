from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from factories import make_video

from bball_bench.config import BenchmarkSettings
from bball_bench.jsonio import read_json, read_jsonl
from bball_bench.llm import runner as runner_mod
from bball_bench.llm.cache import cache_key
from bball_bench.llm.pricing import (
    STATUS_ESTIMATED, STATUS_NO_PRICING, STATUS_NO_USAGE, STATUS_PARTIAL, estimate_cost, find_entry, load_pricing,
)
from bball_bench.llm.providers import validate_config
from bball_bench.llm.providers.common import classify_transport_error, parse_json_output
from bball_bench.llm.providers.mock import MockProvider
from bball_bench.llm.retry import call_with_retries
from bball_bench.llm.types import ProviderError, Usage
from bball_bench.logging_setup import redact

ENTRY = {"id": "x", "provider": "p", "model": "m", "input_per_mtok": 1.0, "output_per_mtok": 10.0,
         "cached_input_per_mtok": 0.1}


def settings(**over) -> BenchmarkSettings:
    base = dict(provider="mock", model="mock-model", max_frames=4, frame_interval_seconds=1.0, frame_max_side=64,
                max_retries=2, request_timeout_seconds=5, temperature=None, max_output_tokens=1000,
                native_video_fps=1.0, gemini_media_resolution="")
    base.update(over)
    return BenchmarkSettings(**base)


# ---------------------------------------------------------------- pricing / cost

def test_cost_with_cached_tokens():
    c = estimate_cost(Usage(input_tokens_total=1_000_000, cached_input_tokens=200_000, output_tokens_total=100_000), ENTRY)
    assert c.status == STATUS_ESTIMATED
    assert c.input_cost_usd == pytest.approx(0.8 + 0.02) and c.output_cost_usd == pytest.approx(1.0)
    assert c.total_cost_usd == pytest.approx(1.82)


def test_cost_missing_pricing_and_usage():
    assert estimate_cost(Usage(input_tokens_total=10, output_tokens_total=1), None).status == STATUS_NO_PRICING
    assert estimate_cost(Usage(input_tokens_total=10), ENTRY).status == STATUS_NO_USAGE
    assert estimate_cost(None, ENTRY).total_cost_usd is None
    partial = estimate_cost(Usage(input_tokens_total=100, cached_input_tokens=50, output_tokens_total=1),
                            {**ENTRY, "cached_input_per_mtok": None})
    assert partial.status == STATUS_PARTIAL


def test_cost_long_context_tier():
    e = {**ENTRY, "tier_threshold_input_tokens": 1000, "input_per_mtok_above_threshold": 2.0,
         "output_per_mtok_above_threshold": 20.0}
    assert estimate_cost(Usage(input_tokens_total=1000, output_tokens_total=0), e).total_cost_usd == pytest.approx(0.001)
    assert estimate_cost(Usage(input_tokens_total=2000, output_tokens_total=0), e).total_cost_usd == pytest.approx(0.004)


def test_pricing_file_loads_and_date_windows():
    entries = load_pricing()
    assert find_entry(entries, "gemini", "gemini-2.5-flash")["input_per_mtok"] == 0.30
    assert find_entry(entries, "gemini", "gemini-3.8-flash", date(2026, 11, 1))["input_per_mtok"] == 0.75
    assert find_entry(entries, "gemini", "gemini-3.8-flash", date(2027, 2, 1))["input_per_mtok"] == 1.50
    assert find_entry(entries, "openai", "anything") is None
    for e in entries:
        assert e.get("source") and e.get("verification_status"), e["id"]


# ---------------------------------------------------------------- provider usage parsing

def test_gemini_usage_parsing():
    from bball_bench.llm.providers.gemini import GeminiProvider

    um = SimpleNamespace(prompt_token_count=1200, cached_content_token_count=None, candidates_token_count=300,
                         thoughts_token_count=500,
                         prompt_tokens_details=[SimpleNamespace(modality=SimpleNamespace(value="IMAGE"), token_count=1000),
                                                SimpleNamespace(modality=SimpleNamespace(value="TEXT"), token_count=200)],
                         model_dump=lambda **k: {"prompt_token_count": 1200})
    resp = SimpleNamespace(usage_metadata=um, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(value="STOP"))],
                           text='{"video_summary": "x", "shots": []}', response_id="rid-1", model_version="gemini-x")
    r = GeminiProvider._to_result(object.__new__(GeminiProvider), resp)
    assert r.usage.input_tokens_total == 1200 and r.usage.output_tokens_total == 800 and r.usage.reasoning_tokens == 500
    assert r.usage.modality_input_tokens == {"IMAGE": 1000, "TEXT": 200}
    assert r.request_id == "rid-1" and r.parsed == {"video_summary": "x", "shots": []} and r.finish_reason == "STOP"


def test_gemini_missing_usage_stays_none():
    from bball_bench.llm.providers.gemini import GeminiProvider

    resp = SimpleNamespace(usage_metadata=None, candidates=[], text="", response_id=None, model_version=None)
    r = GeminiProvider._to_result(object.__new__(GeminiProvider), resp)
    assert r.usage.input_tokens_total is None and r.usage.output_tokens_total is None and r.parsed is None


def _frames(tmp_path: Path):
    from bball_bench.llm.types import FrameInput

    img = tmp_path / "f.jpg"
    img.write_bytes(b"\xff\xd8\xff")
    return [FrameInput(img, 0.0)]


def test_anthropic_usage_parsing(tmp_path: Path):
    from bball_bench.llm.providers.anthropic_provider import AnthropicProvider

    usage = SimpleNamespace(input_tokens=100, cache_read_input_tokens=50, cache_creation_input_tokens=10, output_tokens=40,
                            model_dump=lambda **k: {"input_tokens": 100})
    msg = SimpleNamespace(stop_reason="end_turn", usage=usage, content=[SimpleNamespace(type="text", text='{"shots": []}')],
                          _request_id="req_1", model="claude-x")
    prov = object.__new__(AnthropicProvider)
    prov.settings, prov.model = settings(), "claude-x"
    calls = []
    prov.client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: calls.append(kw) or msg))
    r = prov.analyze_frames("sys", "task", _frames(tmp_path), {"type": "object"})
    assert r.usage.input_tokens_total == 160 and r.usage.cached_input_tokens == 50 and r.usage.cache_write_tokens == 10
    assert r.usage.output_tokens_total == 40 and r.request_id == "req_1"
    assert calls[0]["output_config"]["format"]["type"] == "json_schema" and "temperature" not in calls[0]


def test_anthropic_refusal_is_non_retryable_error(tmp_path: Path):
    from bball_bench.llm.providers.anthropic_provider import AnthropicProvider

    msg = SimpleNamespace(stop_reason="refusal", stop_details=None, _request_id="req_2")
    prov = object.__new__(AnthropicProvider)
    prov.settings, prov.model = settings(), "claude-x"
    prov.client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: msg))
    with pytest.raises(ProviderError) as ei:
        prov.analyze_frames("s", "t", _frames(tmp_path), {})
    assert not ei.value.retryable


def test_openai_usage_parsing(tmp_path: Path):
    from bball_bench.llm.providers.openai_provider import OpenAIProvider

    usage = SimpleNamespace(prompt_tokens=500, completion_tokens=80,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=100),
                            completion_tokens_details=SimpleNamespace(reasoning_tokens=30),
                            model_dump=lambda **k: {})
    resp = SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(content='{"shots": []}'),
                                                                 finish_reason="stop")],
                           _request_id="req_o", model="gpt-x")
    prov = object.__new__(OpenAIProvider)
    prov.settings, prov.model, prov.detail, prov.reasoning_effort = settings(), "gpt-x", "auto", None
    prov.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: resp)))
    r = prov.analyze_frames("s", "t", _frames(tmp_path), {})
    assert (r.usage.input_tokens_total, r.usage.cached_input_tokens, r.usage.output_tokens_total, r.usage.reasoning_tokens) == (500, 100, 80, 30)


def test_parse_json_output_variants():
    assert parse_json_output('{"a": 1}') == {"a": 1}
    assert parse_json_output('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_output("noise {\"a\": 2} trailing") == {"a": 2}
    assert parse_json_output("not json") is None and parse_json_output("") is None


def test_transport_error_classification():
    req = httpx.Request("POST", "https://x")
    assert classify_transport_error(httpx.ConnectError("no route", request=req)).completion_unknown is False
    e = classify_transport_error(httpx.ReadTimeout("slow", request=req))
    assert e.retryable and e.completion_unknown


def test_redaction(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTESTKEY1234567890abcdefgh")
    out = redact("failed with key AIzaSyTESTKEY1234567890abcdefgh and sk-ant-abcdefghijklmnop api_key=supersecretvalue123")
    assert "AIzaSy" not in out and "sk-ant-abc" not in out and "supersecretvalue123" not in out


def test_config_validation_never_leaks_keys(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert any("no API key" in p for p in validate_config(settings(provider="gemini", model="gemini-2.5-flash")))
    assert validate_config(settings(provider="gemini", model=""), require_key=False) == ["LLM_MODEL is not set"]
    assert "LLM_PROVIDER" in validate_config(settings(provider="foo"))[0]
    monkeypatch.setenv("GEMINI_API_KEY", "secret-value-123456")
    assert validate_config(settings(provider="gemini", model="gemini-2.5-flash")) == []


# ---------------------------------------------------------------- retries

def test_retry_on_transient_then_success():
    n = {"c": 0}

    def fn():
        n["c"] += 1
        if n["c"] < 3:
            raise ProviderError("429", retryable=True, status_code=429)
        return "ok"

    out, stats = call_with_retries(fn, max_retries=3, sleep=lambda s: None)
    assert out == "ok" and stats.attempts == 3 and stats.retries == 2 and not stats.possible_duplicate_charge


def test_retry_bounded():
    def fn():
        raise ProviderError("503", retryable=True, status_code=503)

    with pytest.raises(ProviderError) as ei:
        call_with_retries(fn, max_retries=2, sleep=lambda s: None)
    assert ei.value.stats.attempts == 3


def test_no_retry_when_completion_unknown_unless_allowed():
    calls = {"c": 0}

    def fn():
        calls["c"] += 1
        if calls["c"] == 1:
            raise ProviderError("timeout", retryable=True, completion_unknown=True)
        return "ok"

    with pytest.raises(ProviderError):
        call_with_retries(fn, max_retries=3, sleep=lambda s: None)
    assert calls["c"] == 1
    calls["c"] = 0
    out, stats = call_with_retries(fn, max_retries=3, allow_unknown_retry=True, sleep=lambda s: None)
    assert out == "ok" and stats.possible_duplicate_charge


def test_non_retryable_not_retried():
    calls = {"c": 0}

    def fn():
        calls["c"] += 1
        raise ProviderError("400 bad request", retryable=False, status_code=400)

    with pytest.raises(ProviderError):
        call_with_retries(fn, max_retries=3, sleep=lambda s: None)
    assert calls["c"] == 1


# ---------------------------------------------------------------- runner: dry-run, caching, logging

@pytest.fixture
def bench_env(tmp_path: Path, monkeypatch):
    make_video(tmp_path / "v.mp4", n_frames=30, fps=10.0)
    monkeypatch.setattr(runner_mod, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(runner_mod, "BENCH_FRAMES_DIR", tmp_path / "frames")
    video = {"video_id": "v", "relative_path": "v.mp4", "source_sha256": "f" * 64, "fps": 10.0, "total_frames": 30,
             "duration_seconds": 3.0, "width": 64, "height": 48}
    return tmp_path, video


def test_dry_run_never_constructs_provider(bench_env):
    tmp, video = bench_env

    def boom(_s):
        raise AssertionError("provider must not be created in dry-run")

    plan = runner_mod.run_benchmark([video], settings(provider="gemini", model="gemini-2.5-flash"),
                                    runner_mod.RunOptions(mode="sampled_frames", dry_run=True, results_dir=tmp / "res"),
                                    provider_factory=boom)
    assert plan["dry_run"] and plan["videos"][0]["submitted_frames"] == 3
    assert plan["videos"][0]["heuristic_cost"]["status"] == "pre_run_heuristic_estimate"
    assert not (tmp / "res" / "predictions.jsonl").exists() and not (tmp / "res" / "usage.jsonl").exists()
    assert read_json(tmp / "res" / "dry_run_plan_sampled_frames.json")["dry_run"] is True


def test_real_run_with_mock_logs_and_caches(bench_env):
    tmp, video = bench_env
    resp = {"video_summary": "s", "sport": "basketball", "attempt_count": 1, "shots": [{
        "event_id": "E1", "shooter_id": "A", "shooter_label": "unknown", "attempt_start_seconds": None,
        "release_seconds": 1.0, "release_basis": "seen_in_frame", "last_frame_in_hand_seconds": None,
        "first_frame_ball_free_seconds": None, "rim_contact_seconds": None, "backboard_contact_seconds": None, "made_missed": "made",
        "outcome_evidence": "x", "first_ground_contact_seconds": 2.0, "ground_contact_status": "observed",
        "shooting_zone": "unknown", "evidence_timestamps_seconds": [1.0], "confidence": "low", "reasoning": "r"}]}
    prov = MockProvider(settings(), resp)
    opts = runner_mod.RunOptions(mode="sampled_frames", dry_run=False, results_dir=tmp / "res")
    out = runner_mod.run_benchmark([video], settings(), opts, provider_factory=lambda s: prov)
    assert out["summary"]["ok"] == 1 and prov.calls == 1
    preds = list(read_jsonl(tmp / "res" / "predictions.jsonl"))
    usage = list(read_jsonl(tmp / "res" / "usage.jsonl"))
    assert preds[0]["status"] == "ok" and preds[0]["prediction"]["shots"][0]["release_to_ground_seconds"] == 1.0
    assert usage[0]["submitted_frames"] == 3 and usage[0]["usage"]["input_tokens_total"] == 850
    assert usage[0]["cost"]["status"] == STATUS_NO_PRICING   # mock has no pricing entry
    # second run: served from cache, no new provider call
    out2 = runner_mod.run_benchmark([video], settings(), opts, provider_factory=lambda s: prov)
    assert out2["summary"]["cache_hits"] == 1 and prov.calls == 1
    usage = list(read_jsonl(tmp / "res" / "usage.jsonl"))
    assert usage[1]["cache_hit"] and usage[1]["incurred_this_run"] is False
    # cache disabled -> new call
    runner_mod.run_benchmark([video], settings(), runner_mod.RunOptions(mode="sampled_frames", dry_run=False,
                             use_cache=False, results_dir=tmp / "res"), provider_factory=lambda s: prov)
    assert prov.calls == 2


def test_run_cancelled_by_confirmation(bench_env):
    tmp, video = bench_env
    prov = MockProvider(settings())
    out = runner_mod.run_benchmark([video], settings(), runner_mod.RunOptions(mode="sampled_frames", dry_run=False,
                                   results_dir=tmp / "res"), provider_factory=lambda s: prov, confirm=lambda plan: False)
    assert out["cancelled"] and prov.calls == 0


def test_provider_error_is_logged_without_cache(bench_env):
    tmp, video = bench_env

    class Failing(MockProvider):
        def analyze_frames(self, *a, **k):
            raise ProviderError("timeout", retryable=True, completion_unknown=True)

    prov = Failing(settings())
    runner_mod.run_benchmark([video], settings(), runner_mod.RunOptions(mode="sampled_frames", dry_run=False,
                             results_dir=tmp / "res"), provider_factory=lambda s: prov)
    u = list(read_jsonl(tmp / "res" / "usage.jsonl"))[0]
    assert u["status"] == "error" and u["possible_duplicate_charge"] and u["attempts"] == 1
    assert not list((tmp / "res" / "cache").glob("*.json")) if (tmp / "res" / "cache").exists() else True


def test_invalid_model_output_flagged(bench_env):
    tmp, video = bench_env
    prov = MockProvider(settings(), {"shots": "oops"})
    runner_mod.run_benchmark([video], settings(), runner_mod.RunOptions(mode="sampled_frames", dry_run=False,
                             results_dir=tmp / "res"), provider_factory=lambda s: prov)
    p = list(read_jsonl(tmp / "res" / "predictions.jsonl"))[0]
    assert p["status"] == "invalid_output" and p["schema_errors"]


def test_native_video_unsupported_provider_errors_or_falls_back(bench_env):
    from bball_bench.llm.types import UnsupportedModeError

    tmp, video = bench_env
    s = settings(provider="anthropic", model="claude-opus-5-5")
    with pytest.raises(UnsupportedModeError):
        runner_mod.run_benchmark([video], s, runner_mod.RunOptions(mode="native_video", results_dir=tmp / "res"))
    plan = runner_mod.run_benchmark([video], s, runner_mod.RunOptions(mode="native_video", fallback_to_frames=True,
                                    results_dir=tmp / "res"))
    assert plan["mode"] == "sampled_frames" and plan["fallback_reason"]


def test_cache_key_sensitivity():
    base = dict(video_sha256="a", provider="g", model="m", prompt_version="v1", mode="sampled_frames",
                sampling={"i": 1}, inference={"t": None})
    k = cache_key(**base)
    assert k == cache_key(**base)
    for field, val in [("model", "m2"), ("prompt_version", "v2"), ("sampling", {"i": 2}), ("video_sha256", "b"),
                       ("inference", {"t": 0.0}), ("mode", "native_video")]:
        assert cache_key(**{**base, field: val}) != k


def test_prediction_schema_is_strict_json_schema():
    from bball_bench.llm.prompt import PREDICTION_SCHEMA

    item = PREDICTION_SCHEMA["properties"]["shots"]["items"]
    assert set(item["required"]) == set(item["properties"]) and item["additionalProperties"] is False
    json.dumps(PREDICTION_SCHEMA)


def _shot(t, **over):
    s = {"event_id": "E", "shooter_id": "A", "shooter_label": "unknown", "attempt_start_seconds": None,
         "release_seconds": t, "release_basis": "seen_in_frame", "last_frame_in_hand_seconds": None,
         "first_frame_ball_free_seconds": None, "rim_contact_seconds": None, "backboard_contact_seconds": None,
         "made_missed": "made", "outcome_evidence": "x", "first_ground_contact_seconds": None,
         "ground_contact_status": "uncertain", "shooting_zone": "unknown", "evidence_timestamps_seconds": [],
         "confidence": "low", "reasoning": ""}
    s.update(over)
    return s


def test_make_segments_tiles_video_with_context():
    segs = runner_mod.make_segments(82.5, 15.0, 2.0)
    assert [(s["core_start"], s["core_end"]) for s in segs] == [(0, 15), (15, 30), (30, 45), (45, 60), (60, 75), (75, 82.5)]
    assert segs[0]["context_start"] == 0 and segs[1]["context_start"] == 13 and segs[-1]["context_end"] == 82.5
    # short tail (< 30% of a segment) is merged into the previous segment
    assert [(s["core_start"], s["core_end"]) for s in runner_mod.make_segments(33.0, 15.0, 2.0)] == [(0, 15), (15, 33.0)]
    assert len(runner_mod.make_segments(10.0, 15.0, 2.0)) == 1


def test_merge_segments_drops_out_of_window_and_boundary_duplicates():
    s0 = {"index": 0, "core_start": 0, "core_end": 15}
    s1 = {"index": 1, "core_start": 15, "core_end": 30}
    parts = [(s0, {"video_summary": "a", "sport": "soccer", "attempt_count": 3, "shots": [_shot(3.0), _shot(14.8), _shot(20.0)]}),
             (s1, {"video_summary": "b", "sport": "unknown", "attempt_count": 2, "shots": [_shot(15.1), _shot(25.0)]})]
    merged, info = runner_mod.merge_segments(parts)
    assert [s["release_seconds"] for s in merged["shots"]] == [3.0, 14.8, 25.0]
    assert info == {"dropped_outside_core": 1, "dropped_duplicates": 1}
    assert len({s["event_id"] for s in merged["shots"]}) == 3
    assert merged["sport"] == "soccer"   # majority of the non-unknown segment answers


def test_aggregate_usage_and_cost():
    u = runner_mod.aggregate_usage([Usage(input_tokens_total=100, output_tokens_total=10, modality_input_tokens={"IMAGE": 80}),
                                    Usage(input_tokens_total=50, output_tokens_total=5, modality_input_tokens={"IMAGE": 40})])
    assert (u.input_tokens_total, u.output_tokens_total, u.modality_input_tokens) == (150, 15, {"IMAGE": 120})
    assert runner_mod.aggregate_usage([Usage(input_tokens_total=1, output_tokens_total=1), Usage()]).input_tokens_total is None
    c = runner_mod.aggregate_cost([estimate_cost(Usage(input_tokens_total=1_000_000, output_tokens_total=0), ENTRY)] * 2)
    assert c.total_cost_usd == pytest.approx(2.0) and c.status == STATUS_ESTIMATED


def test_release_midpoint_from_bracketing_frames():
    resp = {"video_summary": "", "sport": "basketball", "attempt_count": 1,
            "shots": [_shot(2.0, last_frame_in_hand_seconds=1.0, first_frame_ball_free_seconds=2.0)]}
    pred, errs = runner_mod.normalize_prediction(resp)
    assert errs == [] and pred["shots"][0]["release_seconds"] == 1.5 and pred["shots"][0]["release_seconds_model"] == 2.0


def test_segmented_run_with_mock(tmp_path: Path, monkeypatch):
    make_video(tmp_path / "long.mp4", n_frames=400, fps=10.0)   # 40 s -> segments 0-15, 15-30, 30-40
    monkeypatch.setattr(runner_mod, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(runner_mod, "BENCH_FRAMES_DIR", tmp_path / "frames")
    video = {"video_id": "long", "relative_path": "long.mp4", "source_sha256": "e" * 64, "fps": 10.0, "total_frames": 400,
             "duration_seconds": 40.0, "width": 64, "height": 48}
    prov = MockProvider(settings(), {"video_summary": "m", "sport": "basketball", "attempt_count": 1, "shots": [_shot(5.0)]})
    st = settings(max_frames=10, segment_seconds=15.0, segment_overlap_seconds=2.0)
    plan = runner_mod.run_benchmark([video], st, runner_mod.RunOptions(mode="segmented_frames", dry_run=True,
                                    results_dir=tmp_path / "res"))
    assert plan["videos"][0]["requests"] == 3 and plan["videos"][0]["submitted_frames"] == 30
    runner_mod.run_benchmark([video], st, runner_mod.RunOptions(mode="segmented_frames", dry_run=False,
                             results_dir=tmp_path / "res"), provider_factory=lambda s: prov)
    assert prov.calls == 3
    p = list(read_jsonl(tmp_path / "res" / "predictions.jsonl"))[-1]
    u = list(read_jsonl(tmp_path / "res" / "usage.jsonl"))[-1]
    # the mock answers 5.0 s for every segment: kept in segment 0, dropped as outside the core in segments 1-2
    assert p["status"] == "ok" and [s["release_seconds"] for s in p["prediction"]["shots"]] == [5.0]
    assert p["merge"] == {"dropped_outside_core": 2, "dropped_duplicates": 0}
    assert u["requests"] == 3 and len(u["request_ids"]) == 3 and u["usage"]["input_tokens_total"] == 3 * (100 + 250 * 10)
    assert "-seg" in u["sampling_key"] and len(u["segments"]) == 3


def test_segmented_failure_keeps_usage_of_completed_segments(tmp_path: Path, monkeypatch):
    make_video(tmp_path / "long.mp4", n_frames=400, fps=10.0)
    monkeypatch.setattr(runner_mod, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(runner_mod, "BENCH_FRAMES_DIR", tmp_path / "frames")
    video = {"video_id": "long", "relative_path": "long.mp4", "source_sha256": "d" * 64, "fps": 10.0, "total_frames": 400,
             "duration_seconds": 40.0, "width": 64, "height": 48}

    class FailSecond(MockProvider):
        def analyze_frames(self, *a, **k):
            if self.calls == 1:
                self.calls += 1
                raise ProviderError("400 bad", retryable=False, status_code=400)
            return super().analyze_frames(*a, **k)

    prov = FailSecond(settings(), {"video_summary": "m", "sport": "basketball", "attempt_count": 0, "shots": []})
    runner_mod.run_benchmark([video], settings(max_frames=10), runner_mod.RunOptions(mode="segmented_frames", dry_run=False,
                             results_dir=tmp_path / "res"), provider_factory=lambda s: prov)
    u = list(read_jsonl(tmp_path / "res" / "usage.jsonl"))[-1]
    p = list(read_jsonl(tmp_path / "res" / "predictions.jsonl"))[-1]
    assert p["status"] == "error" and p["failed_segment"]["index"] == 1
    assert u["requests_completed"] == 1 and u["usage"]["input_tokens_total"] == 100 + 250 * 10
    assert "1 earlier request(s)" in u["cost_accounting_note"]
