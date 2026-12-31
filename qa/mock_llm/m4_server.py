"""Multi-bot QA Mock LLM Server for AnyBot Milestone 4.

Extends OpenAI-compatible SSE streaming with:
  - Rule matching by BOTH system prompt (system_match) and last user message (match)
  - Optional per-rule tool_results_match (substring inside tool result JSON)
  - Optional delay_s (before first byte) and token_delay_s (between streamed chunks)
  - Optional error_status (e.g. 500) to simulate per-bot turn failures
  - Optional match_index / turn-based steps for multi-turn tool loops (delegate_to_bot, shell_exec, etc.)
  - Full compatibility with M3 Dart live API tests (GET /v1/models, POST /v1/chat/completions, [slow], [markdown], [echo-system], [echo-request])
  - QA inspection endpoints: GET /_qa/health, GET/DELETE /_qa/requests, GET/POST/DELETE /_qa/rules, POST /_qa/reset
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


def _extract_system(messages: list[dict[str, Any]]) -> str:
    parts = []
    for m in messages:
        if m.get("role") == "system":
            parts.append(_content_to_text(m.get("content", "")))
    return "\n".join(parts)


def _extract_last_user_index_and_text(messages: list[dict[str, Any]]) -> tuple[int, str]:
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if msg.get("role") != "user":
            continue
        content = msg.get("content", "")
        if isinstance(content, list) and content and all(
            isinstance(p, dict) and p.get("type") == "tool_result" for p in content
        ):
            continue
        return idx, _content_to_text(content)
    return -1, ""


def _has_image(messages: list[dict[str, Any]]) -> bool:
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for p in content:
                if isinstance(p, dict) and p.get("type") in {"image_url", "image"}:
                    return True
    return False


def _count_assistant_tool_turns(messages: list[dict[str, Any]], after_idx: int) -> int:
    count = 0
    for msg in messages[after_idx + 1 :]:
        if msg.get("role") != "assistant":
            continue
        if msg.get("tool_calls"):
            count += 1
    return count


def _collect_tool_results(messages: list[dict[str, Any]], after_idx: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for msg in messages[after_idx + 1 :]:
        if msg.get("role") == "tool":
            results.append({
                "tool_call_id": msg.get("tool_call_id"),
                "name": msg.get("name"),
                "content": _content_to_text(msg.get("content")),
            })
    return results


def _extract_offered_tool_names(body: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for t in body.get("tools") or []:
        if not isinstance(t, dict):
            continue
        if "function" in t and isinstance(t["function"], dict):
            names.append(str(t["function"].get("name", "")))
        elif "name" in t:
            names.append(str(t["name"]))
    return names


def _render_template(
    text: str,
    *,
    system: str,
    prompt: str,
    tool_results: list[dict[str, Any]],
    tool_names: list[str],
) -> str:
    if "{{SYSTEM}}" in text:
        text = text.replace("{{SYSTEM}}", system)
    if "{{PROMPT}}" in text:
        text = text.replace("{{PROMPT}}", prompt)
    if "{{TOOL_RESULTS}}" in text:
        text = text.replace("{{TOOL_RESULTS}}", json.dumps(tool_results))
    if "{{TOOLS}}" in text:
        text = text.replace("{{TOOLS}}", json.dumps(tool_names))
    return text


def _match_rule(
    system: str,
    prompt: str,
    messages: list[dict[str, Any]],
    after_idx: int,
    tool_results: list[dict[str, Any]],
    tool_names: list[str] | None = None,
) -> dict[str, Any] | None:
    turn = _count_assistant_tool_turns(messages, after_idx)
    tool_results_str = json.dumps(tool_results)
    offered = set(tool_names or [])
    with _lock:
        for rule in _rules:
            sys_needle = rule.get("system_match")
            not_sys_needle = rule.get("not_system_match")
            msg_needle = rule.get("match")
            tr_needle = rule.get("tool_results_match")
            has_tool = rule.get("has_tool")
            not_has_tool = rule.get("not_has_tool")
            # Optional full-conversation substring match
            any_msg_needle = rule.get("any_message_match")
            if sys_needle and sys_needle not in system:
                continue
            if not_sys_needle and not_sys_needle in system:
                continue
            if msg_needle and msg_needle not in prompt:
                continue
            if tr_needle and tr_needle not in tool_results_str:
                continue
            if has_tool and has_tool not in offered:
                continue
            if not_has_tool and not_has_tool in offered:
                continue
            if any_msg_needle:
                all_txt = " ".join(_content_to_text(m.get("content", "")) for m in messages)
                if any_msg_needle not in all_txt:
                    continue
            if rule.get("consume_once"):
                if rule.get("_consumed"):
                    continue
                rule["_consumed"] = True
            steps = rule.get("steps") or []
            if turn < len(steps):
                return steps[turn]
            if "fallback" in rule:
                return {"text": rule["fallback"]}
            return {"text": "Rule script completed."}
    return None


class MockLLMHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[m4-mock-llm] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def _send_json(self, code: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _check_auth(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if "bad-key" in auth:
            self._send_json(401, {"error": {"message": "Invalid API key"}})
            return False
        return True

    def _record(self, path: str, body: dict[str, Any], system: str, prompt: str) -> None:
        with _lock:
            _recorded_requests.append({
                "path": path,
                "ts": time.time(),
                "model": body.get("model"),
                "stream": body.get("stream"),
                "has_image": _has_image(body.get("messages") or []),
                "tools": _extract_offered_tool_names(body),
                "system_preview": system[:300],
                "prompt_preview": prompt[:500],
                "body": body,
            })
            if len(_recorded_requests) > 400:
                del _recorded_requests[:-400]

    def _send_sse_chunk(self, payload: dict[str, Any]) -> None:
        data = f"data: {json.dumps(payload)}\n\n".encode("utf-8")
        self.wfile.write(data)
        self.wfile.flush()

    def _start_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

    def _stream_openai_text(self, model: str, chunks: list[str], token_delay_s: float = 0.0) -> None:
        cid = f"chatcmpl-{uuid.uuid4().hex[:10]}"
        self._start_sse()
        try:
            for ch in chunks:
                if token_delay_s > 0:
                    time.sleep(token_delay_s)
                self._send_sse_chunk({
                    "id": cid,
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": {"content": ch}, "finish_reason": None}],
                })
            self._send_sse_chunk({
                "id": cid,
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            })
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _stream_openai_tool_calls(self, model: str, tool_calls: list[dict[str, Any]]) -> None:
        cid = f"chatcmpl-{uuid.uuid4().hex[:10]}"
        self._start_sse()
        try:
            for idx, tc in enumerate(tool_calls):
                call_id = tc.get("id") or f"call_{uuid.uuid4().hex[:8]}"
                name = tc["name"]
                args = json.dumps(tc.get("arguments", {}))
                self._send_sse_chunk({
                    "id": cid,
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{
                        "index": 0,
                        "delta": {
                            "role": "assistant",
                            "tool_calls": [{
                                "index": idx,
                                "id": call_id,
                                "type": "function",
                                "function": {"name": name, "arguments": args},
                            }],
                        },
                        "finish_reason": None,
                    }],
                })
            self._send_sse_chunk({
                "id": cid,
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
            })
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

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
            self._send_json(200, {
                "object": "list",
                "data": [
                    {"id": "gpt-4o-mock", "object": "model", "display_name": "GPT-4o Mock"},
                    {"id": "gpt-3.5-text-only", "object": "model", "display_name": "Text Only Mock"},
                ],
            })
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
            with _lock:
                _rules.append(rule)
            self._send_json(200, {"ok": True, "count": len(_rules)})
            return
        if path.endswith("/chat/completions"):
            if not self._check_auth():
                return
            body = self._read_json()
            messages = body.get("messages") or []
            system = _extract_system(messages)
            after_idx, prompt = _extract_last_user_index_and_text(messages)
            tool_results = _collect_tool_results(messages, after_idx)
            tool_names = _extract_offered_tool_names(body)
            model = str(body.get("model") or "gpt-4o-mock")
            self._record(path, body, system, prompt)

            step = _match_rule(system, prompt, messages, after_idx, tool_results, tool_names)
            if step is not None:
                if step.get("delay_s"):
                    time.sleep(float(step["delay_s"]))
                if step.get("error_status"):
                    self._send_json(
                        int(step["error_status"]),
                        {"error": {"message": step.get("error_message", "Mock LLM forced error")}},
                    )
                    return
                if step.get("tool_calls"):
                    self._stream_openai_tool_calls(model, step["tool_calls"])
                    return
                text = _render_template(
                    str(step.get("text", "ok")),
                    system=system,
                    prompt=prompt,
                    tool_results=tool_results,
                    tool_names=tool_names,
                )
                chunks = step.get("chunks") or [text[i : i + 20] for i in range(0, max(len(text), 1), 20)]
                if not chunks:
                    chunks = [""]
                token_delay = float(step.get("token_delay_s") or 0.0)
                if body.get("stream", True):
                    self._stream_openai_text(model, chunks, token_delay_s=token_delay)
                else:
                    self._send_json(200, {
                        "id": f"chatcmpl-{uuid.uuid4().hex[:10]}",
                        "object": "chat.completion",
                        "model": model,
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                    })
                return

            # Default fallbacks compatible with M1/M2/M3 tests
            if "[slow]" in prompt:
                self._stream_openai_text(model, SLOW_TOKENS, token_delay_s=0.12)
                return
            if "[markdown]" in prompt:
                chunks = [MARKDOWN_REPLY[i : i + 24] for i in range(0, len(MARKDOWN_REPLY), 24)]
                self._stream_openai_text(model, chunks)
                return
            if "[echo-system]" in prompt:
                txt = json.dumps({"system": system, "tools": tool_names})
                self._stream_openai_text(model, [txt])
                return
            if "[echo-request]" in prompt:
                txt = json.dumps({
                    "has_image": _has_image(messages),
                    "system_preview": system[:200],
                    "user_text_preview": prompt[:600],
                    "tools": tool_names,
                    "message_count": len(messages),
                })
                self._stream_openai_text(model, [txt])
                return
            if "[qa-fail]" in prompt:
                self._send_json(500, {"error": {"message": "Forced failure"}})
                return
            default_txt = f"Hello from mock LLM! (echo: {prompt[:60]})"
            if body.get("stream", True):
                self._stream_openai_text(model, ["Hello ", "from ", "mock ", "LLM! ", f"(echo: {prompt[:60]})"])
            else:
                self._send_json(200, {
                    "id": f"chatcmpl-{uuid.uuid4().hex[:10]}",
                    "object": "chat.completion",
                    "model": model,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": default_txt}, "finish_reason": "stop"}],
                })
            return
        self._send_json(404, {"error": "not found"})


def main() -> None:
    port = int(os.environ.get("PORT", "18999"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), MockLLMHandler)
    print(f"[m4-mock-llm] listening on :{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
