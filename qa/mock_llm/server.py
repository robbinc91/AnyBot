"""Multi-provider mock LLM HTTP/SSE server for AnyBot M1 + M2 QA verification.

Supports:
  - OpenAI / xAI / OpenAI-compatible: GET /v1/models, POST /v1/chat/completions
  - Anthropic:                        GET /v1/models, POST /v1/messages
  - Ollama:                           GET /api/tags,  POST /api/chat
  - QA inspection & scripting:
      GET    /_qa/health
      GET    /_qa/requests
      DELETE /_qa/requests
      POST   /_qa/rules      {"match": "substring", "steps": [...]}
      DELETE /_qa/rules
      POST   /_qa/reset      (clears requests and rules)

Each step in a rule is either:
  {"tool_calls": [{"id": "call_1", "name": "shell_exec", "arguments": {"command": "echo hi"}}]}
  {"text": "Final answer text..."}   # supports {{SYSTEM}}, {{TOOL_RESULTS}}, {{TOOLS}}, {{PROMPT}}
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_lock = threading.Lock()
_recorded_requests: list[dict[str, Any]] = []
_rules: list[dict[str, Any]] = []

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


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for p in content:
            if isinstance(p, dict):
                ptype = p.get("type")
                if ptype == "text":
                    parts.append(str(p.get("text", "")))
                elif ptype == "tool_result":
                    parts.append(str(p.get("content", "")))
        return " ".join(parts)
    return str(content or "")


def _extract_last_user_index_and_text(messages: list[dict[str, Any]]) -> tuple[int, str]:
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if msg.get("role") != "user":
            continue
        content = msg.get("content", "")
        # Anthropic tool_result messages use role=user with content=[{type: "tool_result", ...}]
        if isinstance(content, list) and content and all(
            isinstance(p, dict) and p.get("type") == "tool_result" for p in content
        ):
            continue
        if isinstance(content, str):
            return idx, content
        if isinstance(content, list):
            parts = [
                str(p.get("text", ""))
                for p in content
                if isinstance(p, dict) and p.get("type") == "text"
            ]
            return idx, " ".join(parts)
    return -1, ""


def _extract_last_user_text(messages: list[dict[str, Any]]) -> str:
    return _extract_last_user_index_and_text(messages)[1]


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


def _count_assistant_tool_turns(messages: list[dict[str, Any]], after_idx: int) -> int:
    count = 0
    for msg in messages[after_idx + 1 :]:
        if msg.get("role") != "assistant":
            continue
        if msg.get("tool_calls"):
            count += 1
            continue
        content = msg.get("content")
        if isinstance(content, list) and any(
            isinstance(p, dict) and p.get("type") == "tool_use" for p in content
        ):
            count += 1
    return count


def _collect_tool_results(messages: list[dict[str, Any]], after_idx: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for msg in messages[after_idx + 1 :]:
        if msg.get("role") == "tool":
            results.append(
                {
                    "tool_call_id": msg.get("tool_call_id"),
                    "name": msg.get("name"),
                    "content": _content_to_text(msg.get("content")),
                }
            )
        elif msg.get("role") == "user" and isinstance(msg.get("content"), list):
            for p in msg["content"]:
                if isinstance(p, dict) and p.get("type") == "tool_result":
                    results.append(
                        {
                            "tool_call_id": p.get("tool_use_id"),
                            "content": _content_to_text(p.get("content")),
                            "is_error": p.get("is_error", False),
                        }
                    )
    return results


def _extract_offered_tool_names(body: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for t in body.get("tools") or []:
        if not isinstance(t, dict):
            continue
        if "function" in t and isinstance(t["function"], dict):
            names.append(str(t["function"].get("name", "")))
        elif "name" in t:
            names.append(str(t.get("name", "")))
    return names


def _render_template(text: str, *, system: str, prompt: str, tool_results: list[dict[str, Any]], tool_names: list[str]) -> str:
    if "{{SYSTEM}}" in text:
        text = text.replace("{{SYSTEM}}", system)
    if "{{PROMPT}}" in text:
        text = text.replace("{{PROMPT}}", prompt)
    if "{{TOOL_RESULTS}}" in text:
        text = text.replace("{{TOOL_RESULTS}}", json.dumps(tool_results))
    if "{{TOOLS}}" in text:
        text = text.replace("{{TOOLS}}", json.dumps(tool_names))
    return text


def _match_rule(prompt: str, messages: list[dict[str, Any]], after_idx: int) -> dict[str, Any] | None:
    # Inline script support: [qa-script:{"steps":[...]}]
    marker = "[qa-script:"
    if marker in prompt:
        start = prompt.index(marker) + len(marker)
        end = prompt.rfind("]")
        if end > start:
            try:
                spec = json.loads(prompt[start:end])
                steps = spec.get("steps") or []
                turn = _count_assistant_tool_turns(messages, after_idx)
                if turn < len(steps):
                    return steps[turn]
                return {"text": spec.get("fallback", "Tool script finished.")}
            except json.JSONDecodeError:
                pass

    with _lock:
        for rule in _rules:
            needle = rule.get("match", "")
            if needle and needle in prompt:
                steps = rule.get("steps") or []
                turn = _count_assistant_tool_turns(messages, after_idx)
                if turn < len(steps):
                    return steps[turn]
                return {"text": rule.get("fallback", "Tool script finished.")}
    return None


def _choose_reply(messages: list[dict[str, Any]], system: str = "", body: dict[str, Any] | None = None) -> tuple[list[str], bool]:
    prompt = _extract_last_user_text(messages)
    if "[slow]" in prompt:
        return SLOW_TOKENS, True
    if "[markdown]" in prompt:
        chunks = [MARKDOWN_REPLY[i : i + 24] for i in range(0, len(MARKDOWN_REPLY), 24)]
        return chunks, False
    if "[echo-system]" in prompt:
        return [json.dumps({"system": system, "tools": _extract_offered_tool_names(body or {})})], False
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
                    "tools": _extract_offered_tool_names(body),
                    "body": body,
                }
            )
            if len(_recorded_requests) > 200:
                del _recorded_requests[:-200]

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/_qa/health":
            self._send_json(200, {"ok": True})
            return
        if path == "/_qa/requests":
            with _lock:
                self._send_json(200, {"requests": list(_recorded_requests)})
            return
        if path == "/_qa/rules":
            with _lock:
                self._send_json(200, {"rules": list(_rules)})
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
        if path == "/_qa/rules":
            with _lock:
                _rules.clear()
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/_qa/reset":
            with _lock:
                _recorded_requests.clear()
                _rules.clear()
            self._send_json(200, {"ok": True})
            return
        if path == "/_qa/rules":
            rule = self._read_json()
            if not rule.get("match") or not isinstance(rule.get("steps"), list):
                self._send_json(400, {"error": "match and steps[] required"})
                return
            with _lock:
                # Replace existing rule with same match
                _rules[:] = [r for r in _rules if r.get("match") != rule["match"]]
                _rules.append(rule)
            self._send_json(201, {"ok": True, "count": len(_rules)})
            return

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
        after_idx, prompt = _extract_last_user_index_and_text(messages)
        tool_results = _collect_tool_results(messages, after_idx)
        tool_names = _extract_offered_tool_names(body)
        model = body.get("model") or "gpt-4o-mock"

        step = _match_rule(prompt, messages, after_idx)
        if step and step.get("tool_calls"):
            calls = []
            for idx, tc in enumerate(step["tool_calls"]):
                cid = tc.get("id") or f"call_{uuid.uuid4().hex[:10]}"
                args = tc.get("arguments", {})
                args_str = args if isinstance(args, str) else json.dumps(args)
                calls.append((idx, cid, tc["name"], args_str))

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
                                "message": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": cid,
                                            "type": "function",
                                            "function": {"name": name, "arguments": args_str},
                                        }
                                        for _, cid, name, args_str in calls
                                    ],
                                },
                                "finish_reason": "tool_calls",
                            }
                        ],
                        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                    },
                )
                return

            self._stream_headers("text/event-stream")
            try:
                for idx, cid, name, args_str in calls:
                    chunk = {
                        "id": "chatcmpl-qa",
                        "object": "chat.completion.chunk",
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": idx,
                                            "id": cid,
                                            "type": "function",
                                            "function": {"name": name, "arguments": args_str},
                                        }
                                    ]
                                },
                                "finish_reason": None,
                            }
                        ],
                    }
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    time.sleep(0.01)
                final = {
                    "id": "chatcmpl-qa",
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                }
                self.wfile.write(f"data: {json.dumps(final)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        if step and "text" in step:
            rendered = _render_template(
                str(step["text"]),
                system=system,
                prompt=prompt,
                tool_results=tool_results,
                tool_names=tool_names,
            )
            tokens = [rendered]
            slow = bool(step.get("slow", False))
        else:
            tokens, slow = _choose_reply(messages, system, body)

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
        after_idx, prompt = _extract_last_user_index_and_text(messages)
        tool_results = _collect_tool_results(messages, after_idx)
        tool_names = _extract_offered_tool_names(body)
        model = body.get("model") or "claude-3-5-sonnet-mock"

        step = _match_rule(prompt, messages, after_idx)
        if step and step.get("tool_calls"):
            calls = []
            for tc in step["tool_calls"]:
                cid = tc.get("id") or f"toolu_{uuid.uuid4().hex[:10]}"
                args = tc.get("arguments", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                calls.append((cid, tc["name"], args))

            if not body.get("stream", False):
                self._send_json(
                    200,
                    {
                        "id": "msg_qa",
                        "type": "message",
                        "role": "assistant",
                        "model": model,
                        "content": [
                            {"type": "tool_use", "id": cid, "name": name, "input": args}
                            for cid, name, args in calls
                        ],
                        "stop_reason": "tool_use",
                        "usage": {"input_tokens": 12, "output_tokens": 8},
                    },
                )
                return

            self._stream_headers("text/event-stream")
            try:
                start = {"type": "message_start", "message": {"id": "msg_qa", "model": model, "usage": {"input_tokens": 12}}}
                self.wfile.write(f"event: message_start\ndata: {json.dumps(start)}\n\n".encode("utf-8"))
                for idx, (cid, name, args) in enumerate(calls):
                    cbs = {
                        "type": "content_block_start",
                        "index": idx,
                        "content_block": {"type": "tool_use", "id": cid, "name": name, "input": {}},
                    }
                    self.wfile.write(f"event: content_block_start\ndata: {json.dumps(cbs)}\n\n".encode("utf-8"))
                    cbd = {
                        "type": "content_block_delta",
                        "index": idx,
                        "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)},
                    }
                    self.wfile.write(f"event: content_block_delta\ndata: {json.dumps(cbd)}\n\n".encode("utf-8"))
                    cbstop = {"type": "content_block_stop", "index": idx}
                    self.wfile.write(f"event: content_block_stop\ndata: {json.dumps(cbstop)}\n\n".encode("utf-8"))
                delta = {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 8}}
                self.wfile.write(f"event: message_delta\ndata: {json.dumps(delta)}\n\n".encode("utf-8"))
                self.wfile.write(b'event: message_stop\ndata: {"type":"message_stop"}\n\n')
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        if step and "text" in step:
            rendered = _render_template(
                str(step["text"]),
                system=system,
                prompt=prompt,
                tool_results=tool_results,
                tool_names=tool_names,
            )
            tokens = [rendered]
            slow = bool(step.get("slow", False))
        else:
            tokens, slow = _choose_reply(messages, system, body)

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
        tokens, slow = _choose_reply(messages, "", body)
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
