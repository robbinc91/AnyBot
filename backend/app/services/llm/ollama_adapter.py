"""Ollama native API adapter (/api/tags, /api/chat NDJSON streaming)."""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.ssrf import SSRFBlockedError
from app.services.llm.types import (
    ChatMessage,
    ChatRequest,
    Done,
    ErrorEvent,
    LLMEvent,
    ModelInfo,
    ProviderError,
    SSRFValidator,
    TestResult,
    TextDelta,
    ToolCallComplete,
    Usage,
    map_http_status_error,
    scrub_secret,
)
from app.services.llm.vision import supports_vision


def _format_ollama_message(msg: ChatMessage) -> dict[str, Any]:
    images: list[str] = []
    if isinstance(msg.content, str):
        text_content = msg.content
    else:
        text_parts: list[str] = []
        for part in msg.content:
            if part.type == "text" and part.text is not None:
                text_parts.append(part.text)
            elif part.type == "image" and part.data:
                images.append(part.data)
            elif part.type == "tool_result" and part.content is not None:
                text_parts.append(part.content)
        text_content = "\n".join(text_parts)

    payload: dict[str, Any] = {"role": msg.role, "content": text_content}
    if images:
        payload["images"] = images
    if msg.role == "assistant" and msg.tool_calls:
        formatted_calls: list[dict[str, Any]] = []
        for tc in msg.tool_calls:
            if tc.get("type") == "function" and isinstance(tc.get("function"), dict):
                fn = tc["function"]
                tc_name = str(fn.get("name") or "")
                raw_args = fn.get("arguments", {})
            else:
                tc_name = str(tc.get("name") or "")
                raw_args = tc.get("arguments", {})
            if isinstance(raw_args, str):
                try:
                    args_dict = json.loads(raw_args) if raw_args.strip() else {}
                except ValueError:
                    args_dict = {}
            else:
                args_dict = raw_args if isinstance(raw_args, dict) else {}
            formatted_calls.append({"function": {"name": tc_name, "arguments": args_dict}})
        payload["tool_calls"] = formatted_calls
    return payload


class OllamaAdapter:
    """Async adapter for Ollama's native REST + NDJSON API."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        extra_config: dict[str, Any] | None = None,
        timeout: float = 20.0,
        ssrf_validator: SSRFValidator | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.extra_config = extra_config or {}
        self.timeout = timeout
        self.ssrf_validator = ssrf_validator
        self.transport = transport

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        extra_headers = self.extra_config.get("headers")
        if isinstance(extra_headers, dict):
            for k, v in extra_headers.items():
                if isinstance(k, str) and isinstance(v, str):
                    headers[k] = v
        return headers

    async def _validated_base_url(self) -> str:
        if self.ssrf_validator is None:
            return self.base_url
        try:
            return (await self.ssrf_validator(self.base_url)).rstrip("/")
        except SSRFBlockedError as exc:
            raise ProviderError("ssrf_blocked", str(exc)) from exc

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout, connect=min(self.timeout, 10.0)),
            follow_redirects=False,
            transport=self.transport,
        )

    async def list_models(self) -> list[ModelInfo]:
        base = await self._validated_base_url()
        url = f"{base}/api/tags"
        try:
            async with self._client() as client:
                resp = await client.get(url, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "provider_unreachable",
                "Ollama timed out while listing models.",
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                "provider_unreachable",
                scrub_secret(f"Could not reach Ollama: {type(exc).__name__}.", self.api_key),
            ) from exc

        if resp.is_redirect:
            raise ProviderError(
                "ssrf_blocked",
                "Provider returned a redirect, which is blocked for security.",
            )
        if resp.status_code >= 400:
            raise map_http_status_error(resp.status_code, resp.text, self.api_key)

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError(
                "invalid_response",
                "Ollama returned invalid JSON for /api/tags.",
            ) from exc

        raw_models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(raw_models, list):
            raise ProviderError(
                "invalid_response",
                "Ollama response did not include a models list.",
            )

        models: list[ModelInfo] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = item.get("name") or item.get("model")
            if not isinstance(model_id, str) or not model_id.strip():
                continue
            models.append(
                ModelInfo(
                    id=model_id,
                    name=model_id,
                    supports_vision=supports_vision("ollama", model_id, self.extra_config),
                )
            )
        return models

    async def test_connection(self) -> TestResult:
        start = time.perf_counter()
        try:
            models = await self.list_models()
            latency_ms = int((time.perf_counter() - start) * 1000)
            return TestResult(ok=True, models=models, latency_ms=latency_ms)
        except ProviderError as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            return TestResult(
                ok=False,
                latency_ms=latency_ms,
                error=scrub_secret(exc.message, self.api_key),
                error_code=exc.code,
            )
        except Exception as exc:  # noqa: BLE001
            latency_ms = int((time.perf_counter() - start) * 1000)
            return TestResult(
                ok=False,
                latency_ms=latency_ms,
                error=scrub_secret(
                    f"Unexpected error while testing provider: {type(exc).__name__}.",
                    self.api_key,
                ),
                error_code="provider_error",
            )

    async def stream_chat(self, req: ChatRequest) -> AsyncIterator[LLMEvent]:
        try:
            base = await self._validated_base_url()
        except ProviderError as exc:
            yield ErrorEvent(code=exc.code, message=exc.message)
            return

        body: dict[str, Any] = {
            "model": req.model,
            "messages": [_format_ollama_message(m) for m in req.messages],
            "stream": True,
        }
        options: dict[str, Any] = {}
        if req.temperature is not None:
            options["temperature"] = req.temperature
        if req.max_tokens is not None:
            options["num_predict"] = req.max_tokens
        if options:
            body["options"] = options
        if req.tools:
            body["tools"] = req.tools

        url = f"{base}/api/chat"
        prompt_tokens = 0
        completion_tokens = 0
        finish_reason: str | None = None

        try:
            async with self._client() as client:
                async with client.stream("POST", url, headers=self._headers(), json=body) as resp:
                    if resp.is_redirect:
                        yield ErrorEvent(
                            code="ssrf_blocked",
                            message="Provider returned a redirect, which is blocked for security.",
                        )
                        return
                    if resp.status_code >= 400:
                        raw_err = (await resp.aread()).decode("utf-8", errors="replace")
                        err = map_http_status_error(resp.status_code, raw_err, self.api_key)
                        yield ErrorEvent(code=err.code, message=err.message)
                        return

                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk = json.loads(line)
                        except ValueError:
                            continue

                        if chunk.get("error"):
                            yield ErrorEvent(
                                code="provider_error",
                                message=scrub_secret(str(chunk["error"]), self.api_key),
                            )
                            return

                        message = chunk.get("message") or {}
                        content = message.get("content")
                        if isinstance(content, str) and content:
                            yield TextDelta(text=content)

                        for idx, tc in enumerate(message.get("tool_calls") or []):
                            fn = tc.get("function") or {}
                            yield ToolCallComplete(
                                id=str(tc.get("id") or f"ollama_call_{idx}"),
                                name=str(fn.get("name") or ""),
                                arguments=fn.get("arguments") or {},
                            )

                        if chunk.get("done"):
                            prompt_tokens = int(chunk.get("prompt_eval_count") or 0)
                            completion_tokens = int(chunk.get("eval_count") or 0)
                            finish_reason = str(chunk.get("done_reason") or "stop")
                            break
        except httpx.TimeoutException:
            yield ErrorEvent(code="provider_unreachable", message="Ollama request timed out.")
            return
        except httpx.RequestError as exc:
            yield ErrorEvent(
                code="provider_unreachable",
                message=scrub_secret(
                    f"Could not reach Ollama: {type(exc).__name__}.", self.api_key
                ),
            )
            return

        if prompt_tokens or completion_tokens:
            yield Usage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
            )
        yield Done(finish_reason=finish_reason)
