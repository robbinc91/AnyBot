"""Async MCP JSON-RPC 2.0 client for streamable-http, sse, and admin-only stdio (§10.6)."""

import asyncio
import json
import logging
import os
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.core.ssrf import (
    ResolverFunc,
    SSRFBlockedError,
    _build_host_header,
    _format_ip_for_url,
    validate_and_resolve_public_url,
    validate_provider_base_url,
)

logger = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2024-11-05"
MAX_MCP_RESPONSE_BYTES = 2_000_000
MAX_SSE_INIT_EVENTS = 10

_mcp_transport_override: httpx.AsyncBaseTransport | None = None
_mcp_resolver_override: ResolverFunc | None = None


def set_mcp_transport_override(transport: httpx.AsyncBaseTransport | None) -> None:
    """Test hook for mocking outbound MCP HTTP/SSE transports."""
    global _mcp_transport_override
    _mcp_transport_override = transport


def set_mcp_resolver_override(resolver: ResolverFunc | None) -> None:
    """Test hook for deterministic DNS resolution in MCP SSRF tests."""
    global _mcp_resolver_override
    _mcp_resolver_override = resolver


class McpClientError(Exception):
    """Normalized MCP client failure (never includes raw secrets)."""


def scrub_dict_secrets(text: str, *secret_dicts: dict[str, str] | None) -> str:
    result = text
    for d in secret_dicts:
        if not d:
            continue
        for val in d.values():
            if val and len(val) >= 4:
                result = result.replace(val, "[REDACTED]")
    return result


async def validate_mcp_url(
    url: str,
    *,
    allow_private: bool = False,
) -> str:
    """Validate a remote MCP server URL against SSRF rules.

    By default, applies the strict public-only SSRF guard (blocks loopback, RFC1918,
    link-local, metadata, IPv6 ULA/mapped). allow_private=True is permitted only for
    Admin server-scoped MCP URLs when MCP_ALLOW_PRIVATE_URLS is explicitly enabled.
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise SSRFBlockedError("MCP server URL must not be empty.")
    if allow_private:
        return await validate_provider_base_url(
            cleaned,
            allow_private=True,
            resolver=_mcp_resolver_override,
            require_resolution=False,
        )
    await validate_and_resolve_public_url(cleaned, resolver=_mcp_resolver_override)
    return cleaned


def _parse_jsonrpc_from_sse(raw_text: str) -> dict[str, Any] | None:
    """Extract the last JSON-RPC message object from an SSE response body."""
    last_obj: dict[str, Any] | None = None
    data_lines: list[str] = []
    for line in raw_text.splitlines():
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif not line.strip() and data_lines:
            payload = "\n".join(data_lines).strip()
            data_lines = []
            if not payload:
                continue
            try:
                parsed = json.loads(payload)
                if isinstance(parsed, dict) and ("result" in parsed or "error" in parsed):
                    last_obj = parsed
            except json.JSONDecodeError:
                continue
    if data_lines:
        payload = "\n".join(data_lines).strip()
        try:
            parsed = json.loads(payload)
            if isinstance(parsed, dict) and ("result" in parsed or "error" in parsed):
                last_obj = parsed
        except json.JSONDecodeError:
            pass
    return last_obj


def _parse_jsonrpc_response(resp: httpx.Response) -> dict[str, Any]:
    ctype = (resp.headers.get("content-type") or "").lower()
    raw = resp.text
    if "text/event-stream" in ctype:
        obj = _parse_jsonrpc_from_sse(raw)
        if obj is None:
            raise McpClientError("MCP server returned an invalid SSE JSON-RPC response.")
        return obj
    try:
        obj = resp.json()
    except ValueError as exc:
        raise McpClientError("MCP server returned invalid JSON.") from exc
    if not isinstance(obj, dict):
        raise McpClientError("MCP server returned an invalid JSON-RPC payload.")
    return obj


def _unwrap_jsonrpc_result(payload: dict[str, Any]) -> Any:
    if "error" in payload and payload["error"] is not None:
        err = payload["error"]
        if isinstance(err, dict):
            msg = str(err.get("message") or "MCP JSON-RPC error.")
        else:
            msg = str(err)
        raise McpClientError(msg)
    return payload.get("result")


async def _pinned_http_request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict[str, Any] | None = None,
    allow_private: bool = False,
) -> httpx.Response:
    """Perform an HTTP request pinned to the SSRF-validated IP when public-only."""
    if allow_private:
        await validate_provider_base_url(
            url, allow_private=True, resolver=_mcp_resolver_override, require_resolution=False
        )
        return await client.request(method, url, headers=headers, json=json_body)

    pinned = await validate_and_resolve_public_url(url, resolver=_mcp_resolver_override)
    ip_host = _format_ip_for_url(pinned.pinned_ip)
    default_port = 443 if pinned.scheme == "https" else 80
    netloc = ip_host if pinned.port == default_port else f"{ip_host}:{pinned.port}"
    req_url = f"{pinned.scheme}://{netloc}{pinned.path_and_query}"
    req_headers = dict(headers)
    req_headers["Host"] = _build_host_header(pinned.scheme, pinned.host, pinned.port)
    extensions: dict[str, Any] = {}
    if pinned.scheme == "https":
        extensions["sni_hostname"] = pinned.host
    return await client.request(
        method,
        req_url,
        headers=req_headers,
        json=json_body,
        extensions=extensions,
    )


async def _http_rpc_exchange(
    *,
    transport: str,
    url: str,
    headers: dict[str, str],
    timeout_seconds: float,
    allow_private: bool,
    method_name: str,
    params: dict[str, Any],
) -> Any:
    base_headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    base_headers.update(headers)
    timeout = httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0))

    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        transport=_mcp_transport_override,
    ) as client:
        post_url = url
        # Classic SSE transport may advertise a message endpoint via an initial SSE GET.
        if transport == "sse":
            try:
                post_url = await _discover_sse_endpoint_or_fallback(
                    client, url=url, headers=base_headers, allow_private=allow_private
                )
            except SSRFBlockedError:
                raise
            except (httpx.HTTPError, McpClientError):
                post_url = url

        init_body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "anybot", "version": "0.2.0"},
            },
        }
        init_resp = await _pinned_http_request(
            client,
            "POST",
            post_url,
            headers=base_headers,
            json_body=init_body,
            allow_private=allow_private,
        )
        init_resp.raise_for_status()
        _unwrap_jsonrpc_result(_parse_jsonrpc_response(init_resp))

        session_id = init_resp.headers.get("mcp-session-id")
        if session_id:
            base_headers["Mcp-Session-Id"] = session_id

        # Best-effort initialized notification (some minimal servers return 200/202/204).
        try:
            await _pinned_http_request(
                client,
                "POST",
                post_url,
                headers=base_headers,
                json_body={"jsonrpc": "2.0", "method": "notifications/initialized"},
                allow_private=allow_private,
            )
        except httpx.HTTPError:
            pass

        call_body = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": method_name,
            "params": params,
        }
        call_resp = await _pinned_http_request(
            client,
            "POST",
            post_url,
            headers=base_headers,
            json_body=call_body,
            allow_private=allow_private,
        )
        call_resp.raise_for_status()
        return _unwrap_jsonrpc_result(_parse_jsonrpc_response(call_resp))


async def _discover_sse_endpoint_or_fallback(
    client: httpx.AsyncClient,
    *,
    url: str,
    headers: dict[str, str],
    allow_private: bool,
) -> str:
    sse_headers = dict(headers)
    sse_headers["Accept"] = "text/event-stream"
    resp = await _pinned_http_request(
        client, "GET", url, headers=sse_headers, allow_private=allow_private
    )
    if resp.status_code >= 400 or "text/event-stream" not in (
        resp.headers.get("content-type") or ""
    ):
        return url

    event_name = ""
    for line in resp.text.splitlines()[:MAX_SSE_INIT_EVENTS]:
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:") and event_name == "endpoint":
            target = line[5:].strip()
            resolved = urljoin(url, target)
            parsed = urlparse(resolved)
            if parsed.scheme in {"http", "https"}:
                await validate_mcp_url(resolved, allow_private=allow_private)
                return resolved
    return url


async def _stdio_rpc_exchange(
    *,
    command: str,
    args: list[str],
    env: dict[str, str],
    timeout_seconds: float,
    method_name: str,
    params: dict[str, Any],
) -> Any:
    """Admin-gated stdio MCP exchange over newline-delimited JSON-RPC 2.0."""
    # Start from a minimal sanitized environment and merge explicit decrypted env vars.
    proc_env: dict[str, str] = {}
    for key in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR"):
        if key in os.environ:
            proc_env[key] = os.environ[key]
    proc_env.update(env)

    proc = await asyncio.create_subprocess_exec(
        command,
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=proc_env,
    )

    async def _send(msg: dict[str, Any]) -> None:
        if proc.stdin is None:
            raise McpClientError("MCP stdio stdin is unavailable.")
        line = (json.dumps(msg) + "\n").encode("utf-8")
        proc.stdin.write(line)
        await proc.stdin.drain()

    async def _recv_id(expected_id: int) -> dict[str, Any]:
        if proc.stdout is None:
            raise McpClientError("MCP stdio stdout is unavailable.")
        while True:
            raw_line = await proc.stdout.readline()
            if not raw_line:
                raise McpClientError("MCP stdio process closed stdout unexpectedly.")
            text = raw_line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError as exc:
                raise McpClientError("MCP stdio process emitted invalid JSON.") from exc
            if isinstance(obj, dict) and obj.get("id") == expected_id:
                return obj

    async def _exchange() -> Any:
        await _send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "anybot", "version": "0.2.0"},
                },
            }
        )
        _unwrap_jsonrpc_result(await _recv_id(1))
        await _send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        await _send({"jsonrpc": "2.0", "id": 2, "method": method_name, "params": params})
        return _unwrap_jsonrpc_result(await _recv_id(2))

    try:
        return await asyncio.wait_for(_exchange(), timeout=timeout_seconds)
    except TimeoutError as exc:
        raise McpClientError("MCP stdio request timed out.") from exc
    finally:
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except TimeoutError:
                proc.kill()
                await proc.wait()


async def list_mcp_tools(
    *,
    transport: str,
    url: str | None,
    command: str | None,
    args: list[str],
    headers: dict[str, str],
    env: dict[str, str],
    timeout_seconds: float,
    allow_private: bool = False,
) -> list[dict[str, Any]]:
    """Discover tools from an MCP server and normalize their schema entries."""
    if transport in ("streamable-http", "sse"):
        if not url:
            raise McpClientError("MCP server URL is required.")
        result = await _http_rpc_exchange(
            transport=transport,
            url=url,
            headers=headers,
            timeout_seconds=timeout_seconds,
            allow_private=allow_private,
            method_name="tools/list",
            params={},
        )
    elif transport == "stdio":
        if not command:
            raise McpClientError("MCP stdio command is required.")
        result = await _stdio_rpc_exchange(
            command=command,
            args=args,
            env=env,
            timeout_seconds=timeout_seconds,
            method_name="tools/list",
            params={},
        )
    else:
        raise McpClientError(f"Unsupported MCP transport: {transport}")

    raw_tools = result.get("tools") if isinstance(result, dict) else None
    if not isinstance(raw_tools, list):
        raise McpClientError("MCP server tools/list response missing 'tools' array.")

    normalized: list[dict[str, Any]] = []
    for item in raw_tools:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        schema = item.get("inputSchema")
        if schema is None:
            schema = item.get("input_schema")
        normalized.append(
            {
                "name": name,
                "description": str(item.get("description") or "").strip() or None,
                "input_schema": schema if isinstance(schema, dict) else {"type": "object"},
            }
        )
    return normalized


async def call_mcp_tool(
    *,
    transport: str,
    url: str | None,
    command: str | None,
    args: list[str],
    headers: dict[str, str],
    env: dict[str, str],
    timeout_seconds: float,
    allow_private: bool = False,
    tool_name: str,
    arguments: dict[str, Any],
) -> tuple[Any, bool]:
    """Invoke a remote MCP tool. Returns (result_payload, is_error)."""
    params = {"name": tool_name, "arguments": arguments}
    if transport in ("streamable-http", "sse"):
        if not url:
            raise McpClientError("MCP server URL is required.")
        result = await _http_rpc_exchange(
            transport=transport,
            url=url,
            headers=headers,
            timeout_seconds=timeout_seconds,
            allow_private=allow_private,
            method_name="tools/call",
            params=params,
        )
    elif transport == "stdio":
        if not command:
            raise McpClientError("MCP stdio command is required.")
        result = await _stdio_rpc_exchange(
            command=command,
            args=args,
            env=env,
            timeout_seconds=timeout_seconds,
            method_name="tools/call",
            params=params,
        )
    else:
        raise McpClientError(f"Unsupported MCP transport: {transport}")

    if isinstance(result, dict):
        is_err = bool(result.get("isError"))
        return result, is_err
    return result, False
