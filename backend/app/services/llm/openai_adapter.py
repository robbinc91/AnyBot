"""OpenAI Chat Completions adapter (serves openai, xai, and openai-compatible)."""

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
    ToolCallDelta,
    Usage,
    map_http_status_error,
    scrub_secret,
)
from app.services.llm.vision import supports_vision


def _format_openai_message(msg: ChatMessage) -> dict[str, Any]:
    if msg.role == "tool":
        content_text = (
            msg.content
            if isinstance(msg.content, str)
            else "".join(p.text or p.content or "" for p in msg.content)
        )
        out: dict[str, Any] = {"role": "tool", "content": content_text}
        if msg.tool_call_id:
            out["tool_call_id"] = msg.tool_call_id
        return out

    if isinstance(msg.content, str):
        payload: dict[str, Any] = {"role": msg.role, "content": msg.content}
    else:
        parts: list[dict[str, Any]] = []
        for part in msg.content:
            if part.type == "text":
                parts.append({"type": "text", "text": part.text or ""})
            elif part.type == "image" and part.data and part.media_type:
                data_url = f"data:{part.media_type};base64,{part.data}"
                parts.append({"type": "image_url", "image_url": {"url": data_url}})
            elif part.type == "tool_result":
                parts.append({"type": "text", "text": part.content or ""})
        payload = {"role": msg.role, "content": parts}

    if msg.role == "assistant" and msg.tool_calls:
        normalized_calls: list[dict[str, Any]] = []
        for idx, tc in enumerate(msg.tool_calls):
            if tc.get("type") == "function" and isinstance(tc.get("function"), dict):
                fn = tc["function"]
                raw_args = fn.get("arguments", "{}")
                args_str = raw_args if isinstance(raw_args, str) else json.dumps(raw_args or {})
                normalized_calls.append(
                    {
                        "id": str(tc.get("id") or f"call_{idx}"),
                        "type": "function",
                        "function": {"name": str(fn.get("name") or ""), "arguments": args_str},
                    }
                )
            else:
                raw_args = tc.get("arguments", {})
                args_str = raw_args if isinstance(raw_args, str) else json.dumps(raw_args or {})
                normalized_calls.append(
                    {
                        "id": str(tc.get("id") or f"call_{idx}"),
                        "type": "function",
                        "function": {"name": str(tc.get("name") or ""), "arguments": args_str},
                    }
                )
        payload["tool_calls"] = normalized_calls
    return payload


def _parse_json_object(raw: str) -> dict[str, Any] | str:
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else raw
    except ValueError:
        return raw


class OpenAICompatibleAdapter:
    """Async adapter for OpenAI, xAI, and generic OpenAI-compatible servers."""

    def __init__(
        self,
        *,
        provider_type: str,
        base_url: str,
        api_key: str | None = None,
        extra_config: dict[str, Any] | None = None,
        timeout: float = 20.0,
        ssrf_validator: SSRFValidator | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider_type = provider_type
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
        url = f"{base}/models"
        try:
            async with self._client() as client:
                resp = await client.get(url, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "provider_unreachable",
                "Provider timed out while listing models.",
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                "provider_unreachable",
                scrub_secret(f"Could not reach provider: {type(exc).__name__}.", self.api_key),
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
                "Provider returned invalid JSON for model list.",
            ) from exc

        raw_models = data.get("data") if isinstance(data, dict) else None
        if not isinstance(raw_models, list):
            raise ProviderError(
                "invalid_response",
                "Provider response did not include a model list.",
            )

        models: list[ModelInfo] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = item.get("id")
            if not isinstance(model_id, str) or not model_id.strip():
                continue
            name = item.get("name")
            display = name if isinstance(name, str) and name.strip() else model_id
            models.append(
                ModelInfo(
                    id=model_id,
                    name=display,
                    supports_vision=supports_vision(
                        self.provider_type, model_id, self.extra_config
                    ),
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

        url = f"{base}/chat/completions"
        body: dict[str, Any] = {
            "model": req.model,
            "messages": [_format_openai_message(m) for m in req.messages],
            "stream": True,
        }
        if req.temperature is not None:
            body["temperature"] = req.temperature
        if req.max_tokens is not None:
            body["max_tokens"] = req.max_tokens
        if req.tools:
            body["tools"] = req.tools
        if req.tool_choice is not None:
            body["tool_choice"] = req.tool_choice

        tool_acc: dict[int, dict[str, str]] = {}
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
                        if not line or line.startswith(":"):
                            continue
                        if not line.startswith("data:"):
                            continue
                        payload_str = line[5:].strip()
                        if payload_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(payload_str)
                        except ValueError:
                            continue

                        if isinstance(chunk, dict) and chunk.get("error"):
                            msg = str(chunk["error"].get("message", "Provider streaming error."))
                            yield ErrorEvent(
                                code="provider_error",
                                message=scrub_secret(msg, self.api_key),
                            )
                            return

                        usage = chunk.get("usage")
                        if isinstance(usage, dict):
                            pt = int(usage.get("prompt_tokens") or 0)
                            ct = int(usage.get("completion_tokens") or 0)
                            tt = int(usage.get("total_tokens") or (pt + ct))
                            yield Usage(prompt_tokens=pt, completion_tokens=ct, total_tokens=tt)

                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0]
                        if choice.get("finish_reason"):
                            finish_reason = str(choice["finish_reason"])
                        delta = choice.get("delta") or {}

                        text_piece = delta.get("content")
                        if isinstance(text_piece, str) and text_piece:
                            yield TextDelta(text=text_piece)

                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0))
                            acc = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                acc["id"] = str(tc["id"])
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                acc["name"] += str(fn["name"])
                            arg_delta = str(fn.get("arguments") or "")
                            if arg_delta:
                                acc["arguments"] += arg_delta
                            yield ToolCallDelta(
                                index=idx,
                                id=tc.get("id"),
                                name=fn.get("name"),
                                arguments_delta=arg_delta,
                            )
        except httpx.TimeoutException:
            yield ErrorEvent(code="provider_unreachable", message="Provider request timed out.")
            return
        except httpx.RequestError as exc:
            yield ErrorEvent(
                code="provider_unreachable",
                message=scrub_secret(
                    f"Could not reach provider: {type(exc).__name__}.", self.api_key
                ),
            )
            return

        for idx in sorted(tool_acc):
            acc = tool_acc[idx]
            yield ToolCallComplete(
                id=acc["id"] or f"call_{idx}",
                name=acc["name"],
                arguments=_parse_json_object(acc["arguments"]),
            )
        yield Done(finish_reason=finish_reason)
