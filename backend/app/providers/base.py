"""The contracts every AI provider must satisfy.

The memory engine and reasoning engine depend only on these interfaces, so
swapping OpenAI for another vendor never touches memory logic.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass
class ChatMessage:
    role: str
    content: str


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            self.prompt_tokens + other.prompt_tokens,
            self.completion_tokens + other.completion_tokens,
            self.total_tokens + other.total_tokens,
        )


@dataclass
class CompletionResult:
    text: str
    model: str
    usage: TokenUsage = field(default_factory=TokenUsage)
    finish_reason: str | None = None


@runtime_checkable
class AIProvider(Protocol):
    """Text generation."""

    name: str

    async def generate_response(
        self, messages: list[ChatMessage], *, model: str | None = None, temperature: float = 0.7
    ) -> CompletionResult: ...

    def stream_response(
        self, messages: list[ChatMessage], *, model: str | None = None, temperature: float = 0.7
    ) -> AsyncIterator[str]: ...

    async def generate_structured_output(
        self, messages: list[ChatMessage], schema: dict, *, model: str | None = None
    ) -> dict: ...

    def get_token_usage(self) -> TokenUsage: ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Vector generation."""

    name: str
    dimensions: int

    async def generate_embedding(self, text: str) -> list[float]: ...

    async def generate_batch_embeddings(self, texts: list[str]) -> list[list[float]]: ...


def validate_required_fields(data: dict, schema: dict) -> dict:
    """Minimal shape check: required keys present, no silent None substitutes."""
    required = schema.get("required", []) if isinstance(schema, dict) else []
    missing = [key for key in required if key not in data]
    if missing:
        from app.core.errors import ProviderError

        raise ProviderError(
            "the provider response was missing fields", details={"missing": missing}
        )
    return data
