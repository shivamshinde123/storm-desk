"""Choose the inference provider from the configuration."""

import os

from backend.llm.ollama import OllamaProvider, ProviderError
from backend.llm.openrouter import ExtractionProvider, OpenRouterProvider

_PROVIDERS = {"ollama": OllamaProvider, "openrouter": OpenRouterProvider}


def from_env() -> OllamaProvider | OpenRouterProvider:
    """Return the configured provider. Local Ollama is the default, so sending is opt-in."""
    name = os.environ.get("LLM_PROVIDER", "").strip().lower() or "ollama"
    if name not in _PROVIDERS:
        raise ProviderError(f"LLM_PROVIDER must be ollama or openrouter, not {name!r}")
    try:
        return _PROVIDERS[name].from_env()
    except ValueError as error:  # a timeout that is not a number
        raise ProviderError(f"invalid {name} setting: {error}") from error


def for_extraction() -> OllamaProvider | OpenRouterProvider:
    """Return the provider for the extraction.

    EXTRACTION_MODEL can name an OpenRouter model for this alone, also a paid one. Without it, the
    extraction uses the same model as the questions and never pays.
    """
    if not os.environ.get("EXTRACTION_MODEL", "").strip():
        return from_env()
    if os.environ.get("LLM_PROVIDER", "").strip().lower() != "openrouter":
        raise ProviderError("EXTRACTION_MODEL needs LLM_PROVIDER=openrouter")
    try:
        return ExtractionProvider.from_env()
    except ValueError as error:
        raise ProviderError(f"invalid openrouter setting: {error}") from error
