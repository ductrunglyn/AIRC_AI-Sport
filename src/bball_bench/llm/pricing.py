"""Pricing table lookup and cost estimation. Prices come only from config/pricing.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from ..config import PRICING_PATH
from .types import Usage

PER = 1_000_000


@dataclass
class CostEstimate:
    status: str                      # see STATUS_* below
    input_cost_usd: float | None
    output_cost_usd: float | None
    total_cost_usd: float | None
    pricing_entry_id: str | None
    notes: list[str]

    def to_json(self) -> dict[str, Any]:
        return self.__dict__.copy()


STATUS_ESTIMATED = "estimated_from_provider_usage"      # provider usage x configured price (not an invoice)
STATUS_PARTIAL = "partial_estimate_missing_fields"
STATUS_NO_PRICING = "unavailable_missing_pricing"
STATUS_NO_USAGE = "unavailable_missing_usage"
STATUS_HEURISTIC = "pre_run_heuristic_estimate"         # dry-run only; token counts are guesses


def load_pricing(path: Path = PRICING_PATH) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        return (yaml.safe_load(fh) or {}).get("models", [])


def find_entry(entries: list[dict[str, Any]], provider: str, model: str, on: date | None = None) -> dict[str, Any] | None:
    """Most recent entry for provider/model whose effective window contains `on`."""
    on = on or date.today()
    best = None
    for e in entries:
        if e.get("provider") != provider or e.get("model") != model:
            continue
        start = _d(e.get("effective_from"))
        end = _d(e.get("effective_until"))
        if (start and on < start) or (end and on > end):
            continue
        if best is None or (_d(best.get("effective_from")) or date.min) < (start or date.min):
            best = e
    return best


def _d(v: Any) -> date | None:
    if v is None or v == "":
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def _price(entry: dict[str, Any], key: str, prompt_tokens: int | None) -> float | None:
    """Price per 1M tokens, honoring an optional prompt-size tier (`<key>_above_threshold`)."""
    base = entry.get(key)
    thr = entry.get("tier_threshold_input_tokens")
    above = entry.get(f"{key}_above_threshold")
    if thr and above is not None and prompt_tokens is not None and prompt_tokens > thr:
        return float(above)
    return None if base is None else float(base)


def estimate_cost(usage: Usage | None, entry: dict[str, Any] | None) -> CostEstimate:
    notes: list[str] = []
    if entry is None:
        return CostEstimate(STATUS_NO_PRICING, None, None, None, None, ["no pricing entry for provider/model/date"])
    eid = entry.get("id")
    if usage is None or usage.input_tokens_total is None or usage.output_tokens_total is None:
        return CostEstimate(STATUS_NO_USAGE, None, None, None, eid, ["provider did not report input/output token usage"])

    total_in = usage.input_tokens_total
    in_price = _price(entry, "input_per_mtok", total_in)
    out_price = _price(entry, "output_per_mtok", total_in)
    if in_price is None or out_price is None:
        return CostEstimate(STATUS_NO_PRICING, None, None, None, eid, ["pricing entry lacks input/output price"])

    status = STATUS_ESTIMATED
    cached = usage.cached_input_tokens or 0
    writes = usage.cache_write_tokens or 0
    uncached = max(0, total_in - cached - writes)
    input_cost = uncached * in_price / PER
    if cached:
        cp = _price(entry, "cached_input_per_mtok", total_in)
        if cp is None:
            cp = in_price
            status = STATUS_PARTIAL
            notes.append("cached-input price missing; cached tokens charged at full input price")
        input_cost += cached * cp / PER
    if writes:
        wp = _price(entry, "cache_write_per_mtok", total_in)
        if wp is None:
            wp = in_price
            status = STATUS_PARTIAL
            notes.append("cache-write price missing; charged at full input price")
        input_cost += writes * wp / PER
    output_cost = usage.output_tokens_total * out_price / PER
    if entry.get("tier_threshold_input_tokens") and total_in > entry["tier_threshold_input_tokens"]:
        notes.append("long-context price tier applied")
    notes.append("estimate = provider-reported tokens x configured price; not an invoice")
    return CostEstimate(status, round(input_cost, 8), round(output_cost, 8), round(input_cost + output_cost, 8), eid, notes)


def heuristic_cost(input_tokens: int, output_tokens: int, entry: dict[str, Any] | None) -> CostEstimate:
    """Dry-run estimate from guessed token counts. Always labelled as heuristic."""
    if entry is None or entry.get("input_per_mtok") is None or entry.get("output_per_mtok") is None:
        return CostEstimate(STATUS_NO_PRICING, None, None, None, entry.get("id") if entry else None,
                            ["no usable pricing entry"])
    u = Usage(input_tokens_total=input_tokens, output_tokens_total=output_tokens)
    est = estimate_cost(u, entry)
    est.status = STATUS_HEURISTIC
    est.notes = ["token counts are a pre-run heuristic, not provider-reported"]
    return est
