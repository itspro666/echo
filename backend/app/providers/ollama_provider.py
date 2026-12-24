"""Ollama implementation of the provider interfaces: local models, no API key.

Two models are used: an instruct model for chat and memory extraction (Qwen by
default) and an embedding model (Nomic by default). Nothing here needs an OpenAI
key, and nothing falls back to a paid API — a missing Ollama or a missing model
is a clear error, not a silent switch.

Two rules are enforced in this file rather than at the call sites:

* **Thinking is off.** Every request carries `think: false`. A server that
  rejects the parameter gets one retry without it, and the provider remembers
  for its lifetime; the response's `message.thinking` field is never read,
  logged or returned — only `message.content` is.
* **Output is bounded.** Each call sends `options.num_predict` from
  `app.providers.limits`, by task, with an optional per-call override.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import settings
from app.core.errors import ProviderError
from app.core.logging import get_logger
from app.providers.base import ChatMessage, CompletionResult, TokenUsage, validate_required_fields
from app.providers.limits import output_limit

logger = get_logger(__name__)

RETRY_DELAY_SECONDS = 1.0
ATTEMPTS = 3


class OllamaProvider:
    """Chat, streaming and structured output against a local Ollama server."""

    name = "ollama"

    def __init__(
        self, base_url: str | None = None, model: str | None = None, timeout: int | None = None
    ) -> None:
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_extraction_model
        self.timeout = timeout or settings.llm_timeout_seconds
        self._usage = TokenUsage()
        self._think_supported = True

    # ------------------------------------------------------------------ plumbing
    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout)

    async def _post(self, path: str, payload: dict) -> dict:
        """POST with bounded retries; every failure becomes a clear ProviderError."""
        last_error: Exception | None = None
        async with self._client() as client:
            for attempt in range(ATTEMPTS):
                try:
                    response = await client.post(path, json=payload)
                except httpx.TimeoutException as exc:
                    last_error = exc
                except httpx.HTTPError as exc:
                    last_error = exc
                    if isinstance(exc, httpx.ConnectError):
                        raise ProviderError(
                            "the local AI provider is not reachable: start Ollama on "
                            f"{self.base_url}",
                            details={"provider": self.name, "base_url": self.base_url},
                        ) from exc
                else:
                    if response.status_code == 200:
                        return response.json()
                    last_error = ProviderError(
                        "the local AI provider refused the request",
                        details={"provider": self.name, "status": response.status_code},
                    )
                    if response.status_code < 500:
                        raise self._explain(response, payload.get("model", self.model))
                if attempt < ATTEMPTS - 1:
                    await asyncio.sleep(RETRY_DELAY_SECONDS * (attempt + 1))
        logger.error("ollama call failed: %s", type(last_error).__name__)
        raise ProviderError(
            "the local AI provider could not complete the request",
            details={"provider": self.name, "base_url": self.base_url},
        ) from last_error

    def _explain(self, response: httpx.Response, model: str) -> ProviderError:
        """Turn an Ollama error body into an actionable, non-sensitive message."""
        try:
            detail = str(response.json().get("error", ""))
        except ValueError:
            detail = ""
        if response.status_code == 404 or "not found" in detail.lower():
            return ProviderError(
                f"the model {model} is not installed in Ollama: run `ollama pull {model}`",
                details={"provider": self.name, "model": model},
            )
        return ProviderError(
            "the local AI provider refused the request",
            details={"provider": self.name, "status": response.status_code},
        )

    async def _chat(self, payload: dict) -> dict:
        """One chat request with thinking disabled, and the safest fallback if refused."""
        body = dict(payload)
        if self._think_supported:
            body["think"] = False
        try:
            return await self._post("/api/chat", body)
        except ProviderError as exc:
            if not (self._think_supported and exc.details.get("status") == 400):
                raise
            # The server does not accept the `think` parameter: drop it and stop
            # sending it. The response is still read for `content` only.
            self._think_supported = False
            body.pop("think", None)
            return await self._post("/api/chat", body)

    @staticmethod
    def _content(data: dict) -> str:
        """Only `message.content`; internal reasoning is never read or returned."""
        message = data.get("message") or {}
        content = message.get("content") or ""
        if not content and message.get("thinking"):
            raise ProviderError(
                "the local model returned only internal reasoning and no answer",
                details={"provider": "ollama"},
            )
        return content

    def _record_usage(self, data: dict) -> TokenUsage:
        usage = TokenUsage(
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            completion_tokens=int(data.get("eval_count") or 0),
            total_tokens=int(data.get("prompt_eval_count") or 0) + int(data.get("eval_count") or 0),
        )
        self._usage = self._usage + usage
        return usage

    @staticmethod
    def _payload(
        messages: list[ChatMessage],
        model: str,
        temperature: float,
        limit: int,
        extra: dict[str, Any] | None = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": message.role, "content": message.content} for message in messages
            ],
            "stream": False,
            "options": {"temperature": temperature, "num_predict": limit},
        }
        if extra:
            payload.update(extra)
        return payload

    # ------------------------------------------------------------------ interface
    async def generate_response(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        temperature: float = 0.7,
        task: str = "response",
        max_tokens: int | None = None,
    ) -> CompletionResult:
        limit = output_limit(task, max_tokens)
        data = await self._chat(self._payload(messages, model or self.model, temperature, limit))
        usage = self._record_usage(data)
        return CompletionResult(
            text=self._content(data),
            model=data.get("model") or model or self.model,
            usage=usage,
            finish_reason=data.get("done_reason"),
        )

    async def stream_response(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        temperature: float = 0.7,
        task: str = "response",
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        limit = output_limit(task, max_tokens)
        payload = self._payload(messages, model or self.model, temperature, limit)
        payload["stream"] = True
        if self._think_supported:
            payload["think"] = False
        async with self._client() as client:
            try:
                async with client.stream("POST", "/api/chat", json=payload) as response:
                    if response.status_code != 200:
                        await response.aread()
                        raise self._explain(response, model or self.model)
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        chunk = json.loads(line)
                        text = self._content(chunk)
                        if text:
                            yield text
            except ProviderError:
                raise
            except Exception as exc:  # noqa: BLE001 - mapped to ProviderError below
                logger.error("ollama stream failed: %s", type(exc).__name__)
                raise ProviderError("the local AI provider stream failed") from exc

    async def generate_structured_output(
        self,
        messages: list[ChatMessage],
        schema: dict,
        *,
        model: str | None = None,
        task: str = "extraction",
        max_tokens: int | None = None,
    ) -> dict:
        limit = output_limit(task, max_tokens)
        payload_messages = [ChatMessage(role=m.role, content=m.content) for m in messages]
        instruction = (
            "Return JSON that conforms to this schema exactly. Do not add fields.\n"
            + json.dumps(schema, ensure_ascii=False, sort_keys=True)
        )
        if payload_messages and payload_messages[0].role == "system":
            payload_messages[0] = ChatMessage(
                role="system", content=payload_messages[0].content + "\n\n" + instruction
            )
        else:
            payload_messages.insert(0, ChatMessage(role="system", content=instruction))

        data = await self._chat(
            self._payload(
                payload_messages,
                model or self.model,
                0.0,
                limit,
                extra={"format": "json"},
            )
        )
        self._record_usage(data)
        raw = self._content(data).strip() or "{}"
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProviderError("the local model returned malformed JSON") from exc
        if not isinstance(parsed, dict):
            raise ProviderError("the local model returned JSON that is not an object")
        return validate_required_fields(parsed, schema)

    def get_token_usage(self) -> TokenUsage:
        return self._usage


class OllamaEmbeddingProvider:
    """Embeddings from a local model, with the dimension checked on every vector."""

    name = "ollama"

    def __init__(
        self, base_url: str | None = None, model: str | None = None, dimensions: int | None = None
    ) -> None:
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_embedding_model
        self.dimensions = dimensions or settings.embedding_dimensions
        self.timeout = settings.llm_timeout_seconds

    async def generate_embedding(self, text: str) -> list[float]:
        vectors = await self.generate_batch_embeddings([text])
        return vectors[0]

    async def generate_batch_embeddings(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = {"model": self.model, "input": texts}
        last_error: Exception | None = None
        async with httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout) as client:
            for attempt in range(ATTEMPTS):
                try:
                    response = await client.post("/api/embed", json=payload)
                except httpx.ConnectError as exc:
                    raise ProviderError(
                        "the local embedding provider is not reachable: start Ollama on "
                        f"{self.base_url}",
                        details={"provider": self.name, "base_url": self.base_url},
                    ) from exc
                except httpx.HTTPError as exc:
                    last_error = exc
                else:
                    if response.status_code == 200:
                        vectors = response.json().get("embeddings") or []
                        return self._validated(vectors, expected=len(texts))
                    if response.status_code < 500:
                        detail = str(response.json().get("error", ""))
                        if response.status_code == 404 or "not found" in detail.lower():
                            raise ProviderError(
                                f"the embedding model {self.model} is not installed in Ollama: "
                                f"run `ollama pull {self.model}`",
                                details={"provider": self.name, "model": self.model},
                            )
                        raise ProviderError(
                            "the local embedding provider refused the request",
                            details={"provider": self.name, "status": response.status_code},
                        )
                    last_error = ProviderError("the local embedding provider failed")
                if attempt < ATTEMPTS - 1:
                    await asyncio.sleep(RETRY_DELAY_SECONDS * (attempt + 1))
        logger.error("ollama embedding call failed: %s", type(last_error).__name__)
        raise ProviderError("the local embedding provider failed") from last_error

    def _validated(self, vectors: list, *, expected: int) -> list[list[float]]:
        if len(vectors) != expected:
            raise ProviderError(
                "the embedding provider returned the wrong number of vectors",
                details={"expected": expected, "received": len(vectors)},
            )
        for vector in vectors:
            if len(vector) != self.dimensions:
                raise ProviderError(
                    "embedding dimension mismatch",
                    details={"expected": self.dimensions, "received": len(vector)},
                )
        return vectors
