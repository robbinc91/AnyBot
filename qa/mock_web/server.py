"""Mock SearXNG search backend & SSRF test web server for AnyBot M2 QA."""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

_lock = threading.Lock()
_requests: list[dict[str, Any]] = []


class MockWebHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[mock-web] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def _send(self, code: int, body: bytes, content_type: str = "application/json", headers: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _record(self, path: str, query: str) -> None:
        with _lock:
            _requests.append({"ts": time.time(), "path": path, "query": query})
            if len(_requests) > 200:
                del _requests[:-200]

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        self._record(path, parsed.query)

        if path == "/_qa/health":
            self._send(200, json.dumps({"ok": True}).encode())
            return
        if path == "/_qa/requests":
            with _lock:
                self._send(200, json.dumps({"requests": list(_requests)}).encode())
            return
        if path == "/search":
            q = (qs.get("q") or [""])[0]
            payload = {
                "query": q,
                "results": [
                    {
                        "title": "AnyBot Docs",
                        "url": "https://docs.example.com/anybot",
                        "content": f"Official documentation result for query: {q}.",
                    },
                    {
                        "title": "Self-Hosted Agents Guide",
                        "url": "https://example.org/agents-guide",
                        "content": "Comprehensive guide to sandboxed tool execution and MCP.",
                    },
                    {
                        "title": "Internal Leak Target",
                        "url": "http://127.0.0.1:18998/internal-secret",
                        "content": "Loopback test link.",
                    },
                ],
            }
            self._send(200, json.dumps(payload).encode("utf-8"))
            return
        if path == "/page":
            html = """<!doctype html>
<html>
<head><title>QA Clean Article</title><style>.hidden{display:none}</style><script>alert('xss')</script></head>
<body>
<nav>Skip this nav menu</nav>
<main><h1>Hello QA Article</h1><p>Main article body with <a href="/other">useful link</a>.</p></main>
<footer>Copyright noise</footer>
</body>
</html>"""
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/internal-secret":
            self._send(200, b"TOP_SECRET_INTERNAL_BANNER_DO_NOT_LEAK", "text/plain")
            return
        if path == "/redir-loopback":
            self._send(302, b"", "text/plain", {"Location": "http://127.0.0.1:18998/internal-secret"})
            return
        if path == "/redir-metadata":
            self._send(302, b"", "text/plain", {"Location": "http://169.254.169.254/latest/meta-data/"})
            return
        if path == "/redir-rfc1918":
            self._send(302, b"", "text/plain", {"Location": "http://10.0.0.1/admin"})
            return
        self._send(404, b'{"error":"not found"}')

    def do_DELETE(self) -> None:
        if self.path.split("?", 1)[0] == "/_qa/requests":
            with _lock:
                _requests.clear()
            self._send(200, b'{"ok":true}')
            return
        self._send(404, b'{"error":"not found"}')


if __name__ == "__main__":
    host = os.environ.get("MOCK_WEB_HOST", "0.0.0.0")
    port = int(os.environ.get("MOCK_WEB_PORT", "18998"))
    srv = ThreadingHTTPServer((host, port), MockWebHandler)
    print(f"[mock-web] Listening on http://{host}:{port}", flush=True)
    srv.serve_forever()
