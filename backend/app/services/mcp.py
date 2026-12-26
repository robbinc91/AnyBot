"""MCP server management, encrypted credentials, tool discovery, and runtime isolation."""

import json
import logging
import re
import uuid
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import DecryptionError, decrypt_secret, encrypt_secret, parse_master_key
from app.core.errors import AppError
from app.core.ssrf import SSRFBlockedError
from app.db.base import utcnow
from app.db.models import MCPServer, User
from app.db.session import get_session_factory
from app.schemas.mcp import (
    McpServerCreateRequest,
    McpServerOut,
    McpServerUpdateRequest,
    McpToolOut,
)
from app.services.mcp_client import (
    McpClientError,
    call_mcp_tool,
    list_mcp_tools,
    scrub_dict_secrets,
    validate_mcp_url,
)

logger = logging.getLogger(__name__)

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(value: str, fallback: str = "server") -> str:
    slug = _SLUG_RE.sub("_", value.strip().lower()).strip("_")
    return slug[:24] if slug else fallback


def make_namespaced_tool_name(server_slug: str, tool_name: str) -> str:
    """Build a collision-resistant 'mcp__<server>__<tool>' identifier."""
    s_slug = _slugify(server_slug, "server")
    t_slug = _SLUG_RE.sub("_", tool_name.strip().lower()).strip("_") or "tool"
    prefix = f"mcp__{s_slug}__"
    max_tool_len = max(8, 64 - len(prefix))
    return f"{prefix}{t_slug[:max_tool_len]}"


def _server_scope(server: MCPServer) -> str:
    return "server" if server.owner_user_id is None else "personal"


def _allow_private_for_server(server: MCPServer, settings: Settings) -> bool:
    return bool(settings.mcp_allow_private_urls and server.owner_user_id is None)


def to_mcp_server_out(server: MCPServer) -> McpServerOut:
    cached = server.cached_tools if isinstance(server.cached_tools, list) else []
    return McpServerOut(
        id=server.id,
        user_id=server.owner_user_id,
        scope=_server_scope(server),  # type: ignore[arg-type]
        name=server.name,
        transport=server.transport,  # type: ignore[arg-type]
        url=server.url,
        command=server.command,
        args=list(server.args) if isinstance(server.args, list) else [],
        has_headers=bool(server.has_headers),
        has_env=bool(server.has_env),
        health_status=server.health_status or "unknown",
        last_error=server.last_error,
        tool_count=len(cached),
        last_refreshed_at=server.tools_cached_at,
        created_at=server.created_at,
        updated_at=server.updated_at,
    )


def _encrypt_server_secrets(
    *,
    server_id: uuid.UUID,
    headers: dict[str, str],
    env: dict[str, str],
    settings: Settings,
) -> tuple[bytes | None, bytes | None, bool, bool]:
    has_headers = bool(headers)
    has_env = bool(env)
    if not has_headers and not has_env:
        return None, None, False, False
    payload = json.dumps({"headers": headers, "env": env}, ensure_ascii=False)
    master_key = parse_master_key(settings.master_encryption_key)
    ct, nonce = encrypt_secret(
        payload,
        table="mcp_servers",
        row_id=server_id,
        key=master_key,
    )
    return ct, nonce, has_headers, has_env


def _decrypt_server_secrets(
    server: MCPServer,
    settings: Settings,
) -> tuple[dict[str, str], dict[str, str]]:
    if not server.secrets_ciphertext or not server.secrets_nonce:
        return {}, {}
    try:
        master_key = parse_master_key(settings.master_encryption_key)
        raw = decrypt_secret(
            server.secrets_ciphertext,
            server.secrets_nonce,
            table="mcp_servers",
            row_id=server.id,
            key=master_key,
        )
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return {}, {}
        headers = parsed.get("headers") if isinstance(parsed.get("headers"), dict) else {}
        env = parsed.get("env") if isinstance(parsed.get("env"), dict) else {}
        return (
            {str(k): str(v) for k, v in headers.items()},
            {str(k): str(v) for k, v in env.items()},
        )
    except (DecryptionError, ValueError, TypeError) as exc:
        logger.warning(
            "Failed to decrypt secrets for MCP server %s: %s", server.id, type(exc).__name__
        )
        return {}, {}


def _clean_kv_dict(raw: dict[str, str] | None) -> dict[str, str]:
    if not raw:
        return {}
    return {str(k).strip(): str(v) for k, v in raw.items() if str(k).strip()}


async def list_visible_servers(db: AsyncSession, *, user: User) -> list[MCPServer]:
    """Return user's own personal servers plus all server-scoped (admin shared) servers."""
    stmt = (
        select(MCPServer)
        .where(or_(MCPServer.owner_user_id == user.id, MCPServer.owner_user_id.is_(None)))
        .order_by(MCPServer.created_at.asc())
    )
    return list((await db.execute(stmt)).scalars().all())


async def get_visible_server(db: AsyncSession, *, server_id: uuid.UUID, user: User) -> MCPServer:
    """Fetch a visible MCP server. Foreign personal servers return 404 even for Admins."""
    res = await db.execute(
        select(MCPServer).where(
            MCPServer.id == server_id,
            or_(MCPServer.owner_user_id == user.id, MCPServer.owner_user_id.is_(None)),
        )
    )
    server = res.scalar_one_or_none()
    if server is None:
        raise AppError(404, "MCP server not found.", "not_found")
    return server


async def _get_mutable_server(db: AsyncSession, *, server_id: uuid.UUID, user: User) -> MCPServer:
    """Fetch a server the user is permitted to modify/delete/refresh."""
    server = await get_visible_server(db, server_id=server_id, user=user)
    if server.owner_user_id is None and user.role != "admin":
        raise AppError(
            403,
            "Only administrators can modify server-scoped MCP servers.",
            "forbidden",
        )
    return server


async def create_server(
    db: AsyncSession,
    *,
    payload: McpServerCreateRequest,
    user: User,
    settings: Settings,
) -> MCPServer:
    scope = payload.scope
    if scope == "server" and user.role != "admin":
        raise AppError(
            403,
            "Only administrators can create server-scoped MCP servers.",
            "forbidden",
        )
    if payload.transport == "stdio" and user.role != "admin":
        raise AppError(
            403,
            "Only administrators can register stdio MCP servers.",
            "forbidden",
        )

    owner_id: uuid.UUID | None = None if scope == "server" else user.id
    allow_private = bool(settings.mcp_allow_private_urls and owner_id is None)

    url_val: str | None = None
    cmd_val: str | None = None
    if payload.transport in ("streamable-http", "sse"):
        if not payload.url or not payload.url.strip():
            raise AppError(422, "URL is required for HTTP/SSE MCP servers.", "validation_error")
        try:
            url_val = await validate_mcp_url(payload.url, allow_private=allow_private)
        except SSRFBlockedError as exc:
            raise AppError(422, str(exc), "ssrf_blocked") from exc
    elif payload.transport == "stdio":
        if not payload.command or not payload.command.strip():
            raise AppError(422, "Command is required for stdio MCP servers.", "validation_error")
        cmd_val = payload.command.strip()

    server_id = uuid.uuid4()
    headers = _clean_kv_dict(payload.headers)
    env = _clean_kv_dict(payload.env)
    ct, nonce, has_headers, has_env = _encrypt_server_secrets(
        server_id=server_id,
        headers=headers,
        env=env,
        settings=settings,
    )
    now = utcnow()
    server = MCPServer(
        id=server_id,
        owner_user_id=owner_id,
        name=payload.name.strip(),
        transport=payload.transport,
        url=url_val,
        command=cmd_val,
        args=list(payload.args or []),
        secrets_ciphertext=ct,
        secrets_nonce=nonce,
        has_headers=has_headers,
        has_env=has_env,
        health_status="unknown",
        is_enabled=True,
        cached_tools=[],
        created_at=now,
        updated_at=now,
    )
    db.add(server)
    await db.commit()
    await db.refresh(server)
    return server


async def update_server(
    db: AsyncSession,
    *,
    server_id: uuid.UUID,
    payload: McpServerUpdateRequest,
    user: User,
    settings: Settings,
) -> MCPServer:
    server = await _get_mutable_server(db, server_id=server_id, user=user)
    fields = payload.model_fields_set

    new_scope = _server_scope(server)
    if "scope" in fields and payload.scope is not None:
        if payload.scope == "server" and user.role != "admin":
            raise AppError(
                403,
                "Only administrators can assign server scope.",
                "forbidden",
            )
        new_scope = payload.scope
        server.owner_user_id = None if new_scope == "server" else user.id

    new_transport = (
        payload.transport if ("transport" in fields and payload.transport) else server.transport
    )
    if new_transport == "stdio" and user.role != "admin":
        raise AppError(
            403,
            "Only administrators can configure stdio MCP servers.",
            "forbidden",
        )
    server.transport = new_transport

    if "name" in fields and payload.name is not None:
        server.name = payload.name.strip()
    if "args" in fields and payload.args is not None:
        server.args = list(payload.args)

    allow_private = bool(settings.mcp_allow_private_urls and server.owner_user_id is None)

    if server.transport in ("streamable-http", "sse"):
        candidate_url = payload.url if "url" in fields else server.url
        if not candidate_url or not candidate_url.strip():
            raise AppError(422, "URL is required for HTTP/SSE MCP servers.", "validation_error")
        try:
            server.url = await validate_mcp_url(candidate_url, allow_private=allow_private)
        except SSRFBlockedError as exc:
            raise AppError(422, str(exc), "ssrf_blocked") from exc
        server.command = None
    else:
        candidate_cmd = payload.command if "command" in fields else server.command
        if not candidate_cmd or not candidate_cmd.strip():
            raise AppError(422, "Command is required for stdio MCP servers.", "validation_error")
        server.command = candidate_cmd.strip()
        server.url = None

    if "headers" in fields or "env" in fields:
        existing_headers, existing_env = _decrypt_server_secrets(server, settings)
        new_headers = _clean_kv_dict(payload.headers) if "headers" in fields else existing_headers
        new_env = _clean_kv_dict(payload.env) if "env" in fields else existing_env
        ct, nonce, has_headers, has_env = _encrypt_server_secrets(
            server_id=server.id,
            headers=new_headers,
            env=new_env,
            settings=settings,
        )
        server.secrets_ciphertext = ct
        server.secrets_nonce = nonce
        server.has_headers = has_headers
        server.has_env = has_env

    server.updated_at = utcnow()
    await db.commit()
    await db.refresh(server)
    return server


async def delete_server(
    db: AsyncSession,
    *,
    server_id: uuid.UUID,
    user: User,
) -> None:
    server = await _get_mutable_server(db, server_id=server_id, user=user)
    await db.delete(server)
    await db.commit()


async def refresh_server(
    db: AsyncSession,
    *,
    server_id: uuid.UUID,
    user: User,
    settings: Settings,
) -> MCPServer:
    """Discover tools from an MCP server and cache them. Failures mark health_status='unhealthy'."""
    server = await _get_mutable_server(db, server_id=server_id, user=user)
    headers, env = _decrypt_server_secrets(server, settings)
    allow_private = _allow_private_for_server(server, settings)
    now = utcnow()

    try:
        if server.transport in ("streamable-http", "sse"):
            if not server.url:
                raise McpClientError("MCP server URL is missing.")
            await validate_mcp_url(server.url, allow_private=allow_private)
        elif server.transport == "stdio" and user.role != "admin":
            raise AppError(403, "Only administrators can run stdio MCP servers.", "forbidden")

        tools = await list_mcp_tools(
            transport=server.transport,
            url=server.url,
            command=server.command,
            args=list(server.args) if isinstance(server.args, list) else [],
            headers=headers,
            env=env,
            timeout_seconds=settings.mcp_timeout_seconds,
            allow_private=allow_private,
            settings=settings,
        )
        server.cached_tools = tools
        server.tools_cached_at = now
        server.health_status = "healthy"
        server.last_error = None
    except AppError:
        raise
    except SSRFBlockedError as exc:
        server.health_status = "unhealthy"
        server.last_error = str(exc)
    except httpx.TimeoutException:
        server.health_status = "unhealthy"
        server.last_error = f"MCP server timed out after {settings.mcp_timeout_seconds:.0f}s."
    except httpx.HTTPStatusError as exc:
        server.health_status = "unhealthy"
        server.last_error = scrub_dict_secrets(
            f"MCP server returned HTTP {exc.response.status_code}.", headers, env
        )
    except (McpClientError, httpx.RequestError, OSError, ValueError) as exc:
        server.health_status = "unhealthy"
        msg = str(exc) or type(exc).__name__
        server.last_error = scrub_dict_secrets(msg, headers, env)[:500]

    server.updated_at = now
    await db.commit()
    await db.refresh(server)
    return server


def list_server_tools_out(server: MCPServer) -> list[McpToolOut]:
    cached = server.cached_tools if isinstance(server.cached_tools, list) else []
    slug = _slugify(server.name, "server")
    items: list[McpToolOut] = []
    for entry in cached:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        items.append(
            McpToolOut(
                name=name,
                namespaced_name=make_namespaced_tool_name(slug, name),
                description=str(entry.get("description") or "").strip() or None,
                input_schema=entry.get("input_schema")
                if isinstance(entry.get("input_schema"), dict)
                else {"type": "object"},
            )
        )
    return items


async def _record_server_health(
    server_id: uuid.UUID,
    *,
    health_status: str,
    last_error: str | None,
) -> None:
    """Persist MCP health update on an isolated DB session so chat errors never roll it back."""
    try:
        factory = get_session_factory()
        async with factory() as session:
            res = await session.execute(select(MCPServer).where(MCPServer.id == server_id))
            srv = res.scalar_one_or_none()
            if srv is None:
                return
            srv.health_status = health_status
            srv.last_error = last_error[:500] if last_error else None
            srv.updated_at = utcnow()
            await session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not persist MCP health update: %s", type(exc).__name__)


async def build_mcp_tool_specs_for_bot(
    db: AsyncSession,
    *,
    user: User,
    enabled_tools_cfg: dict[str, Any] | None,
    settings: Settings,
) -> list[Any]:
    """Build isolated ToolSpec entries for all MCP servers enabled on a bot."""
    from app.services.tools import ToolContext, ToolExecutionOutput, ToolSpec

    raw_ids = (enabled_tools_cfg or {}).get("mcp_server_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return []

    server_uuids: list[uuid.UUID] = []
    for raw_id in raw_ids:
        try:
            server_uuids.append(uuid.UUID(str(raw_id)))
        except (TypeError, ValueError):
            continue
    if not server_uuids:
        return []

    res = await db.execute(
        select(MCPServer).where(
            MCPServer.id.in_(server_uuids),
            MCPServer.is_enabled.is_(True),
            or_(MCPServer.owner_user_id == user.id, MCPServer.owner_user_id.is_(None)),
        )
    )
    servers = list(res.scalars().all())
    if not servers:
        return []

    # Disambiguate colliding server slugs with a short server ID suffix.
    slug_counts: dict[str, int] = {}
    for srv in servers:
        s = _slugify(srv.name, "server")
        slug_counts[s] = slug_counts.get(s, 0) + 1

    specs: list[ToolSpec] = []
    seen_names: set[str] = set()

    for srv in servers:
        base_slug = _slugify(srv.name, "server")
        effective_slug = (
            f"{base_slug[:17]}_{srv.id.hex[:6]}" if slug_counts.get(base_slug, 0) > 1 else base_slug
        )
        cached = srv.cached_tools if isinstance(srv.cached_tools, list) else []
        for entry in cached:
            if not isinstance(entry, dict):
                continue
            raw_tool_name = str(entry.get("name") or "").strip()
            if not raw_tool_name:
                continue
            namespaced = make_namespaced_tool_name(effective_slug, raw_tool_name)
            if namespaced in seen_names:
                continue
            seen_names.add(namespaced)

            description = str(entry.get("description") or "").strip() or (
                f"MCP tool '{raw_tool_name}' from server '{srv.name}'."
            )
            schema = (
                entry.get("input_schema")
                if isinstance(entry.get("input_schema"), dict)
                else {"type": "object", "properties": {}}
            )

            # Bind loop variables cleanly in closure.
            bound_server_id = srv.id
            bound_tool_name = raw_tool_name

            async def _handler(
                ctx: ToolContext,
                args: dict[str, Any],
                _sid: uuid.UUID = bound_server_id,
                _tname: str = bound_tool_name,
            ) -> ToolExecutionOutput:
                s_res = await ctx.db.execute(
                    select(MCPServer).where(
                        MCPServer.id == _sid,
                        or_(
                            MCPServer.owner_user_id == ctx.user_id,
                            MCPServer.owner_user_id.is_(None),
                        ),
                    )
                )
                live_srv = s_res.scalar_one_or_none()
                if live_srv is None or not live_srv.is_enabled:
                    return ToolExecutionOutput(
                        status="error",
                        output=None,
                        error="MCP server is no longer available.",
                    )

                headers, env = _decrypt_server_secrets(live_srv, ctx.settings)
                allow_private = _allow_private_for_server(live_srv, ctx.settings)
                try:
                    if live_srv.transport in ("streamable-http", "sse"):
                        if not live_srv.url:
                            raise McpClientError("MCP server URL is missing.")
                        await validate_mcp_url(live_srv.url, allow_private=allow_private)
                    result_payload, is_err = await call_mcp_tool(
                        transport=live_srv.transport,
                        url=live_srv.url,
                        command=live_srv.command,
                        args=list(live_srv.args) if isinstance(live_srv.args, list) else [],
                        headers=headers,
                        env=env,
                        timeout_seconds=ctx.settings.mcp_timeout_seconds,
                        allow_private=allow_private,
                        tool_name=_tname,
                        arguments=args,
                        settings=ctx.settings,
                    )
                except SSRFBlockedError as exc:
                    err_msg = str(exc)
                    await _record_server_health(
                        live_srv.id, health_status="unhealthy", last_error=err_msg
                    )
                    return ToolExecutionOutput(status="error", output=None, error=err_msg)
                except httpx.TimeoutException:
                    err_msg = (
                        f"MCP server '{live_srv.name}' timed out after "
                        f"{ctx.settings.mcp_timeout_seconds:.0f}s."
                    )
                    await _record_server_health(
                        live_srv.id, health_status="unhealthy", last_error=err_msg
                    )
                    return ToolExecutionOutput(status="error", output=None, error=err_msg)
                except httpx.HTTPStatusError as exc:
                    err_msg = scrub_dict_secrets(
                        f"MCP server '{live_srv.name}' returned HTTP {exc.response.status_code}.",
                        headers,
                        env,
                    )
                    await _record_server_health(
                        live_srv.id, health_status="unhealthy", last_error=err_msg
                    )
                    return ToolExecutionOutput(status="error", output=None, error=err_msg)
                except (McpClientError, httpx.RequestError, OSError, ValueError) as exc:
                    raw_msg = str(exc) or type(exc).__name__
                    err_msg = scrub_dict_secrets(raw_msg, headers, env)[:500]
                    await _record_server_health(
                        live_srv.id, health_status="unhealthy", last_error=err_msg
                    )
                    return ToolExecutionOutput(status="error", output=None, error=err_msg)

                await _record_server_health(live_srv.id, health_status="healthy", last_error=None)
                if is_err:
                    return ToolExecutionOutput(
                        status="error",
                        output=result_payload,
                        error=f"MCP tool '{_tname}' returned an error result.",
                    )
                return ToolExecutionOutput(status="done", output=result_payload)

            specs.append(
                ToolSpec(
                    name=namespaced,
                    description=description,
                    parameters=schema,
                    risk="network",
                    category="mcp",
                    handler=_handler,
                )
            )

    return specs
