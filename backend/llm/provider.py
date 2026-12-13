"""Choose the inference provider from the configuration."""

import os

from backend.llm.ollama import OllamaProvider, ProviderError
from backend.llm.openrouter import OpenRouterProvider

_PROVIDERS = {"ollama": OllamaProvider, "openrouter": OpenRouterProvider}


def from_env() -> OllamaProvider | OpenRouterProvider:
    """Return the configured provider. Local Ollama is the default, so sending is opt-in."""
    name = os.environ.get("LLM_PROVIDER", "").strip().lower() or "ollama"
    if name not in _PROVIDERS:
        raise ProviderError(f"LLM_PROVIDER must be ollama or openrouter, not {name!r}")
    return _PROVIDERS[name].from_env()
