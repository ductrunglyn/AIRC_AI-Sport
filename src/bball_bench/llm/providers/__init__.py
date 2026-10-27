"""Provider factory with configuration validation."""

from __future__ import annotations

import os

from ...config import BenchmarkSettings
from ..types import ConfigurationError, Provider

PROVIDER_KEYS = {
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "mock": (),
}
NATIVE_VIDEO_PROVIDERS = {"gemini"}


def api_key_for(provider: str) -> str | None:
    for var in PROVIDER_KEYS.get(provider, ()):
        if os.environ.get(var, "").strip():
            return os.environ[var].strip()
    return None


def validate_config(settings: BenchmarkSettings, require_key: bool = True) -> list[str]:
    """Return a list of human-readable configuration problems (empty = OK). Never includes key values."""
    problems = []
    if settings.provider not in PROVIDER_KEYS:
        problems.append(f"LLM_PROVIDER must be one of {sorted(PROVIDER_KEYS)} (got {settings.provider!r})")
        return problems
    if not settings.model and settings.provider != "mock":
        problems.append("LLM_MODEL is not set")
    if require_key and PROVIDER_KEYS[settings.provider] and api_key_for(settings.provider) is None:
        problems.append(f"no API key: set one of {', '.join(PROVIDER_KEYS[settings.provider])} in .env")
    return problems


def get_provider(settings: BenchmarkSettings) -> Provider:
    problems = validate_config(settings)
    if problems:
        raise ConfigurationError("; ".join(problems))
    key = api_key_for(settings.provider)
    if settings.provider == "gemini":
        from .gemini import GeminiProvider
        return GeminiProvider(settings, key)  # type: ignore[arg-type]
    if settings.provider == "anthropic":
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider(settings, key)  # type: ignore[arg-type]
    if settings.provider == "openai":
        from .openai_provider import OpenAIProvider
        return OpenAIProvider(settings, key)  # type: ignore[arg-type]
    from .mock import MockProvider
    return MockProvider(settings)
