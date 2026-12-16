"""Create the model provider of the app from the configuration."""

from backend.llm.openrouter import OpenRouterProvider, ProviderError


def from_env() -> OpenRouterProvider:
    """Return the provider for questions. It pays from the OpenRouter credit."""
    return _paying("APP_MODEL")


def for_extraction() -> OpenRouterProvider:
    """Return the provider for the extraction: EXTRACTION_MODEL, else the model of questions."""
    return _paying("EXTRACTION_MODEL")


def _paying(variable: str) -> OpenRouterProvider:
    try:
        provider = OpenRouterProvider.from_env(variable)
    except ValueError as error:  # a timeout that is not a number
        raise ProviderError(f"invalid OpenRouter setting: {error}") from error
    provider.may_pay = lambda: True  # the owner pays for the app with their credit
    return provider
