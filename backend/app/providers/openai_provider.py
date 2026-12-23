"""OpenAI implementation of the provider interfaces.

The SDK is imported lazily so the application can start, migrate and run its
tests without an API key or the package installed.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from app.core.config import settings
from app.core.errors import ProviderError
from app.core.logging import get_logger
from app.providers.base import ChatMessage, CompletionResult, TokenUsage

logger = get_logger(__name__)

RETRYABLE = ("rate_limit", "timeout", "server_error", "overloaded")


class OpenAIProvider:
    """Chat completions with timeouts, retries and usage accounting.

    One client per call, closed when the call ends. Each request runs on its own
    event loop — `asyncio.run` from a threadpool route, or the worker's loop —
    and an HTTP client is bound to the loop that created it, so a shared client
    would fail on the second request and leak sockets in the meantime.
    """

    name = "openai"

    def __init__(
        self, api_key: str | None = None, model: str | None = None, timeout: int | None = None
    ) -> None:
        self.api_key = api_key or settings.openai_api_key
        self.model = model or settings.llm_model
        self.timeout = timeout or settings.llm_timeout_seconds
        self._usage = TokenUsage()

    def _client(self):
        if not self.api_key:
            raise ProviderError(
                "the AI provider is not configured: set ECHO_OPENAI_API_KEY",
                details={"provider": self.name},
            )
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ProviderError("the openai package is not installed") from exc
        return AsyncOpenAI(api_key=self.api_key, timeout=self.timeout, max_retries=0)

    async def generate_response(
        self, messages: list[ChatMessage], *, model: str | None = None, temperature: float = 0.7
    ) -> CompletionResult:
        payload = [{"role": m.role, "content": m.content} for m in messages]
        last_error: Exception | None = None
        async with self._client() as client:
            for attempt in range(3):
                try:
                    response = await client.chat.completions.create(
                        model=model or self.model,
                        messages=payload,
                        temperature=temperature,
                    )
                    choice = response.choices[0]
                    usage = TokenUsage(
                        prompt_tokens=getattr(response.usage, "prompt_tokens", 0) or 0,
                        completion_tokens=getattr(response.usage, "completion_tokens", 0) or 0,
                        total_tokens=getattr(response.usage, "total_tokens", 0) or 0,
                    )
                    self._usage = self._usage + usage
                    return CompletionResult(
                        text=choice.message.content or "",
                        model=response.model,
                        usage=usage,
                        finish_reason=choice.finish_reason,
                    )
                except Exception as exc:  # noqa: BLE001 - mapped to ProviderError below
                    last_error = exc
                    if not self._is_retryable(exc) or attempt == 2:
                        break
                    await asyncio.sleep(1.5 * (attempt + 1))
        logger.error("provider call failed: %s", type(last_error).__name__)
        raise ProviderError("the AI provider could not complete the request") from last_error

    async def stream_response(
        self, messages: list[ChatMessage], *, model: str | None = None, temperature: float = 0.7
    ) -> AsyncIterator[str]:
        payload = [{"role": m.role, "content": m.content} for m in messages]
        async with self._client() as client:
            try:
                stream = await client.chat.completions.create(
                    model=model or self.model,
                    messages=payload,
                    temperature=temperature,
                    stream=True,
                )
                async for chunk in stream:
                    delta = chunk.choices[0].delta.content if chunk.choices else None
                    if delta:
                        yield delta
            except Exception as exc:  # noqa: BLE001
                logger.error("streaming failed: %s", type(exc).__name__)
                raise ProviderError("the AI provider stream failed") from exc

    async def generate_structured_output(
        self, messages: list[ChatMessage], schema: dict, *, model: str | None = None
    ) -> dict:
        payload = [{"role": m.role, "content": m.content} for m in messages]
        schema_instruction = (
            "Return JSON that conforms to this schema exactly. Do not add fields.\n"
            + json.dumps(schema, ensure_ascii=False, sort_keys=True)
        )
        if payload and payload[0]["role"] == "system":
            payload[0]["content"] += "\n\n" + schema_instruction
        else:
            payload.insert(0, {"role": "system", "content": schema_instruction})
        async with self._client() as client:
            try:
                response = await client.chat.completions.create(
                    model=model or self.model,
                    messages=payload,
                    temperature=0.0,
                    response_format={"type": "json_object"},
                )
                raw = response.choices[0].message.content or "{}"
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ProviderError("the provider returned malformed JSON") from exc
            except Exception as exc:  # noqa: BLE001
                raise ProviderError("the AI provider could not produce structured output") from exc
        return _validate_shape(data, schema)

    def get_token_usage(self) -> TokenUsage:
        return self._usage

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        name = type(exc).__name__.lower()
        return any(marker in name for marker in RETRYABLE)


class OpenAIEmbeddingProvider:
    """Embeddings with dimension validation.

    Same lifecycle as `OpenAIProvider`: a client per call, closed at the end.
    """

    name = "openai"

    def __init__(
        self, api_key: str | None = None, model: str | None = None, dimensions: int | None = None
    ) -> None:
        self.api_key = api_key or settings.openai_api_key
        self.model = model or settings.embedding_model
        self.dimensions = dimensions or settings.embedding_dimensions

    def _client(self):
        if not self.api_key:
            raise ProviderError("embeddings are not configured: set ECHO_OPENAI_API_KEY")
        from openai import AsyncOpenAI

        return AsyncOpenAI(api_key=self.api_key, timeout=self.timeout_seconds())

    @staticmethod
    def timeout_seconds() -> int:
        return settings.llm_timeout_seconds

    async def generate_embedding(self, text: str) -> list[float]:
        vectors = await self.generate_batch_embeddings([text])
        return vectors[0]

    async def generate_batch_embeddings(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        async with self._client() as client:
            try:
                response = await client.embeddings.create(model=self.model, input=texts)
            except Exception as exc:  # noqa: BLE001
                raise ProviderError("the embedding provider failed") from exc
        vectors = [item.embedding for item in response.data]
        for vector in vectors:
            if len(vector) != self.dimensions:
                raise ProviderError(
                    "embedding dimension mismatch",
                    details={"expected": self.dimensions, "received": len(vector)},
                )
        return vectors


def _validate_shape(data: dict, schema: dict) -> dict:
    """Minimal shape check: required keys present, no silent None substitutes."""
    required = schema.get("required", []) if isinstance(schema, dict) else []
    missing = [key for key in required if key not in data]
    if missing:
        raise ProviderError(
            "the provider response was missing fields", details={"missing": missing}
        )
    return data
