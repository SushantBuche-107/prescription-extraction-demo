from collections.abc import Callable

from app.config import Settings
from app.providers.base import Provider
from app.providers.mock import MockProvider


def build_anthropic(settings: Settings) -> Provider:
    from app.providers.anthropic import AnthropicProvider

    return AnthropicProvider(settings.model, settings.anthropic_api_key)


def build_openai(settings: Settings) -> Provider:
    from app.providers.openai import OpenAIProvider

    return OpenAIProvider(settings.model, settings.openai_api_key)


FACTORIES: dict[str, Callable[[Settings], Provider]] = {
    "mock": lambda settings: MockProvider(),
    "anthropic": build_anthropic,
    "openai": build_openai,
}


def build_provider(settings: Settings) -> Provider:
    factory = FACTORIES.get(settings.provider)
    if factory is None:
        raise ValueError(f"Unknown AI_PROVIDER. Choose one of: {', '.join(sorted(FACTORIES))}.")
    return factory(settings)
