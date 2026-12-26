"""Anthropic Messages API adapter (streaming + model listing)."""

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

ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MAX_TOKENS = 4096


def _convert_messages(messages: list[ChatMessage]) -> tuple[str | None, list[dict[str, Any]]]:
    system_parts: list[str] = []
    converted: list[dict[str, Any]] = []

    for msg in messages:
        if msg.role == "system":
            if isinstance(msg.content, str):
                system_parts.append(msg.content)
            else:
                system_parts.extend(p.text for p in msg.content if p.type == "text" and p.text)
            continue

        if msg.role == "tool":
            text_val = (
                msg.content
                if isinstance(msg.content, str)
                else "".join(p.text or p.content or "" for p in msg.content)
            )
            block = {
                "type": "tool_result",
                "tool_use_id": msg.tool_call_id or "",
                "content": text_val,
            }
            if (
                converted
                and converted[-1]["role"] == "user"
                and isinstance(converted[-1]["content"], list)
                and converted[-1]["content"]
                and all(b.get("type") == "tool_result" for b in converted[-1]["content"])
            ):
                converted[-1]["content"].append(block)
            else:
                converted.append({"role": "user", "content": [block]})
            continue

        blocks: list[dict[str, Any]] = []
        if isinstance(msg.content, str):
            if msg.content:
                blocks.append({"type": "text", "text": msg.content})
        else:
            for part in msg.content:
                if part.type == "text" and part.text is not None:
                    blocks.append({"type": "text", "text": part.text})
                elif part.type == "image" and part.data and part.media_type:
                    blocks.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": part.media_type,
                                "data": part.data,
                            },
                        }
                    )
                elif part.type == "tool_result":
                    blocks.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": part.tool_call_id or "",
                            "content": part.content or "",
                            "is_error": part.is_error,
                        }
                    )

        if msg.role == "assistant" and msg.tool_calls:
            for tc in msg.tool_calls:
                if tc.get("type") == "function" and isinstance(tc.get("function"), dict):
                    fn = tc["function"]
                    tc_name = str(fn.get("name") or "")
                    args = fn.get("arguments", {})
                else:
                    tc_name = str(tc.get("name") or "")
                    args = tc.get("arguments", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args) if args.strip() else {}
                    except ValueError:
                        args = {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(tc.get("id") or ""),
                        "name": tc_name,
                        "input": args if isinstance(args, dict) else {},
                    }
                )

        if blocks:
            converted.append({"role": msg.role, "content": blocks})

    system_text = "\n\n".join(p for p in system_parts if p) or None
    return system_text, converted


def _convert_tool_choice(tool_choice: str | dict[str, Any]) -> dict[str, Any] | None:
    if isinstance(tool_choice, str):
        if tool_choice == "auto":
            return {"type": "auto"}
        if tool_choice == "required":
            return {"type": "any"}
        return None
    if isinstance(tool_choice, dict):
        if tool_choice.get("type") == "function" and isinstance(tool_choice.get("function"), dict):
            name = tool_choice["function"].get("name")
            if isinstance(name, str) and name:
                return {"type": "tool", "name": name}
        return tool_choice
    return None


def _convert_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for tool in tools:
        fn = tool.get("function") if tool.get("type") == "function" else tool
        if not isinstance(fn, dict) or not fn.get("name"):
            continue
        entry: dict[str, Any] = {
            "name": fn["name"],
            "description": fn.get("description", ""),
            "input_schema": fn.get("parameters")
            or fn.get("input_schema")
            or {"type": "object", "properties": {}},
        }
        converted.append(entry)
    return converted


class AnthropicAdapter:
    """Async adapter for Anthropic's Messages API."""

    def __init__(
        self,
        *,
        base_url: str = "https://api.anthropic.com",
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
        version = self.extra_config.get("anthropic_version") or ANTHROPIC_VERSION
        headers: dict[str, str] = {
            "Accept": "application/json",
            "anthropic-version": str(version),
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key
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
        url = f"{base}/v1/models"
        try:
            async with self._client() as client:
                resp = await client.get(url, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "provider_unreachable",
                "Anthropic timed out while listing models.",
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                "provider_unreachable",
                scrub_secret(f"Could not reach Anthropic: {type(exc).__name__}.", self.api_key),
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
                "Anthropic returned invalid JSON for model list.",
            ) from exc

        raw_models = data.get("data") if isinstance(data, dict) else None
        if not isinstance(raw_models, list):
            raise ProviderError(
                "invalid_response",
                "Anthropic response did not include a model list.",
            )

        models: list[ModelInfo] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = item.get("id")
            if not isinstance(model_id, str) or not model_id.strip():
                continue
            display = item.get("display_name") or item.get("name") or model_id
            models.append(
                ModelInfo(
                    id=model_id,
                    name=str(display),
                    supports_vision=supports_vision("anthropic", model_id, self.extra_config),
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

        system_text, messages = _convert_messages(req.messages)
        body: dict[str, Any] = {
            "model": req.model,
            "messages": messages,
            "max_tokens": req.max_tokens or DEFAULT_MAX_TOKENS,
            "stream": True,
        }
        if system_text:
            body["system"] = system_text
        if req.temperature is not None:
            body["temperature"] = req.temperature
        if req.tools:
            body["tools"] = _convert_tools(req.tools)
            if req.tool_choice is not None:
                converted_choice = _convert_tool_choice(req.tool_choice)
                if converted_choice is not None:
                    body["tool_choice"] = converted_choice

        url = f"{base}/v1/messages"
        current_event = ""
        prompt_tokens = 0
        completion_tokens = 0
        finish_reason: str | None = None
        active_tools: dict[int, dict[str, str]] = {}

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
                        if not line:
                            continue
                        if line.startswith("event:"):
                            current_event = line[6:].strip()
                            continue
                        if not line.startswith("data:"):
                            continue
                        try:
                            data = json.loads(line[5:].strip())
                        except ValueError:
                            continue

                        event_type = data.get("type") or current_event

                        if event_type == "error":
                            err_obj = data.get("error") or {}
                            msg = str(err_obj.get("message", "Anthropic streaming error."))
                            yield ErrorEvent(
                                code="provider_error",
                                message=scrub_secret(msg, self.api_key),
                            )
                            return

                        if event_type == "message_start":
                            usage = (data.get("message") or {}).get("usage") or {}
                            prompt_tokens = int(usage.get("input_tokens") or 0)
                        elif event_type == "content_block_start":
                            idx = int(data.get("index", 0))
                            block = data.get("content_block") or {}
                            if block.get("type") == "tool_use":
                                active_tools[idx] = {
                                    "id": str(block.get("id") or f"toolu_{idx}"),
                                    "name": str(block.get("name") or ""),
                                    "arguments": "",
                                }
                        elif event_type == "content_block_delta":
                            idx = int(data.get("index", 0))
                            delta = data.get("delta") or {}
                            if delta.get("type") == "text_delta":
                                piece = delta.get("text")
                                if isinstance(piece, str) and piece:
                                    yield TextDelta(text=piece)
                            elif delta.get("type") == "input_json_delta":
                                partial = str(delta.get("partial_json") or "")
                                if idx in active_tools:
                                    active_tools[idx]["arguments"] += partial
                                    yield ToolCallDelta(
                                        index=idx,
                                        id=active_tools[idx]["id"],
                                        name=active_tools[idx]["name"],
                                        arguments_delta=partial,
                                    )
                        elif event_type == "content_block_stop":
                            idx = int(data.get("index", 0))
                            tc = active_tools.pop(idx, None)
                            if tc is not None:
                                raw_args = tc["arguments"]
                                try:
                                    parsed = json.loads(raw_args) if raw_args else {}
                                except ValueError:
                                    parsed = raw_args
                                yield ToolCallComplete(
                                    id=tc["id"],
                                    name=tc["name"],
                                    arguments=parsed if isinstance(parsed, dict) else raw_args,
                                )
                        elif event_type == "message_delta":
                            delta = data.get("delta") or {}
                            if delta.get("stop_reason"):
                                finish_reason = str(delta["stop_reason"])
                            usage = data.get("usage") or {}
                            if "output_tokens" in usage:
                                completion_tokens = int(usage.get("output_tokens") or 0)
                        elif event_type == "message_stop":
                            break
        except httpx.TimeoutException:
            yield ErrorEvent(code="provider_unreachable", message="Anthropic request timed out.")
            return
        except httpx.RequestError as exc:
            yield ErrorEvent(
                code="provider_unreachable",
                message=scrub_secret(
                    f"Could not reach Anthropic: {type(exc).__name__}.", self.api_key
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
