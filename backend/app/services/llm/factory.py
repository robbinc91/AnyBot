"""Factory for constructing LLM provider adapters."""

from typing import Any

import httpx

from app.core.ssrf import validate_provider_base_url
from app.services.llm.anthropic_adapter import AnthropicAdapter
from app.services.llm.ollama_adapter import OllamaAdapter
from app.services.llm.openai_adapter import OpenAICompatibleAdapter
from app.services.llm.types import LLMAdapter, SSRFValidator

DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "xai": "https://api.x.ai/v1",
}


def resolve_base_url(provider_type: str, base_url: str | None) -> str:
    cleaned = (base_url or "").strip().rstrip("/")
    if cleaned:
        return cleaned
    default = DEFAULT_BASE_URLS.get(provider_type)
    if default:
        return default
    raise ValueError(f"base_url is required for provider type '{provider_type}'.")


def build_adapter(
    *,
    provider_type: str,
    base_url: str | None,
    api_key: str | None = None,
    extra_config: dict[str, Any] | None = None,
    timeout: float = 20.0,
    allow_private: bool = False,
    ssrf_validator: SSRFValidator | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> LLMAdapter:
    """Build the appropriate async adapter with SSRF validation bound in."""
    effective_base_url = resolve_base_url(provider_type, base_url)
    validator = ssrf_validator
    if validator is None:

        async def _default_validator(url: str) -> str:
            return await validate_provider_base_url(url, allow_private=allow_private)

        validator = _default_validator

    if provider_type in ("openai", "xai", "openai-compatible"):
        return OpenAICompatibleAdapter(
            provider_type=provider_type,
            base_url=effective_base_url,
            api_key=api_key,
            extra_config=extra_config,
            timeout=timeout,
            ssrf_validator=validator,
            transport=transport,
        )
    if provider_type == "anthropic":
        return AnthropicAdapter(
            base_url=effective_base_url,
            api_key=api_key,
            extra_config=extra_config,
            timeout=timeout,
            ssrf_validator=validator,
            transport=transport,
        )
    if provider_type == "ollama":
        return OllamaAdapter(
            base_url=effective_base_url,
            api_key=api_key,
            extra_config=extra_config,
            timeout=timeout,
            ssrf_validator=validator,
            transport=transport,
        )
    raise ValueError(f"Unsupported provider type: {provider_type}")
