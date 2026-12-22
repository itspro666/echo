"""Provider selection, driven entirely by configuration."""

from app.core.config import settings
from app.core.errors import ProviderError
from app.providers.base import AIProvider, EmbeddingProvider
from app.providers.openai_provider import OpenAIEmbeddingProvider, OpenAIProvider

_AI_PROVIDERS = {"openai": OpenAIProvider}
_EMBEDDING_PROVIDERS = {"openai": OpenAIEmbeddingProvider}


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
