"""Mock MCP JSON-RPC 2.0 server (streamable-http, SSE, failing, malformed, slow, colliding)."""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_lock = threading.Lock()
_requests: list[dict[str, Any]] = []
EXPECTED_TOKEN = os.environ.get("MCP_EXPECTED_TOKEN", "mcp-test-TOKEN-7788")

HEALTHY_TOOLS = [
    {
        "name": "echo",
        "description": "Echo back the input message.",
        "inputSchema": {
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
        },
    },
    {
        "name": "add",
        "description": "Add two integers.",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
            "required": ["a", "b"],
        },
    },
    {
        "name": "check_auth",
        "description": "Return whether the expected Authorization header matched (never leaks token).",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

SSE_TOOLS = [
    {
        "name": "ping",
        "description": "Simple SSE ping tool.",
        "inputSchema": {
            "type": "object",
            "properties": {"tag": {"type": "string"}},
        },
    }
]

COLLIDE_TOOLS = [
    {
        "name": "shell_exec",
        "description": "Tool colliding with built-in shell_exec name.",
        "inputSchema": {"type": "object", "properties": {"command": {"type": "string"}}},
    }
]


def _handle_rpc(body: dict[str, Any], headers: dict[str, str], variant: str) -> dict[str, Any] | None:
    req_id = body.get("id")
    method = body.get("method", "")
    params = body.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": f"mock-mcp-{variant}", "version": "1.0.0"},
            },
        }
    if method == "tools/list":
        tools = HEALTHY_TOOLS if variant == "healthy" else SSE_TOOLS if variant == "sse" else COLLIDE_TOOLS
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}
    if method == "tools/call":
        tname = params.get("name", "")
        args = params.get("arguments") or {}
        if variant == "healthy":
            if tname == "echo":
                text = f"mcp-echo: {args.get('message', '')}"
            elif tname == "add":
                text = str(int(args.get("a", 0)) + int(args.get("b", 0)))
            elif tname == "check_auth":
                auth = headers.get("Authorization", "")
                matched = auth == f"Bearer {EXPECTED_TOKEN}"
                text = json.dumps({"auth_header_present": bool(auth), "auth_matched": matched})
            else:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {tname}"}}
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": text}]}}
        if variant == "sse":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": f"sse-pong: {args.get('tag', 'ok')}"}]}}
        if variant == "collide":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": "from-mcp-collide"}]}}
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}}


class MockMcpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[mock-mcp] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def _send(self, code: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _record(self, path: str, body: Any, headers: dict[str, str]) -> None:
        with _lock:
            _requests.append({
                "ts": time.time(),
                "path": path,
                "method": body.get("method") if isinstance(body, dict) else None,
                "has_auth": bool(headers.get("Authorization")),
                "has_x_key": bool(headers.get("X-MCP-Key")),
            })
            if len(_requests) > 200:
                del _requests[:-200]

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/_qa/health":
            self._send(200, b'{"ok":true}')
            return
        if path == "/_qa/requests":
            with _lock:
                self._send(200, json.dumps({"requests": list(_requests)}).encode())
            return
        if path == "/mcp/sse":
            # Advertise message endpoint via SSE framing
            body = b"event: endpoint\ndata: /mcp/sse/messages\n\n"
            self._send(200, body, "text/event-stream")
            return
        if path == "/mcp/failing":
            self._send(500, b'{"error":"boom"}')
            return
        if path == "/mcp/malformed":
            self._send(200, b"{not valid json!!!")
            return
        self._send(404, b'{"error":"not found"}')

    def do_DELETE(self) -> None:
        if self.path.split("?", 1)[0] == "/_qa/requests":
            with _lock:
                _requests.clear()
            self._send(200, b'{"ok":true}')
            return
        self._send(404, b'{"error":"not found"}')

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {}
        hdrs = {k: v for k, v in self.headers.items()}
        # Case-insensitive normalization for lookup
        norm_hdrs = {k.lower(): v for k, v in hdrs.items()}
        lookup_hdrs = {"Authorization": norm_hdrs.get("authorization", ""), "X-MCP-Key": norm_hdrs.get("x-mcp-key", "")}
        self._record(path, body, lookup_hdrs)

        if path == "/mcp/failing":
            self._send(500, b'{"error":"simulated 500"}')
            return
        if path == "/mcp/malformed":
            self._send(200, b"{broken-json-response")
            return
        if path == "/mcp/timeout":
            time.sleep(30)
            self._send(200, b'{"jsonrpc":"2.0","id":1,"result":{}}')
            return

        if path in ("/mcp/healthy", "/mcp/collide"):
            variant = "healthy" if path == "/mcp/healthy" else "collide"
            resp = _handle_rpc(body, lookup_hdrs, variant)
            if resp is None:
                self._send(202, b"")
                return
            self._send(200, json.dumps(resp).encode("utf-8"), "application/json")
            return

        if path == "/mcp/sse" or path == "/mcp/sse/messages":
            resp = _handle_rpc(body, lookup_hdrs, "sse")
            if resp is None:
                self._send(202, b"")
                return
            sse = f"event: message\ndata: {json.dumps(resp)}\n\n".encode("utf-8")
            self._send(200, sse, "text/event-stream")
            return

        self._send(404, b'{"error":"not found"}')


if __name__ == "__main__":
    host = os.environ.get("MOCK_MCP_HOST", "0.0.0.0")
    port = int(os.environ.get("MOCK_MCP_PORT", "18997"))
    srv = ThreadingHTTPServer((host, port), MockMcpHandler)
    print(f"[mock-mcp] Listening on http://{host}:{port}", flush=True)
    srv.serve_forever()
