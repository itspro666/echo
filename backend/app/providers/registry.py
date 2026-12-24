"""Provider selection, driven entirely by configuration."""

from collections.abc import Callable

from app.core.config import settings
from app.core.errors import ProviderError
from app.providers.base import AIProvider, EmbeddingProvider
from app.providers.ollama_provider import OllamaEmbeddingProvider, OllamaProvider
from app.providers.openai_provider import OpenAIEmbeddingProvider, OpenAIProvider

_AI_PROVIDERS: dict[str, Callable[[], AIProvider]] = {
    "openai": OpenAIProvider,
    "ollama": OllamaProvider,
}
_EMBEDDING_PROVIDERS: dict[str, Callable[[], EmbeddingProvider]] = {
    "openai": OpenAIEmbeddingProvider,
    "ollama": OllamaEmbeddingProvider,
}


def provider_is_selected(name: str | None = None) -> bool:
    """Whether the configured provider is one ECHO can queue work for.

    Queueing a job does not need a credential: an OpenAI job waits in the outbox
    until a key is set, and a local Ollama job runs as soon as the worker does.
    """
    return (name or settings.ai_provider).lower() in _AI_PROVIDERS


def provider_is_ready(name: str | None = None) -> bool:
    """Whether the configured provider has what it needs to be called.

    Ollama is local and needs no credential; OpenAI needs its key. Callers use
    this instead of testing for `openai_api_key` directly, so a local setup
    queues memory work exactly as a paid one does.
    """
    key = (name or settings.ai_provider).lower()
    if key == "ollama":
        return bool(settings.ollama_base_url)
    if key == "openai":
        return bool(settings.openai_api_key)
    return False


def get_ai_provider(name: str | None = None) -> AIProvider:
    """Return an AI provider by name, defaulting to configuration."""
    key = (name or settings.ai_provider).lower()
    factory = _AI_PROVIDERS.get(key)
    if factory is None:
        raise ProviderError(
            "unsupported AI provider", details={"provider": key, "supported": sorted(_AI_PROVIDERS)}
        )
    return factory()


def get_embedding_provider(name: str | None = None) -> EmbeddingProvider:
    key = (name or settings.ai_provider).lower()
    factory = _EMBEDDING_PROVIDERS.get(key)
    if factory is None:
        raise ProviderError(
            "unsupported embedding provider",
            details={"provider": key, "supported": sorted(_EMBEDDING_PROVIDERS)},
        )
    return factory()
