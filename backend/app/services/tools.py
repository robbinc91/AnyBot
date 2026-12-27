"""Agent tool registry, JSON schemas, and execution dispatch (§10.1, §14)."""

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.services.memory import create_memory, delete_memory_by_id, search_memories
from app.services.settings import get_sandbox_limits
from app.services.web_tools import run_web_fetch, run_web_search

ToolRisk = Literal["read", "write", "exec", "network"]
ToolCategory = Literal[
    "memory", "shell", "web_search", "routine", "mcp", "delegation", "management", "leader"
]


@dataclass
class ToolContext:
    db: AsyncSession
    settings: Settings
    user_id: uuid.UUID
    bot_id: uuid.UUID | None
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    # M2-BE-2 readiness (§14 ruling #2): headless routines fast-deny approval-required tools.
    headless_routine: bool = False
    # M4: delegation execution state & parent stream hook for live approval surfacing.
    headless_delegation: bool = False
    delegation_chain: tuple[uuid.UUID, ...] = ()
    delegation_depth: int = 0
    parent_stream: Any = None
    approval_conversation_id: uuid.UUID | None = None
    approval_message_id: uuid.UUID | None = None
    cancel_event: asyncio.Event | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolExecutionOutput:
    status: Literal["done", "error", "denied"]
    output: Any
    error: str | None = None
    truncated: bool = False
    output_file_id: str | None = None


ToolHandler = Callable[[ToolContext, dict[str, Any]], Awaitable[ToolExecutionOutput]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    risk: ToolRisk
    category: ToolCategory
    handler: ToolHandler
    pre_validate: (
        Callable[[ToolContext, dict[str, Any]], Awaitable[ToolExecutionOutput | None]] | None
    ) = None

    def to_openai_tool(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


# ---- Memory tools (AC-7.2) --------------------------------------------------


async def _handle_memory_save(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    content = str(args.get("content") or "").strip()
    if not content:
        return ToolExecutionOutput(status="error", output=None, error="content is required.")
    scope = str(args.get("scope") or "global").strip().lower()
    if scope not in ("global", "bot"):
        return ToolExecutionOutput(
            status="error", output=None, error="scope must be 'global' or 'bot'."
        )
    if scope == "bot" and ctx.bot_id is None:
        return ToolExecutionOutput(
            status="error", output=None, error="Cannot save bot-scoped memory without a bot."
        )
    raw_tags = args.get("tags")
    tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []

    mem = await create_memory(
        ctx.db,
        user_id=ctx.user_id,
        content=content,
        scope=scope,
        bot_id=ctx.bot_id if scope == "bot" else None,
        tags=tags,
        source="tool",
        source_conversation_id=ctx.conversation_id,
    )
    await ctx.db.commit()
    return ToolExecutionOutput(
        status="done",
        output={
            "id": str(mem.id),
            "scope": mem.scope,
            "bot_id": str(mem.bot_id) if mem.bot_id else None,
            "content": mem.content,
            "tags": mem.tags,
            "source": mem.source,
        },
    )


async def _handle_memory_search(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    query = str(args.get("query") or "").strip()
    scope_raw = args.get("scope")
    scope = str(scope_raw).strip().lower() if scope_raw in ("global", "bot") else None
    try:
        limit = max(1, min(int(args.get("limit") or 10), 50))
    except (TypeError, ValueError):
        limit = 10

    rows = await search_memories(
        ctx.db,
        user_id=ctx.user_id,
        query=query,
        scope=scope,
        bot_id=ctx.bot_id,
        include_global_with_bot=(scope is None),
        limit=limit,
    )
    return ToolExecutionOutput(
        status="done",
        output={
            "query": query,
            "results": [
                {
                    "id": str(m.id),
                    "scope": m.scope,
                    "bot_id": str(m.bot_id) if m.bot_id else None,
                    "content": m.content,
                    "tags": m.tags,
                    "source": m.source,
                }
                for m in rows
            ],
        },
    )


async def _handle_memory_delete(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    raw_id = str(args.get("memory_id") or args.get("id") or "").strip()
    try:
        memory_id = uuid.UUID(raw_id)
    except ValueError:
        return ToolExecutionOutput(
            status="error", output=None, error="Valid memory_id UUID is required."
        )

    deleted = await delete_memory_by_id(ctx.db, memory_id=memory_id, user_id=ctx.user_id)
    if not deleted:
        return ToolExecutionOutput(status="error", output=None, error="Memory not found.")
    await ctx.db.commit()
    return ToolExecutionOutput(status="done", output={"deleted": True, "id": str(memory_id)})


# ---- Web tools (AC-9.1–9.3) -------------------------------------------------


async def _handle_web_search(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    query = str(args.get("query") or "").strip()
    try:
        max_results = int(args.get("max_results") or 5)
    except (TypeError, ValueError):
        max_results = 5
    result = await run_web_search(ctx.db, ctx.settings, query=query, max_results=max_results)
    if result.get("error"):
        return ToolExecutionOutput(status="error", output=result, error=str(result["error"]))
    return ToolExecutionOutput(status="done", output=result)


async def _handle_web_fetch(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    url = str(args.get("url") or "").strip()
    result = await run_web_fetch(ctx.settings, url=url)
    if result.get("error"):
        return ToolExecutionOutput(
            status="error",
            output=result,
            error=str(result["error"]),
            truncated=bool(result.get("truncated", False)),
        )
    return ToolExecutionOutput(
        status="done",
        output=result,
        truncated=bool(result.get("truncated", False)),
    )


# ---- Sandboxed shell & file tools (AC-8.1–8.5) ------------------------------
# Delegates cleanly to app.services.sandbox when available.


def _load_sandbox():
    try:
        from app.services import sandbox

        return sandbox
    except ImportError:
        return None


def _sandbox_unavailable() -> ToolExecutionOutput:
    return ToolExecutionOutput(
        status="error",
        output=None,
        error="Sandbox runner module (app.services.sandbox) is not available.",
    )


async def _handle_shell_exec(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    sb = _load_sandbox()
    if sb is None:
        return _sandbox_unavailable()
    command = str(args.get("command") or "")
    if not command.strip():
        return ToolExecutionOutput(status="error", output=None, error="command is required.")
    ws = sb.get_user_workspace(ctx.user_id, ctx.settings)
    before_snap = sb.snapshot_workspace_files(ws)
    cpu_limit, memory_mb, timeout_seconds = await get_sandbox_limits(ctx.db, ctx.settings)
    res = await sb.run_shell_command(
        command,
        workspace_root=ws,
        cpu_limit=cpu_limit,
        memory_mb=memory_mb,
        timeout_seconds=timeout_seconds,
        settings=ctx.settings,
    )
    created_file_ids = await sb.register_changed_workspace_files(
        ctx.db,
        workspace_root=ws,
        before=before_snap,
        user_id=ctx.user_id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        bot_id=ctx.bot_id,
        settings=ctx.settings,
    )
    max_bytes = ctx.settings.shell_output_truncate_bytes
    stdout_trunc, s_cut = sb.truncate_utf8_bytes(res.stdout, max_bytes)
    stderr_trunc, e_cut = sb.truncate_utf8_bytes(res.stderr, max_bytes)
    truncated = s_cut or e_cut
    output_file_id: str | None = None
    if truncated:
        full_output = (
            f"=== STDOUT ===\n{res.stdout}\n=== STDERR ===\n{res.stderr}\n"
            f"=== EXIT CODE: {res.exit_code} ===\n"
        ).encode()
        short_id = uuid.uuid4().hex[:8]
        rec = await sb.register_tool_file(
            ctx.db,
            user_id=ctx.user_id,
            conversation_id=ctx.conversation_id,
            message_id=ctx.message_id,
            bot_id=ctx.bot_id,
            original_name=f"shell-output-{short_id}.txt",
            data=full_output,
            settings=ctx.settings,
            mime_type="text/plain",
        )
        output_file_id = str(rec.id)
    if created_file_ids or truncated:
        await ctx.db.commit()
    if output_file_id is None and created_file_ids:
        output_file_id = created_file_ids[0]

    payload = {
        "stdout": stdout_trunc,
        "stderr": stderr_trunc,
        "exit_code": res.exit_code,
        "duration_ms": res.duration_ms,
        "timed_out": res.timed_out,
        "truncated": truncated,
        "output_file_id": output_file_id,
        "created_file_ids": created_file_ids,
    }
    status: Literal["done", "error"] = (
        "done" if res.exit_code == 0 and not res.timed_out else "error"
    )
    return ToolExecutionOutput(
        status=status,
        output=payload,
        error=stderr_trunc.strip() or None if status == "error" else None,
        truncated=truncated,
        output_file_id=output_file_id,
    )


async def _handle_file_read(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    sb = _load_sandbox()
    if sb is None:
        return _sandbox_unavailable()
    path = str(args.get("path") or "").strip()
    if not path:
        return ToolExecutionOutput(status="error", output=None, error="path is required.")
    ws = sb.get_user_workspace(ctx.user_id, ctx.settings)
    try:
        res = sb.file_read_tool(ws, path)
    except sb.WorkspaceEscapeError as exc:
        return ToolExecutionOutput(status="error", output=None, error=str(exc))
    if res.get("error"):
        return ToolExecutionOutput(status="error", output=res, error=str(res["error"]))
    return ToolExecutionOutput(
        status="done",
        output=res,
        truncated=bool(res.get("truncated", False)),
    )


async def _handle_file_write(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    sb = _load_sandbox()
    if sb is None:
        return _sandbox_unavailable()
    path = str(args.get("path") or "").strip()
    content = str(args.get("content") if args.get("content") is not None else "")
    if not path:
        return ToolExecutionOutput(status="error", output=None, error="path is required.")
    ws = sb.get_user_workspace(ctx.user_id, ctx.settings)
    try:
        res, resolved, raw_bytes = sb.file_write_tool(ws, path, content)
    except sb.WorkspaceEscapeError as exc:
        return ToolExecutionOutput(status="error", output=None, error=str(exc))

    rec = await sb.register_tool_file(
        ctx.db,
        user_id=ctx.user_id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        bot_id=ctx.bot_id,
        original_name=resolved.name,
        data=raw_bytes,
        settings=ctx.settings,
    )
    await ctx.db.commit()
    res["output_file_id"] = str(rec.id)
    return ToolExecutionOutput(status="done", output=res, output_file_id=str(rec.id))


async def _handle_file_list(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    sb = _load_sandbox()
    if sb is None:
        return _sandbox_unavailable()
    path = str(args.get("path") or ".").strip() or "."
    ws = sb.get_user_workspace(ctx.user_id, ctx.settings)
    try:
        res = sb.file_list_tool(ws, path)
    except sb.WorkspaceEscapeError as exc:
        return ToolExecutionOutput(status="error", output=None, error=str(exc))
    if res.get("error"):
        return ToolExecutionOutput(status="error", output=res, error=str(res["error"]))
    return ToolExecutionOutput(status="done", output=res)


# ---- Routine tools (AC-10.1, §14) -------------------------------------------


async def _handle_routine_create(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    from sqlalchemy import select as sa_select

    from app.core.errors import AppError
    from app.db.models import User
    from app.schemas.routines import RoutineCreateRequest
    from app.services.routines import create_routine, to_routine_out

    if ctx.bot_id is None and not args.get("bot_id"):
        return ToolExecutionOutput(
            status="error", output=None, error="bot_id is required to create a routine."
        )
    try:
        bot_id = uuid.UUID(str(args["bot_id"])) if args.get("bot_id") else ctx.bot_id
        if bot_id is None:
            return ToolExecutionOutput(
                status="error", output=None, error="bot_id is required to create a routine."
            )
        conv_id = uuid.UUID(str(args["conversation_id"])) if args.get("conversation_id") else None
        tz_val = str(args.get("timezone") or "").strip()
        if not tz_val:
            u = (
                await ctx.db.execute(sa_select(User).where(User.id == ctx.user_id))
            ).scalar_one_or_none()
            tz_val = u.timezone if u and u.timezone else "UTC"
        payload = RoutineCreateRequest(
            bot_id=bot_id,
            name=str(args.get("name") or "").strip(),
            prompt=str(args.get("prompt") or "").strip(),
            schedule_type=str(args.get("schedule_type") or "").strip(),  # type: ignore[arg-type]
            schedule_expr=str(args.get("schedule_expr") or "").strip(),
            timezone=tz_val,
            delivery_mode=str(args.get("delivery_mode") or "dedicated").strip(),  # type: ignore[arg-type]
            conversation_id=conv_id,
        )
        routine = await create_routine(ctx.db, user_id=ctx.user_id, payload=payload)
        return ToolExecutionOutput(
            status="done",
            output=to_routine_out(routine).model_dump(mode="json"),
        )
    except (AppError, ValueError) as exc:
        msg = exc.message if isinstance(exc, AppError) else str(exc)
        return ToolExecutionOutput(status="error", output=None, error=msg)


async def _handle_routine_list(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    from sqlalchemy import select as sa_select

    from app.db.models import User
    from app.services.routines import list_routines

    user = (
        await ctx.db.execute(sa_select(User).where(User.id == ctx.user_id))
    ).scalar_one_or_none()
    if user is None:
        return ToolExecutionOutput(status="error", output=None, error="User not found.")

    bot_filter: uuid.UUID | None = None
    if args.get("bot_id"):
        try:
            bot_filter = uuid.UUID(str(args["bot_id"]))
        except (TypeError, ValueError):
            return ToolExecutionOutput(status="error", output=None, error="Invalid bot_id UUID.")
    status_filter = args.get("status") if args.get("status") in ("active", "paused") else None
    items = await list_routines(ctx.db, user=user, bot_id=bot_filter, status_filter=status_filter)
    return ToolExecutionOutput(
        status="done",
        output={"routines": [r.model_dump(mode="json") for r in items]},
    )


async def _handle_routine_update(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    from sqlalchemy import select as sa_select

    from app.core.errors import AppError
    from app.db.models import User
    from app.schemas.routines import RoutineUpdateRequest
    from app.services.routines import get_routine_out, update_routine

    raw_id = args.get("routine_id")
    if not raw_id:
        return ToolExecutionOutput(status="error", output=None, error="routine_id is required.")
    try:
        routine_id = uuid.UUID(str(raw_id))
        user = (
            await ctx.db.execute(sa_select(User).where(User.id == ctx.user_id))
        ).scalar_one_or_none()
        if user is None:
            return ToolExecutionOutput(status="error", output=None, error="User not found.")
        update_data: dict[str, Any] = {}
        for key in (
            "name",
            "prompt",
            "schedule_type",
            "schedule_expr",
            "timezone",
            "delivery_mode",
            "is_paused",
        ):
            if key in args and args[key] is not None:
                update_data[key] = args[key]
        if "conversation_id" in args:
            update_data["conversation_id"] = (
                uuid.UUID(str(args["conversation_id"])) if args["conversation_id"] else None
            )
        payload = RoutineUpdateRequest(**update_data)
        await update_routine(ctx.db, routine_id=routine_id, user=user, payload=payload)
        out = await get_routine_out(ctx.db, routine_id=routine_id, user=user)
        return ToolExecutionOutput(status="done", output=out.model_dump(mode="json"))
    except (AppError, ValueError) as exc:
        msg = exc.message if isinstance(exc, AppError) else str(exc)
        return ToolExecutionOutput(status="error", output=None, error=msg)


async def _handle_routine_delete(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    from sqlalchemy import select as sa_select

    from app.core.errors import AppError
    from app.db.models import User
    from app.services.routines import delete_routine

    raw_id = args.get("routine_id")
    if not raw_id:
        return ToolExecutionOutput(status="error", output=None, error="routine_id is required.")
    try:
        routine_id = uuid.UUID(str(raw_id))
        user = (
            await ctx.db.execute(sa_select(User).where(User.id == ctx.user_id))
        ).scalar_one_or_none()
        if user is None:
            return ToolExecutionOutput(status="error", output=None, error="User not found.")
        await delete_routine(ctx.db, routine_id=routine_id, user=user)
        return ToolExecutionOutput(status="done", output={"deleted": True, "id": str(routine_id)})
    except (AppError, ValueError) as exc:
        msg = exc.message if isinstance(exc, AppError) else str(exc)
        return ToolExecutionOutput(status="error", output=None, error=msg)


BUILTIN_TOOLS: dict[str, ToolSpec] = {
    "memory_save": ToolSpec(
        name="memory_save",
        description="Save a durable fact or preference to persistent memory.",
        parameters={
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "The fact to remember."},
                "scope": {
                    "type": "string",
                    "enum": ["global", "bot"],
                    "description": "Scope: 'global' (user-wide) or 'bot' (bot-specific).",
                },
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional short tags for organizing the memory.",
                },
            },
            "required": ["content"],
        },
        risk="write",
        category="memory",
        handler=_handle_memory_save,
    ),
    "memory_search": ToolSpec(
        name="memory_search",
        description="Search persistent memories relevant to a query.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query."},
                "scope": {"type": "string", "enum": ["global", "bot"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["query"],
        },
        risk="read",
        category="memory",
        handler=_handle_memory_search,
    ),
    "memory_delete": ToolSpec(
        name="memory_delete",
        description="Delete a saved memory by its UUID.",
        parameters={
            "type": "object",
            "properties": {
                "memory_id": {"type": "string", "description": "UUID of the memory to delete."},
            },
            "required": ["memory_id"],
        },
        risk="write",
        category="memory",
        handler=_handle_memory_delete,
    ),
    "web_search": ToolSpec(
        name="web_search",
        description="Search the public web and return titles, URLs, and snippets.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query."},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 20},
            },
            "required": ["query"],
        },
        risk="network",
        category="web_search",
        handler=_handle_web_search,
    ),
    "web_fetch": ToolSpec(
        name="web_fetch",
        description="Fetch a public HTTP(S) URL and extract clean Markdown with title and URL.",
        parameters={
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Public HTTP or HTTPS URL to fetch."},
            },
            "required": ["url"],
        },
        risk="network",
        category="web_search",
        handler=_handle_web_fetch,
    ),
    "shell_exec": ToolSpec(
        name="shell_exec",
        description="Execute a shell command inside the user's isolated sandbox workspace.",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell command to run in /workspace."},
            },
            "required": ["command"],
        },
        risk="exec",
        category="shell",
        handler=_handle_shell_exec,
    ),
    "file_read": ToolSpec(
        name="file_read",
        description="Read a text file inside the user's workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path inside /workspace."},
            },
            "required": ["path"],
        },
        risk="read",
        category="shell",
        handler=_handle_file_read,
    ),
    "file_write": ToolSpec(
        name="file_write",
        description="Write a file in the user workspace and attach it for download.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path inside /workspace."},
                "content": {"type": "string", "description": "UTF-8 content to write."},
            },
            "required": ["path", "content"],
        },
        risk="write",
        category="shell",
        handler=_handle_file_write,
    ),
    "routine_create": ToolSpec(
        name="routine_create",
        description="Create a scheduled recurring or one-off routine for this bot.",
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Short routine name."},
                "prompt": {"type": "string", "description": "Prompt executed on schedule."},
                "schedule_type": {
                    "type": "string",
                    "enum": ["cron", "interval", "once"],
                },
                "schedule_expr": {
                    "type": "string",
                    "description": "5-field cron, interval (e.g. '3600' or '1h'), or ISO datetime.",
                },
                "timezone": {"type": "string", "description": "IANA timezone (default user tz)."},
                "delivery_mode": {"type": "string", "enum": ["dedicated", "existing"]},
                "conversation_id": {
                    "type": "string",
                    "description": "Optional target thread UUID.",
                },
            },
            "required": ["name", "prompt", "schedule_type", "schedule_expr"],
        },
        risk="write",
        category="routine",
        handler=_handle_routine_create,
    ),
    "routine_list": ToolSpec(
        name="routine_list",
        description="List the current user's scheduled routines.",
        parameters={
            "type": "object",
            "properties": {
                "bot_id": {"type": "string", "description": "Optional bot UUID filter."},
                "status": {"type": "string", "enum": ["active", "paused"]},
            },
        },
        risk="read",
        category="routine",
        handler=_handle_routine_list,
    ),
    "routine_update": ToolSpec(
        name="routine_update",
        description="Update, pause, or resume a scheduled routine by UUID.",
        parameters={
            "type": "object",
            "properties": {
                "routine_id": {"type": "string", "description": "UUID of the routine."},
                "name": {"type": "string"},
                "prompt": {"type": "string"},
                "schedule_type": {"type": "string", "enum": ["cron", "interval", "once"]},
                "schedule_expr": {"type": "string"},
                "timezone": {"type": "string"},
                "is_paused": {"type": "boolean"},
            },
            "required": ["routine_id"],
        },
        risk="write",
        category="routine",
        handler=_handle_routine_update,
    ),
    "routine_delete": ToolSpec(
        name="routine_delete",
        description="Delete a scheduled routine by UUID.",
        parameters={
            "type": "object",
            "properties": {
                "routine_id": {"type": "string", "description": "UUID of the routine."},
            },
            "required": ["routine_id"],
        },
        risk="write",
        category="routine",
        handler=_handle_routine_delete,
    ),
    "file_list": ToolSpec(
        name="file_list",
        description="List files and directories inside the user's workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative dir path (default '.')."},
            },
        },
        risk="read",
        category="shell",
        handler=_handle_file_list,
    ),
}


# ---- Multi-bot delegation tools (M4, AC-13.1..AC-13.5) ----------------------


async def _handle_list_collaborator_bots(
    ctx: ToolContext, _args: dict[str, Any]
) -> ToolExecutionOutput:
    from app.services.delegation import list_collaborator_bots_for_tool

    return await list_collaborator_bots_for_tool(ctx)


async def _handle_delegate_to_bot(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    from app.services.delegation import run_delegate_to_bot_tool

    return await run_delegate_to_bot_tool(ctx, args)


BUILTIN_TOOLS["list_collaborator_bots"] = ToolSpec(
    name="list_collaborator_bots",
    description=(
        "List other bots owned by the same user that this bot is allowed to message or "
        "delegate tasks to."
    ),
    parameters={
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    risk="read",
    category="delegation",
    handler=_handle_list_collaborator_bots,
)

BUILTIN_TOOLS["delegate_to_bot"] = ToolSpec(
    name="delegate_to_bot",
    description=(
        "Delegate a task or send a message to another allowed bot owned by the same user. "
        "Use mode='sync' (default) to wait for the target bot's reply, or mode='async' to "
        "queue a background handoff into the target bot's conversation."
    ),
    parameters={
        "type": "object",
        "properties": {
            "target_bot": {
                "type": "string",
                "description": "Target bot UUID or exact name (case-insensitive).",
            },
            "task": {
                "type": "string",
                "description": "Clear instructions or question for the target bot.",
            },
            "context": {
                "type": "string",
                "description": "Optional additional context to pass to the target bot.",
            },
            "mode": {
                "type": "string",
                "enum": ["sync", "async"],
                "description": "Execution mode: 'sync' waits for reply, 'async' queues handoff.",
            },
        },
        "required": ["target_bot", "task"],
        "additionalProperties": False,
    },
    risk="read",
    category="delegation",
    handler=_handle_delegate_to_bot,
)


def get_enabled_tools_for_bot(enabled_tools: dict[str, Any] | None) -> list[ToolSpec]:
    """Return built-in ToolSpecs enabled by the bot's enabled_tools config."""
    cfg = enabled_tools or {}
    specs: list[ToolSpec] = []
    for spec in BUILTIN_TOOLS.values():
        if spec.category == "memory" and cfg.get("memory"):
            specs.append(spec)
        elif spec.category == "shell" and cfg.get("shell"):
            specs.append(spec)
        elif spec.category == "web_search" and cfg.get("web_search"):
            specs.append(spec)
        elif spec.category == "delegation" and cfg.get("delegation"):
            specs.append(spec)
        elif spec.category == "routine":
            specs.append(spec)
    return specs


def contains_null_byte(value: Any) -> bool:
    """Return True if value (recursively across dicts, lists, tuples, strings) contains NUL."""
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(contains_null_byte(k) or contains_null_byte(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(contains_null_byte(item) for item in value)
    return False


def strip_null_bytes(value: Any) -> Any:
    """Recursively strip NUL (\x00) characters so Postgres TEXT/JSONB writes never fail."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {strip_null_bytes(k): strip_null_bytes(v) for k, v in value.items()}
    if isinstance(value, list):
        return [strip_null_bytes(item) for item in value]
    if isinstance(value, tuple):
        return tuple(strip_null_bytes(item) for item in value)
    return value


def serialize_tool_output(output: Any) -> str:
    if isinstance(output, str):
        return output.replace("\x00", "")
    try:
        return json.dumps(strip_null_bytes(output), ensure_ascii=False)
    except (TypeError, ValueError):
        return str(output).replace("\x00", "")
