"""Shared types, events, and Protocol for LLM provider adapters."""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

ProviderType = Literal["openai", "anthropic", "xai", "ollama", "openai-compatible"]
SSRFValidator = Callable[[str], Awaitable[str]]


class ProviderError(Exception):
    """Normalized provider failure with safe, secret-free message."""

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def scrub_secret(text: str, secret: str | None) -> str:
    """Ensure a provider API key never appears in error messages or logs."""
    if not secret or not text:
        return text
    return text.replace(secret, "[REDACTED]")


@dataclass(frozen=True)
class ContentPart:
    type: Literal["text", "image", "tool_result"]
    text: str | None = None
    # For images: base64 payload (no data: prefix) and MIME type (e.g. image/png).
    media_type: str | None = None
    data: str | None = None
    # For tool results:
    tool_call_id: str | None = None
    content: str | None = None
    is_error: bool = False


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str | list[ContentPart]
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_call_id: str | None = None


@dataclass(frozen=True)
class ChatRequest:
    model: str
    messages: list[ChatMessage]
    temperature: float | None = 0.7
    max_tokens: int | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | dict[str, Any] | None = None


@dataclass(frozen=True)
class ModelInfo:
    id: str
    name: str
    supports_vision: bool = False


@dataclass(frozen=True)
class TestResult:
    ok: bool
    models: list[ModelInfo] = field(default_factory=list)
    latency_ms: int | None = None
    error: str | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class TextDelta:
    text: str
    type: Literal["text_delta"] = "text_delta"


@dataclass(frozen=True)
class ToolCallDelta:
    index: int
    id: str | None = None
    name: str | None = None
    arguments_delta: str = ""
    type: Literal["tool_call_delta"] = "tool_call_delta"


@dataclass(frozen=True)
class ToolCallComplete:
    id: str
    name: str
    arguments: dict[str, Any] | str
    type: Literal["tool_call_complete"] = "tool_call_complete"


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    type: Literal["usage"] = "usage"


@dataclass(frozen=True)
class Done:
    finish_reason: str | None = None
    type: Literal["done"] = "done"


@dataclass(frozen=True)
class ErrorEvent:
    code: str
    message: str
    type: Literal["error"] = "error"


LLMEvent = TextDelta | ToolCallDelta | ToolCallComplete | Usage | Done | ErrorEvent


class LLMAdapter(Protocol):
    async def stream_chat(self, req: ChatRequest) -> AsyncIterator[LLMEvent]: ...
    async def list_models(self) -> list[ModelInfo]: ...
    async def test_connection(self) -> TestResult: ...


def map_http_status_error(status_code: int, body_text: str, api_key: str | None) -> ProviderError:
    """Map an upstream HTTP status code into a normalized ProviderError."""
    safe_snippet = scrub_secret(body_text.strip()[:200], api_key) if body_text else ""
    if status_code in (401, 403):
        return ProviderError(
            "provider_unauthorized",
            f"Authentication failed (HTTP {status_code}). Check the provider API key.",
            status_code=status_code,
        )
    if status_code == 404:
        return ProviderError(
            "model_not_found",
            "Requested model or endpoint was not found (HTTP 404).",
            status_code=status_code,
        )
    if status_code == 429:
        return ProviderError(
            "rate_limited",
            "Provider rate limit exceeded (HTTP 429).",
            status_code=status_code,
        )
    if status_code >= 500:
        return ProviderError(
            "provider_error",
            f"Provider returned server error (HTTP {status_code}).",
            status_code=status_code,
        )
    detail = f"Provider rejected request (HTTP {status_code})."
    if safe_snippet:
        detail = f"{detail} {safe_snippet}"
    return ProviderError("provider_error", detail, status_code=status_code)
