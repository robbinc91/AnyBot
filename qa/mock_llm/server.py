"""Multi-provider mock LLM HTTP/SSE server for AnyBot M1 QA verification.

Supports:
  - OpenAI / xAI / OpenAI-compatible: GET /v1/models, POST /v1/chat/completions
  - Anthropic:                        GET /v1/models, POST /v1/messages
  - Ollama:                           GET /api/tags,  POST /api/chat
  - QA inspection:                    GET /_qa/requests, DELETE /_qa/requests, GET /_qa/health
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_lock = threading.Lock()
_recorded_requests: list[dict[str, Any]] = []

MARKDOWN_REPLY = """# QA Markdown Test

Here is a list:
- Alpha item
- Beta item

| Col A | Col B |
| :--- | :--- |
| 1 | ok |

Inline `const x = 42;` and a fenced block:

```python
def greet(name: str) -> str:
    return f"hello {name}"
```
"""

SLOW_TOKENS = [f"tok{i} " for i in range(1, 51)]


def _extract_last_user_text(messages: list[dict[str, Any]]) -> str:
    for msg in reversed(messages):
        if msg.get("role") != "user":
            continue
        content = msg.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for p in content:
                if isinstance(p, dict) and p.get("type") == "text":
                    parts.append(str(p.get("text", "")))
            return " ".join(parts)
    return ""


def _has_image(messages: list[dict[str, Any]]) -> bool:
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for p in content:
                if isinstance(p, dict) and p.get("type") in {"image_url", "image"}:
                    return True
        if msg.get("images"):
            return True
    return False


def _choose_reply(messages: list[dict[str, Any]], system: str = "") -> tuple[list[str], bool]:
    prompt = _extract_last_user_text(messages)
    if "[slow]" in prompt:
        return SLOW_TOKENS, True
    if "[markdown]" in prompt:
        # Chunk across several SSE events.
        chunks = [MARKDOWN_REPLY[i : i + 24] for i in range(0, len(MARKDOWN_REPLY), 24)]
        return chunks, False
    if "[echo-request]" in prompt:
        summary = json.dumps(
            {
                "has_image": _has_image(messages),
                "system_preview": system[:120],
                "user_text_preview": prompt[:600],
                "message_count": len(messages),
            }
        )
        return [summary], False
    return ["Hello ", "from ", "mock ", "LLM! ", f"(echo: {prompt[:60]})"], False


class MockLLMHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Keep container logs concise and free of API keys.
        print(f"[mock-llm] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def _send_json(self, code: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _check_auth(self) -> bool:
        auth = self.headers.get("Authorization", "")
        x_api = self.headers.get("x-api-key", "")
        if "bad-key" in auth or "bad-key" in x_api:
            self._send_json(401, {"error": {"message": "Invalid API key"}})
            return False
        return True

    def _record(self, path: str, body: dict[str, Any]) -> None:
        with _lock:
            _recorded_requests.append(
                {
                    "path": path,
                    "ts": time.time(),
                    "model": body.get("model"),
                    "stream": body.get("stream"),
                    "has_image": _has_image(body.get("messages") or []),
                    "body": body,
                }
            )
            if len(_recorded_requests) > 100:
                del _recorded_requests[:-100]

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/_qa/health":
            self._send_json(200, {"ok": True})
            return
        if path == "/_qa/requests":
            with _lock:
                self._send_json(200, {"requests": list(_recorded_requests)})
            return
        if path.endswith("/v1/models") or path == "/models":
            if not self._check_auth():
                return
            self._send_json(
                200,
                {
                    "object": "list",
                    "data": [
                        {"id": "gpt-4o-mock", "object": "model", "display_name": "GPT-4o Mock"},
                        {"id": "gpt-3.5-text-only", "object": "model", "display_name": "Text Only Mock"},
                        {"id": "claude-3-5-sonnet-mock", "object": "model", "display_name": "Claude 3.5 Mock"},
                        {"id": "grok-2-vision-mock", "object": "model", "display_name": "Grok 2 Vision Mock"},
                    ],
                },
            )
            return
        if path.endswith("/api/tags"):
            self._send_json(
                200,
                {
                    "models": [
                        {"name": "llava:7b", "model": "llava:7b"},
                        {"name": "llama3:8b", "model": "llama3:8b"},
                    ]
                },
            )
            return
        self._send_json(404, {"error": "not found"})

    def do_DELETE(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/_qa/requests":
            with _lock:
                _recorded_requests.clear()
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if not self._check_auth():
            return
        body = self._read_json()
        self._record(path, body)
        messages = body.get("messages") or []
        if "[error]" in _extract_last_user_text(messages):
            self._send_json(500, {"error": {"message": "Simulated upstream LLM failure"}})
            return

        if path.endswith("/v1/chat/completions") or path == "/chat/completions":
            self._handle_openai(body)
            return
        if path.endswith("/v1/messages") or path == "/messages":
            self._handle_anthropic(body)
            return
        if path.endswith("/api/chat"):
            self._handle_ollama(body)
            return
        self._send_json(404, {"error": "not found"})

    def _stream_headers(self, content_type: str = "text/event-stream") -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

    def _handle_openai(self, body: dict[str, Any]) -> None:
        messages = body.get("messages") or []
        system = " ".join(
            str(m.get("content", "")) for m in messages if m.get("role") == "system"
        )
        tokens, slow = _choose_reply(messages, system)
        model = body.get("model") or "gpt-4o-mock"

        if not body.get("stream", False):
            self._send_json(
                200,
                {
                    "id": "chatcmpl-qa",
                    "object": "chat.completion",
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "".join(tokens)},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": len(tokens), "total_tokens": 10 + len(tokens)},
                },
            )
            return

        self._stream_headers("text/event-stream")
        try:
            for tok in tokens:
                chunk = {
                    "id": "chatcmpl-qa",
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": {"content": tok}, "finish_reason": None}],
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.18 if slow else 0.02)
            final = {
                "id": "chatcmpl-qa",
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": len(tokens), "total_tokens": 10 + len(tokens)},
            }
            self.wfile.write(f"data: {json.dumps(final)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_anthropic(self, body: dict[str, Any]) -> None:
        messages = body.get("messages") or []
        system = str(body.get("system") or "")
        tokens, slow = _choose_reply(messages, system)
        model = body.get("model") or "claude-3-5-sonnet-mock"

        if not body.get("stream", False):
            self._send_json(
                200,
                {
                    "id": "msg_qa",
                    "type": "message",
                    "role": "assistant",
                    "model": model,
                    "content": [{"type": "text", "text": "".join(tokens)}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 10, "output_tokens": len(tokens)},
                },
            )
            return

        self._stream_headers("text/event-stream")
        try:
            start = {
                "type": "message_start",
                "message": {"id": "msg_qa", "model": model, "usage": {"input_tokens": 10}},
            }
            self.wfile.write(f"event: message_start\ndata: {json.dumps(start)}\n\n".encode("utf-8"))
            self.wfile.flush()
            for tok in tokens:
                ev = {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": tok},
                }
                self.wfile.write(f"event: content_block_delta\ndata: {json.dumps(ev)}\n\n".encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.18 if slow else 0.02)
            delta = {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": len(tokens)}}
            self.wfile.write(f"event: message_delta\ndata: {json.dumps(delta)}\n\n".encode("utf-8"))
            self.wfile.write(b'event: message_stop\ndata: {"type":"message_stop"}\n\n')
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_ollama(self, body: dict[str, Any]) -> None:
        messages = body.get("messages") or []
        tokens, slow = _choose_reply(messages, "")
        model = body.get("model") or "llama3:8b"
        if not body.get("stream", True):
            self._send_json(
                200,
                {
                    "model": model,
                    "message": {"role": "assistant", "content": "".join(tokens)},
                    "done": True,
                },
            )
            return
        self._stream_headers("application/x-ndjson")
        try:
            for tok in tokens:
                line = {"model": model, "message": {"role": "assistant", "content": tok}, "done": False}
                self.wfile.write((json.dumps(line) + "\n").encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.18 if slow else 0.02)
            done = {"model": model, "message": {"role": "assistant", "content": ""}, "done": True, "prompt_eval_count": 8, "eval_count": len(tokens)}
            self.wfile.write((json.dumps(done) + "\n").encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == "__main__":
    host = os.environ.get("MOCK_LLM_HOST", "0.0.0.0")
    port = int(os.environ.get("MOCK_LLM_PORT", "18999"))
    srv = ThreadingHTTPServer((host, port), MockLLMHandler)
    print(f"[mock-llm] Listening on http://{host}:{port}", flush=True)
    srv.serve_forever()
