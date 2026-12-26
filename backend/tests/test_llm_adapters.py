"""Unit tests for all 5 LLM provider adapters and the curated vision matcher."""

import json

import httpx

from app.services.llm import (
    ChatMessage,
    ChatRequest,
    ContentPart,
    Done,
    ErrorEvent,
    TextDelta,
    ToolCallComplete,
    Usage,
    build_adapter,
    supports_vision,
)


def _sse_body(events: list[str]) -> bytes:
    return "".join(events).encode("utf-8")


async def _collect(adapter, req: ChatRequest):
    return [ev async for ev in adapter.stream_chat(req)]


async def test_openai_xai_compat_adapters_stream_and_headers():
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gpt-4o"}, {"id": "o3-mini"}]})
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            user_content = body["messages"][0]["content"]
            assert any(p.get("type") == "image_url" for p in user_content)
            tc1 = {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_1",
                                    "function": {"name": "get_time", "arguments": '{"tz":'},
                                }
                            ]
                        }
                    }
                ]
            }
            tc2 = {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [{"index": 0, "function": {"arguments": '"UTC"}'}}]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            }
            sse = _sse_body(
                [
                    'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n',
                    'data: {"choices":[{"delta":{"content":"world"}}]}\n\n',
                    f"data: {json.dumps(tc1)}\n\n",
                    f"data: {json.dumps(tc2)}\n\n",
                    f"data: {json.dumps({'choices': [], 'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}})}\n\n",  # noqa: E501
                    "data: [DONE]\n\n",
                ]
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    req = ChatRequest(
        model="gpt-4o",
        messages=[
            ChatMessage(
                role="user",
                content=[
                    ContentPart(type="text", text="Describe this"),
                    ContentPart(type="image", media_type="image/png", data="AAAA"),
                ],
            )
        ],
    )

    for ptype, base_url, api_key, expected_host in [
        ("openai", None, "sk-openai-test", "api.openai.com"),
        ("xai", None, "xai-key-test", "api.x.ai"),
        ("openai-compatible", "http://127.0.0.1:8001/v1", None, "127.0.0.1"),
    ]:
        adapter = build_adapter(
            provider_type=ptype,
            base_url=base_url,
            api_key=api_key,
            allow_private=True,
            transport=transport,
        )
        res = await adapter.test_connection()
        assert res.ok is True
        assert [m.id for m in res.models] == ["gpt-4o", "o3-mini"]
        assert seen_requests[-1].url.host == expected_host
        if api_key:
            assert seen_requests[-1].headers["Authorization"] == f"Bearer {api_key}"
        else:
            assert "Authorization" not in seen_requests[-1].headers

        events = await _collect(adapter, req)
        texts = "".join(e.text for e in events if isinstance(e, TextDelta))
        assert texts == "Hello world"
        tool_calls = [e for e in events if isinstance(e, ToolCallComplete)]
        assert len(tool_calls) == 1
        assert tool_calls[0].id == "call_1"
        assert tool_calls[0].name == "get_time"
        assert tool_calls[0].arguments == {"tz": "UTC"}
        usages = [e for e in events if isinstance(e, Usage)]
        assert usages[-1].total_tokens == 15
        assert isinstance(events[-1], Done)
        assert events[-1].finish_reason == "tool_calls"


async def test_anthropic_adapter_stream_and_headers():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = dict(request.headers)
        if request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={
                    "data": [{"id": "claude-sonnet-4-20250514", "display_name": "Claude Sonnet 4"}]
                },
            )
        if request.url.path == "/v1/messages":
            body = json.loads(request.content.decode("utf-8"))
            seen["body"] = body
            delta_json = {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": '{"q":"anybot"}'},
            }
            sse = _sse_body(
                [
                    "event: message_start\n",
                    'data: {"type":"message_start","message":{"usage":{"input_tokens":12}}}\n\n',
                    "event: content_block_delta\n",
                    f"data: {json.dumps({'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': 'Hi '}})}\n\n",  # noqa: E501
                    "event: content_block_delta\n",
                    f"data: {json.dumps({'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': 'there!'}})}\n\n",  # noqa: E501
                    "event: content_block_start\n",
                    f"data: {json.dumps({'type': 'content_block_start', 'index': 1, 'content_block': {'type': 'tool_use', 'id': 'toolu_1', 'name': 'search'}})}\n\n",  # noqa: E501
                    "event: content_block_delta\n",
                    f"data: {json.dumps(delta_json)}\n\n",
                    "event: content_block_stop\n",
                    'data: {"type":"content_block_stop","index":1}\n\n',
                    "event: message_delta\n",
                    f"data: {json.dumps({'type': 'message_delta', 'delta': {'stop_reason': 'tool_use'}, 'usage': {'output_tokens': 9}})}\n\n",  # noqa: E501
                    "event: message_stop\n",
                    'data: {"type":"message_stop"}\n\n',
                ]
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse)
        return httpx.Response(404)

    adapter = build_adapter(
        provider_type="anthropic",
        base_url=None,
        api_key="sk-ant-secret",
        transport=httpx.MockTransport(handler),
    )
    res = await adapter.test_connection()
    assert res.ok is True
    assert res.models[0].supports_vision is True
    assert seen["headers"]["x-api-key"] == "sk-ant-secret"
    assert "anthropic-version" in seen["headers"]

    events = await _collect(
        adapter,
        ChatRequest(
            model="claude-sonnet-4-20250514",
            messages=[
                ChatMessage(role="system", content="Be concise."),
                ChatMessage(
                    role="user",
                    content=[
                        ContentPart(type="text", text="What is this?"),
                        ContentPart(type="image", media_type="image/jpeg", data="BBBB"),
                    ],
                ),
            ],
        ),
    )
    assert seen["body"]["system"] == "Be concise."
    img_block = seen["body"]["messages"][0]["content"][1]
    assert img_block["type"] == "image"
    assert img_block["source"]["type"] == "base64"
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hi there!"
    tcs = [e for e in events if isinstance(e, ToolCallComplete)]
    assert tcs[0].id == "toolu_1"
    assert tcs[0].arguments == {"q": "anybot"}
    assert [e for e in events if isinstance(e, Usage)][-1].total_tokens == 21
    assert isinstance(events[-1], Done) and events[-1].finish_reason == "tool_use"


async def test_ollama_adapter_ndjson_and_images():
    seen_body: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "llava:latest"}, {"name": "llama3.2:3b"}]},
            )
        if request.url.path == "/api/chat":
            seen_body.update(json.loads(request.content.decode("utf-8")))
            lines = [
                json.dumps({"message": {"role": "assistant", "content": "Local "}, "done": False}),
                json.dumps({"message": {"role": "assistant", "content": "reply"}, "done": False}),
                json.dumps(
                    {
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "done_reason": "stop",
                        "prompt_eval_count": 8,
                        "eval_count": 4,
                    }
                ),
            ]
            return httpx.Response(200, content=("\n".join(lines) + "\n").encode("utf-8"))
        return httpx.Response(404)

    adapter = build_adapter(
        provider_type="ollama",
        base_url="http://127.0.0.1:11434",
        allow_private=True,
        transport=httpx.MockTransport(handler),
    )
    res = await adapter.test_connection()
    assert res.ok is True
    assert {m.id: m.supports_vision for m in res.models} == {
        "llava:latest": True,
        "llama3.2:3b": False,
    }

    events = await _collect(
        adapter,
        ChatRequest(
            model="llava:latest",
            messages=[
                ChatMessage(
                    role="user",
                    content=[
                        ContentPart(type="text", text="Check"),
                        ContentPart(type="image", media_type="image/png", data="IMGDATA"),
                    ],
                )
            ],
        ),
    )
    assert seen_body["messages"][0]["images"] == ["IMGDATA"]
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Local reply"
    assert [e for e in events if isinstance(e, Usage)][-1].total_tokens == 12
    assert isinstance(events[-1], Done) and events[-1].finish_reason == "stop"


async def test_adapter_error_normalization_and_redirect_blocking():
    def redirect_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data"})

    redir_adapter = build_adapter(
        provider_type="openai-compatible",
        base_url="https://example.com/v1",
        transport=httpx.MockTransport(redirect_handler),
    )
    redir_res = await redir_adapter.test_connection()
    assert redir_res.ok is False
    assert redir_res.error_code == "ssrf_blocked"

    def err_500_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="internal boom")

    err_adapter = build_adapter(
        provider_type="openai",
        base_url=None,
        api_key="sk-secret-value",
        transport=httpx.MockTransport(err_500_handler),
    )
    events = await _collect(
        err_adapter,
        ChatRequest(model="gpt-4o", messages=[ChatMessage(role="user", content="hi")]),
    )
    assert isinstance(events[0], ErrorEvent)
    assert events[0].code == "provider_error"

    def bad_json_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    bad_json_adapter = build_adapter(
        provider_type="openai",
        base_url=None,
        transport=httpx.MockTransport(bad_json_handler),
    )
    bad_json_res = await bad_json_adapter.test_connection()
    assert bad_json_res.ok is False
    assert bad_json_res.error_code == "invalid_response"

    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out")

    to_adapter = build_adapter(
        provider_type="ollama",
        base_url="http://127.0.0.1:11434",
        allow_private=True,
        transport=httpx.MockTransport(timeout_handler),
    )
    to_res = await to_adapter.test_connection()
    assert to_res.ok is False
    assert to_res.error_code == "provider_unreachable"


def test_vision_capability_matcher_and_overrides():
    # OpenAI
    assert supports_vision("openai", "gpt-4o") is True
    assert supports_vision("openai", "gpt-4o-mini") is True
    assert supports_vision("openai", "gpt-4.1") is True
    assert supports_vision("openai", "gpt-3.5-turbo") is False
    assert supports_vision("openai", "text-embedding-3-small") is False
    assert supports_vision("openai", "o3-mini") is False

    # Anthropic
    assert supports_vision("anthropic", "claude-sonnet-4-20250514") is True
    assert supports_vision("anthropic", "claude-3-5-sonnet-20241022") is True
    assert supports_vision("anthropic", "claude-2.1") is False

    # xAI
    assert supports_vision("xai", "grok-2-vision-1212") is True
    assert supports_vision("xai", "grok-4") is True
    assert supports_vision("xai", "grok-2-1212") is False

    # Ollama
    assert supports_vision("ollama", "llava:13b") is True
    assert supports_vision("ollama", "llama3.2-vision:latest") is True
    assert supports_vision("ollama", "qwen2.5-vl:7b") is True
    assert supports_vision("ollama", "mistral:7b") is False

    # Overrides via extra_config
    assert supports_vision("ollama", "custom-model", {"vision_models": ["custom-*"]}) is True
    assert supports_vision("openai", "gpt-4o", {"non_vision_models": ["gpt-4o"]}) is False
    assert supports_vision("openai-compatible", "my-vlm", {"supports_vision": True}) is True
    assert supports_vision("openai-compatible", "gpt-4o", {"supports_vision": False}) is False
