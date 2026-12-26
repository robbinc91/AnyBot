"""Async MCP JSON-RPC 2.0 client for streamable-http, sse, and admin-only stdio (§10.6)."""

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.core.config import Settings, get_settings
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

DockerAttachResult = tuple[asyncio.StreamReader, Any, bytes]
DockerAttachFunc = Callable[[str, str, float], Awaitable[DockerAttachResult]]

_MAX_ATTACH_HEADER_BYTES = 65_536
_MAX_STDIO_STDERR_BYTES = 4_096
_STDIO_CLEANUP_CLOSE_TIMEOUT_SECONDS = 2.0

_mcp_transport_override: httpx.AsyncBaseTransport | None = None
_mcp_resolver_override: ResolverFunc | None = None
_mcp_stdio_attach_override: DockerAttachFunc | None = None


def set_mcp_transport_override(transport: httpx.AsyncBaseTransport | None) -> None:
    """Test hook for mocking outbound MCP HTTP/SSE transports."""
    global _mcp_transport_override
    _mcp_transport_override = transport


def set_mcp_resolver_override(resolver: ResolverFunc | None) -> None:
    """Test hook for deterministic DNS resolution in MCP SSRF tests."""
    global _mcp_resolver_override
    _mcp_resolver_override = resolver


def set_mcp_stdio_attach_override(opener: DockerAttachFunc | None) -> None:
    """Test hook for mocking raw Docker attach streams in stdio MCP tests."""
    global _mcp_stdio_attach_override
    _mcp_stdio_attach_override = opener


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


def build_stdio_mcp_container_payload(
    *,
    command: str,
    args: list[str],
    env: dict[str, str],
    settings: Settings,
) -> dict[str, Any]:
    """Build hardened Docker Engine create payload for an isolated stdio MCP container."""
    from app.services.sandbox import SANDBOX_UID

    base_env: dict[str, str] = {
        "HOME": "/tmp",  # noqa: S108 - isolated container tmpfs
        "TMPDIR": "/tmp",  # noqa: S108 - isolated container tmpfs
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
    }
    for key, val in env.items():
        clean_key = str(key).strip()
        if not clean_key or "=" in clean_key or "\x00" in clean_key:
            continue
        base_env[clean_key] = str(val).replace("\x00", "")

    memory_bytes = int(settings.sandbox_memory_mb) * 1024 * 1024
    nano_cpus = max(100_000_000, int(float(settings.sandbox_cpu_limit) * 1_000_000_000))
    tmpfs_opts = f"rw,noexec,nosuid,nodev,size={settings.sandbox_tmpfs_size}"

    return {
        "Image": settings.sandbox_image,
        "Cmd": [command, *args],
        "WorkingDir": "/tmp",  # noqa: S108 - no /app or /data/uploads mounted
        "User": f"{SANDBOX_UID}:{settings.sandbox_shared_gid}",
        "OpenStdin": True,
        "AttachStdin": True,
        "AttachStdout": True,
        "AttachStderr": True,
        "StdinOnce": True,
        "Tty": False,
        "NetworkDisabled": True,
        "Env": [f"{k}={v}" for k, v in base_env.items()],
        "HostConfig": {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "Tmpfs": {"/tmp": tmpfs_opts},  # noqa: S108 - isolated container tmpfs
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "PidsLimit": int(settings.sandbox_pids_limit),
            "NanoCpus": nano_cpus,
            "Memory": memory_bytes,
            "MemorySwap": memory_bytes,
            "AutoRemove": False,
        },
    }


def _parse_docker_socket_endpoint(
    docker_host: str,
) -> tuple[str, str | None, int | None, bool, str]:
    """Return (kind, host_or_path, port, use_tls, host_header) for Docker attach connections."""
    raw = (docker_host or "tcp://docker-proxy:2375").strip()
    if raw.startswith("unix://"):
        sock_path = raw[len("unix://") :]
        return ("unix", sock_path, None, False, "localhost")
    if raw.startswith("tcp://"):
        parsed = urlparse("http://" + raw[len("tcp://") :])
    elif raw.startswith(("http://", "https://")):
        parsed = urlparse(raw)
    else:
        parsed = urlparse(f"http://{raw}")
    use_tls = parsed.scheme == "https"
    hostname = parsed.hostname or "docker-proxy"
    port = parsed.port or (443 if use_tls else 2375)
    host_header = f"[{hostname}]:{port}" if ":" in hostname else f"{hostname}:{port}"
    return ("tcp", hostname, port, use_tls, host_header)


async def _open_docker_attach_stream(
    docker_host: str,
    container_id: str,
    *,
    timeout_seconds: float,
) -> DockerAttachResult:
    """Open raw HTTP/1.1 upgraded TCP stream for Docker POST /containers/{id}/attach."""
    if _mcp_stdio_attach_override is not None:
        return await _mcp_stdio_attach_override(docker_host, container_id, timeout_seconds)

    kind, host_or_path, port, use_tls, host_header = _parse_docker_socket_endpoint(docker_host)
    if kind == "unix":
        reader, writer = await asyncio.open_unix_connection(host_or_path)
    else:
        if host_or_path is None or port is None:
            raise McpClientError("Invalid DOCKER_HOST endpoint for Docker attach.")
        reader, writer = await asyncio.open_connection(
            host_or_path, port, ssl=True if use_tls else None
        )

    try:
        req = (
            f"POST /containers/{container_id}/attach"
            f"?stream=1&stdin=1&stdout=1&stderr=1 HTTP/1.1\r\n"
            f"Host: {host_header}\r\n"
            f"Connection: Upgrade\r\n"
            f"Upgrade: tcp\r\n"
            f"Content-Length: 0\r\n"
            f"\r\n"
        ).encode("ascii")
        writer.write(req)
        await writer.drain()

        header_buf = bytearray()
        while True:
            sep = header_buf.find(b"\r\n\r\n")
            if sep != -1:
                header_bytes = bytes(header_buf[:sep])
                leftover = bytes(header_buf[sep + 4 :])
                break
            if len(header_buf) >= _MAX_ATTACH_HEADER_BYTES:
                raise McpClientError("Docker attach response headers exceeded limit.")
            chunk = await reader.read(4096)
            if not chunk:
                raise McpClientError("Docker attach closed before HTTP upgrade completed.")
            header_buf.extend(chunk)

        status_line = header_bytes.split(b"\r\n", 1)[0].decode("ascii", errors="replace")
        parts = status_line.split()
        try:
            status_code = int(parts[1]) if len(parts) >= 2 else 0
        except ValueError:
            status_code = 0
        if status_code not in (101, 200):
            raise McpClientError(f"Docker attach failed ({status_code}).")
        return reader, writer, leftover
    except BaseException:
        writer.close()
        try:
            await asyncio.wait_for(
                writer.wait_closed(),
                timeout=_STDIO_CLEANUP_CLOSE_TIMEOUT_SECONDS,
            )
        except Exception as close_exc:  # noqa: BLE001
            logger.debug("Docker attach close error: %s", type(close_exc).__name__)
        raise


class _DockerMuxReader:
    """Demultiplex Docker 8-byte framed stdout/stderr attach stream into stdout lines."""

    def __init__(self, reader: asyncio.StreamReader, initial_bytes: bytes = b"") -> None:
        self._reader = reader
        self._raw = bytearray(initial_bytes)
        self._stdout = bytearray()
        self._stderr = bytearray()
        self._eof = False

    @property
    def stderr_text(self) -> str:
        return self._stderr.decode("utf-8", errors="replace").strip()

    async def _fill_raw(self, needed: int) -> bool:
        while len(self._raw) < needed:
            if self._eof:
                return False
            chunk = await self._reader.read(8192)
            if not chunk:
                self._eof = True
                return False
            self._raw.extend(chunk)
        return True

    async def _read_next_frame(self) -> bool:
        if not await self._fill_raw(8):
            return False
        stream_type = self._raw[0]
        header_pad = bytes(self._raw[1:4])
        frame_len = int.from_bytes(self._raw[4:8], "big")
        if stream_type not in (0, 1, 2) or header_pad != b"\x00\x00\x00":
            raise McpClientError("Docker attach stream emitted invalid multiplex frame header.")
        del self._raw[:8]
        if not await self._fill_raw(frame_len):
            return False
        payload = bytes(self._raw[:frame_len])
        del self._raw[:frame_len]
        if stream_type == 1:
            self._stdout.extend(payload)
        elif stream_type == 2 and len(self._stderr) < _MAX_STDIO_STDERR_BYTES:
            remaining = _MAX_STDIO_STDERR_BYTES - len(self._stderr)
            self._stderr.extend(payload[:remaining])
        return True

    async def readline(self) -> bytes:
        while True:
            nl = self._stdout.find(b"\n")
            if nl != -1:
                line = bytes(self._stdout[: nl + 1])
                del self._stdout[: nl + 1]
                return line
            got = await self._read_next_frame()
            if not got:
                if self._stdout:
                    line = bytes(self._stdout)
                    self._stdout.clear()
                    return line
                return b""


async def _run_jsonrpc_stdio_exchange(
    *,
    send_bytes: Callable[[bytes], Awaitable[None]],
    read_line: Callable[[], Awaitable[bytes]],
    method_name: str,
    params: dict[str, Any],
    env: dict[str, str],
) -> Any:
    async def _send(msg: dict[str, Any]) -> None:
        await send_bytes((json.dumps(msg) + "\n").encode("utf-8"))

    async def _recv_id(expected_id: int) -> dict[str, Any]:
        while True:
            raw_line = await read_line()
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

    try:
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
    except McpClientError as exc:
        raise McpClientError(scrub_dict_secrets(str(exc), env)) from exc


async def _stdio_rpc_exchange_docker(
    *,
    command: str,
    args: list[str],
    env: dict[str, str],
    timeout_seconds: float,
    method_name: str,
    params: dict[str, Any],
    settings: Settings,
) -> Any:
    """Run Admin-gated stdio MCP inside an ephemeral hardened sandbox container via DOCKER_HOST."""
    from app.services.sandbox import (
        _cleanup_container,
        _kill_container,
        _make_docker_client,
    )

    payload = build_stdio_mcp_container_payload(
        command=command,
        args=args,
        env=env,
        settings=settings,
    )
    container_id: str | None = None
    writer: Any | None = None

    async with _make_docker_client(
        settings.docker_host,
        timeout=max(10.0, float(timeout_seconds) + 5.0),
    ) as client:

        async def _full_session() -> Any:
            nonlocal container_id, writer
            create_resp = await client.post("/containers/create", json=payload)
            if create_resp.status_code not in (200, 201):
                raise McpClientError(
                    f"MCP sandbox container create failed ({create_resp.status_code})."
                )
            container_id = str(create_resp.json()["Id"])

            # Attach before start so zero initial stdout bytes are lost.
            reader, writer, initial_bytes = await _open_docker_attach_stream(
                settings.docker_host,
                container_id,
                timeout_seconds=timeout_seconds,
            )

            start_resp = await client.post(f"/containers/{container_id}/start")
            if start_resp.status_code not in (200, 204, 304):
                raise McpClientError(
                    f"MCP sandbox container start failed ({start_resp.status_code})."
                )

            mux = _DockerMuxReader(reader, initial_bytes)

            async def _send_bytes(data: bytes) -> None:
                if writer is None:
                    raise McpClientError("MCP stdio stdin is unavailable.")
                writer.write(data)
                await writer.drain()

            return await _run_jsonrpc_stdio_exchange(
                send_bytes=_send_bytes,
                read_line=mux.readline,
                method_name=method_name,
                params=params,
                env=env,
            )

        async def _shielded_cleanup() -> None:
            if writer is not None:
                try:
                    writer.close()
                    await asyncio.wait_for(
                        writer.wait_closed(),
                        timeout=_STDIO_CLEANUP_CLOSE_TIMEOUT_SECONDS,
                    )
                except Exception as close_exc:  # noqa: BLE001
                    logger.debug("MCP stdio writer close error: %s", type(close_exc).__name__)
            if container_id is not None:
                await _kill_container(client, container_id)
                await _cleanup_container(client, container_id)

        try:
            return await asyncio.wait_for(_full_session(), timeout=timeout_seconds)
        except TimeoutError as exc:
            raise McpClientError("MCP stdio request timed out.") from exc
        except McpClientError as exc:
            raise McpClientError(scrub_dict_secrets(str(exc), env)) from exc
        finally:
            cleanup_task = asyncio.create_task(_shielded_cleanup())
            try:
                await asyncio.shield(cleanup_task)
            except asyncio.CancelledError:
                await cleanup_task
                raise


async def _stdio_rpc_exchange_local(
    *,
    command: str,
    args: list[str],
    env: dict[str, str],
    timeout_seconds: float,
    method_name: str,
    params: dict[str, Any],
) -> Any:
    """Deterministic local subprocess exchange used only when SANDBOX_MODE=mock (unit tests)."""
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

    async def _send_bytes(data: bytes) -> None:
        if proc.stdin is None:
            raise McpClientError("MCP stdio stdin is unavailable.")
        proc.stdin.write(data)
        await proc.stdin.drain()

    async def _read_line() -> bytes:
        if proc.stdout is None:
            raise McpClientError("MCP stdio stdout is unavailable.")
        return await proc.stdout.readline()

    try:
        return await asyncio.wait_for(
            _run_jsonrpc_stdio_exchange(
                send_bytes=_send_bytes,
                read_line=_read_line,
                method_name=method_name,
                params=params,
                env=env,
            ),
            timeout=timeout_seconds,
        )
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


async def _stdio_rpc_exchange(
    *,
    command: str,
    args: list[str],
    env: dict[str, str],
    timeout_seconds: float,
    method_name: str,
    params: dict[str, Any],
    settings: Settings | None = None,
) -> Any:
    """Admin-gated stdio MCP exchange: Docker sandbox in docker mode, local only in mock mode."""
    cfg = settings if settings is not None else get_settings()
    if cfg.sandbox_mode == "mock":
        return await _stdio_rpc_exchange_local(
            command=command,
            args=args,
            env=env,
            timeout_seconds=timeout_seconds,
            method_name=method_name,
            params=params,
        )
    return await _stdio_rpc_exchange_docker(
        command=command,
        args=args,
        env=env,
        timeout_seconds=timeout_seconds,
        method_name=method_name,
        params=params,
        settings=cfg,
    )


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
    settings: Settings | None = None,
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
            settings=settings,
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
    settings: Settings | None = None,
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
            settings=settings,
        )
    else:
        raise McpClientError(f"Unsupported MCP transport: {transport}")

    if isinstance(result, dict):
        is_err = bool(result.get("isError"))
        return result, is_err
    return result, False
