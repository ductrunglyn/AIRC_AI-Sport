"""Bounded retries with an explicit policy for requests whose completion status is unknown.

- Retried: rate limits (429), 5xx responses and connection failures before a response - the provider
  returned an error or never received the request, so the attempt is normally not billed.
- NOT retried by default: timeouts / dropped connections after the request was sent
  (`completion_unknown=True`). The provider may have processed and billed it; retrying could double-charge.
  Pass allow_unknown_retry=True to retry anyway; such attempts are flagged `possible_duplicate_charge`.
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from typing import Callable, TypeVar

from ..logging_setup import log
from .types import ProviderError

logger = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass
class RetryStats:
    attempts: int = 0
    errors: list[dict[str, object]] = field(default_factory=list)
    possible_duplicate_charge: bool = False

    @property
    def retries(self) -> int:
        return max(0, self.attempts - 1)


def call_with_retries(fn: Callable[[], T], *, max_retries: int, allow_unknown_retry: bool = False,
                      base_delay: float = 2.0, max_delay: float = 60.0,
                      sleep: Callable[[float], None] = time.sleep) -> tuple[T, RetryStats]:
    stats = RetryStats()
    while True:
        stats.attempts += 1
        try:
            return fn(), stats
        except ProviderError as e:
            stats.errors.append({"attempt": stats.attempts, "status_code": e.status_code, "request_id": e.request_id,
                                 "retryable": e.retryable, "completion_unknown": e.completion_unknown,
                                 "message": str(e)[:500]})
            can_retry = e.retryable and (not e.completion_unknown or allow_unknown_retry)
            if not can_retry or stats.attempts > max_retries:
                e.stats = stats  # type: ignore[attr-defined]
                raise
            if e.completion_unknown:
                stats.possible_duplicate_charge = True
            delay = min(max_delay, base_delay * 2 ** (stats.attempts - 1)) * (0.5 + random.random() / 2)
            log(logger, logging.WARNING, "retrying provider request", attempt=stats.attempts,
                status_code=e.status_code, request_id=e.request_id, delay_s=round(delay, 1))
            sleep(delay)
