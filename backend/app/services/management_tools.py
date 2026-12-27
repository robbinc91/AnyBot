"""Milestone 5 default-bot management tools: oversight, CRUD, audit & SSE (§17.2, §17.6)."""

import asyncio
import uuid
from typing import Any

from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.models import (
    Bot,
    BotDelegation,
    Conversation,
    ConversationParticipant,
    ManagementAudit,
    Memory,
    Message,
    Routine,
    User,
    Workflow,
)
from app.schemas.bots import BotCreateRequest, BotUpdateRequest, EnabledTools
from app.schemas.conversations import RoomCreateRequest, RoomUpdateRequest
from app.schemas.workflows import WorkflowCreateRequest, WorkflowStepIn, WorkflowUpdateRequest
from app.services.bots import create_bot as svc_create_bot
from app.services.bots import delete_bot as svc_delete_bot
from app.services.bots import update_bot as svc_update_bot
from app.services.mcp import get_visible_server
from app.services.providers import get_visible_provider
from app.services.tools import ToolContext, ToolExecutionOutput, ToolSpec, strip_null_bytes
from app.services.workflows import (
    create_workflow as svc_create_workflow,
)
from app.services.workflows import (
    delete_workflow as svc_delete_workflow,
)
from app.services.workflows import (
    get_default_workflow_map,
    record_management_audit,
)
from app.services.workflows import (
    update_workflow as svc_update_workflow,
)

# Per-user in-process lock to serialize DEFAULT_BOT_MAX_BOTS check+insert alongside PG FOR UPDATE.
_user_create_locks: dict[uuid.UUID, asyncio.Lock] = {}

INSPECT_MAX_MESSAGES = 20
INSPECT_MESSAGE_MAX_CHARS = 1000


def _get_user_lock(user_id: uuid.UUID) -> asyncio.Lock:
    lock = _user_create_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _user_create_locks[user_id] = lock
    return lock


def _err(code: str, message: str, **extra: Any) -> ToolExecutionOutput:
    payload: dict[str, Any] = {"code": code, "message": message}
    payload.update(extra)
    return ToolExecutionOutput(status="error", output=payload, error=message)


def _try_parse_uuid(raw: Any) -> uuid.UUID | None:
    if isinstance(raw, uuid.UUID):
        return raw
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    try:
        return uuid.UUID(s)
    except ValueError:
        return None


def _bot_summary(bot: Bot) -> dict[str, Any]:
    return {
        "id": str(bot.id),
        "name": bot.name,
        "description": bot.description,
        "system_prompt": bot.system_prompt,
        "provider_id": str(bot.provider_id) if bot.provider_id else None,
        "model_id": bot.model_id,
        "temperature": bot.temperature,
        "enabled_tools": dict(bot.enabled_tools or {}),
        "execution_policy": bot.execution_policy,
        "is_default": bot.is_default,
    }


def _workflow_summary(wf: Workflow) -> dict[str, Any]:
    return {
        "id": str(wf.id),
        "room_id": str(wf.room_id),
        "name": wf.name,
        "description": wf.description,
        "rules": wf.rules,
        "is_default": wf.is_default,
        "steps": list(wf.steps or []),
    }


def _emit_workspace_changed(
    ctx: ToolContext,
    *,
    entity: str,
    action: str,
    entity_id: uuid.UUID,
) -> None:
    emitter = ctx.parent_stream
    if emitter is not None and hasattr(emitter, "emit"):
        emitter.emit(
            "workspace_changed",
            {"entity": entity, "action": action, "id": str(entity_id)},
        )


async def _ensure_default_bot_context(
    ctx: ToolContext,
) -> tuple[Bot, User, None] | tuple[None, None, ToolExecutionOutput]:
    """Server-side privilege enforcement (§17.2, AC-14.5, §17.6 #14)."""
    if ctx.headless_routine:
        return None, None, _err("forbidden", "Management tools are unavailable during routines.")
    if ctx.headless_delegation:
        return (
            None,
            None,
            _err("forbidden", "Management tools are unavailable during delegated runs."),
        )
    if ctx.extra.get("is_workflow_member") or ctx.extra.get("disallow_management_tools"):
        return (
            None,
            None,
            _err("forbidden", "Management tools are unavailable in this turn."),
        )
    if ctx.bot_id is None:
        return None, None, _err("forbidden", "Only the default bot can use management tools.")

    actor = (
        await ctx.db.execute(select(Bot).where(Bot.id == ctx.bot_id, Bot.user_id == ctx.user_id))
    ).scalar_one_or_none()
    if actor is None or not actor.is_default:
        return None, None, _err("forbidden", "Only the default bot can use management tools.")

    user = (await ctx.db.execute(select(User).where(User.id == ctx.user_id))).scalar_one_or_none()
    if user is None:
        return None, None, _err("not_found", "User not found.")

    return actor, user, None


async def _resolve_bot_ref(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    ref: Any,
) -> tuple[Bot | None, ToolExecutionOutput | None]:
    if not isinstance(ref, str) or not ref.strip():
        return None, _err("invalid_argument", "bot reference is required.")
    raw = ref.strip()
    parsed = _try_parse_uuid(raw)
    if parsed is not None:
        bot = (
            await db.execute(select(Bot).where(Bot.id == parsed, Bot.user_id == user_id))
        ).scalar_one_or_none()
        if bot is None:
            return None, _err("not_found", f"Bot '{raw}' not found.")
        return bot, None

    matches = list(
        (
            await db.execute(
                select(Bot)
                .where(Bot.user_id == user_id, func.lower(Bot.name) == raw.lower())
                .order_by(Bot.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    if not matches:
        return None, _err("not_found", f"Bot '{raw}' not found.")
    if len(matches) > 1:
        return None, _err(
            "ambiguous_name",
            f"Multiple bots match '{raw}'. Specify a bot UUID.",
            candidates=[{"id": str(b.id), "name": b.name} for b in matches],
        )
    return matches[0], None


async def _resolve_group_ref(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    ref: Any,
) -> tuple[Conversation | None, ToolExecutionOutput | None]:
    if not isinstance(ref, str) or not ref.strip():
        return None, _err("invalid_argument", "group reference is required.")
    raw = ref.strip()
    parsed = _try_parse_uuid(raw)
    if parsed is not None:
        room = (
            await db.execute(
                select(Conversation).where(
                    Conversation.id == parsed,
                    Conversation.user_id == user_id,
                    Conversation.kind == "room",
                )
            )
        ).scalar_one_or_none()
        if room is None:
            return None, _err("not_found", f"Group '{raw}' not found.")
        return room, None

    matches = list(
        (
            await db.execute(
                select(Conversation)
                .where(
                    Conversation.user_id == user_id,
                    Conversation.kind == "room",
                    func.lower(Conversation.title) == raw.lower(),
                )
                .order_by(Conversation.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    if not matches:
        return None, _err("not_found", f"Group '{raw}' not found.")
    if len(matches) > 1:
        return None, _err(
            "ambiguous_name",
            f"Multiple groups match '{raw}'. Specify a group UUID.",
            candidates=[{"id": str(r.id), "title": r.title} for r in matches],
        )
    return matches[0], None


async def _resolve_workflow_ref(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    ref: Any,
    room_id: uuid.UUID | None = None,
) -> tuple[Workflow | None, ToolExecutionOutput | None]:
    if not isinstance(ref, str) or not ref.strip():
        return None, _err("invalid_argument", "workflow reference is required.")
    raw = ref.strip()
    parsed = _try_parse_uuid(raw)
    if parsed is not None:
        stmt = select(Workflow).where(Workflow.id == parsed, Workflow.user_id == user_id)
        if room_id is not None:
            stmt = stmt.where(Workflow.room_id == room_id)
        wf = (await db.execute(stmt)).scalar_one_or_none()
        if wf is None:
            return None, _err("not_found", f"Workflow '{raw}' not found.")
        return wf, None

    stmt = select(Workflow).where(
        Workflow.user_id == user_id,
        func.lower(Workflow.name) == raw.lower(),
    )
    if room_id is not None:
        stmt = stmt.where(Workflow.room_id == room_id)
    matches = list((await db.execute(stmt.order_by(Workflow.created_at.asc()))).scalars().all())
    if not matches:
        return None, _err("not_found", f"Workflow '{raw}' not found.")
    if len(matches) > 1:
        return None, _err(
            "ambiguous_name",
            f"Multiple workflows match '{raw}'. Specify a workflow UUID.",
            candidates=[
                {"id": str(w.id), "name": w.name, "room_id": str(w.room_id)} for w in matches
            ],
        )
    return matches[0], None


async def _count_default_bot_created_bots(db: AsyncSession, *, user_id: uuid.UUID) -> int:
    """Count still-existing bots created by the default bot from management_audit (§17.2)."""
    res = await db.execute(
        select(func.count(func.distinct(ManagementAudit.target_id)))
        .select_from(ManagementAudit)
        .join(Bot, Bot.id == ManagementAudit.target_id)
        .where(
            ManagementAudit.user_id == user_id,
            ManagementAudit.action == "create_bot",
            ManagementAudit.target_id.is_not(None),
            Bot.user_id == user_id,
        )
    )
    return int(res.scalar_one() or 0)


async def _acquire_user_db_lock(db: AsyncSession, *, user_id: uuid.UUID) -> None:
    """Lock the user row on PostgreSQL to serialize bot creation cap checks (§17.6 #12)."""
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await db.execute(select(User.id).where(User.id == user_id).with_for_update())


async def _validate_mcp_server_ids(
    db: AsyncSession,
    *,
    user: User,
    mcp_ids: list[Any],
) -> tuple[list[str], ToolExecutionOutput | None]:
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_id in mcp_ids:
        uid = _try_parse_uuid(raw_id)
        if uid is None:
            return [], _err("invalid_argument", f"Invalid MCP server ID '{raw_id}'.")
        try:
            await get_visible_server(db, server_id=uid, user=user)
        except AppError as exc:
            return [], _err(exc.code, exc.message)
        s = str(uid)
        if s not in seen:
            seen.add(s)
            normalized.append(s)
    return normalized, None


async def _validate_steps_arg(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    room_id: uuid.UUID,
    raw_steps: Any,
) -> tuple[list[WorkflowStepIn] | None, ToolExecutionOutput | None]:
    if not isinstance(raw_steps, list) or not (1 <= len(raw_steps) <= 20):
        return None, _err("invalid_workflow_steps", "steps must be a list of 1 to 20 step objects.")
    part_res = await db.execute(
        select(ConversationParticipant.bot_id).where(
            ConversationParticipant.conversation_id == room_id
        )
    )
    participant_ids = set(part_res.scalars().all())

    parsed_steps: list[WorkflowStepIn] = []
    for idx, item in enumerate(raw_steps):
        if not isinstance(item, dict):
            return None, _err("invalid_workflow_steps", f"Step {idx} must be an object.")
        title = str(item.get("title") or "").strip()
        if not title or len(title) > 120:
            return None, _err(
                "invalid_workflow_steps", f"Step {idx} title must be 1..120 characters."
            )
        mode = str(item.get("mode") or "sequential").strip().lower()
        if mode not in ("sequential", "parallel"):
            return None, _err(
                "invalid_workflow_steps",
                f"Step {idx} mode must be 'sequential' or 'parallel'.",
            )
        instructions = str(item.get("instructions") or "")
        raw_bots = item.get("bot_ids")
        if raw_bots is None:
            raw_bots = item.get("bots")
        if not isinstance(raw_bots, list) or not (1 <= len(raw_bots) <= 10):
            return None, _err(
                "invalid_workflow_steps",
                f"Step {idx} must specify 1 to 10 bots in bot_ids.",
            )
        resolved_ids: list[uuid.UUID] = []
        for bref in raw_bots:
            bot, berr = await _resolve_bot_ref(db, user_id=user_id, ref=bref)
            if berr is not None or bot is None:
                return None, berr
            if bot.id not in participant_ids:
                return None, _err(
                    "invalid_workflow_step_bot",
                    f"Bot '{bot.name}' is not a participant of this group.",
                )
            if bot.id not in resolved_ids:
                resolved_ids.append(bot.id)
        step_id = _try_parse_uuid(item.get("id")) if item.get("id") else None
        parsed_steps.append(
            WorkflowStepIn(
                id=step_id,
                title=title,
                bot_ids=resolved_ids,
                instructions=instructions,
                mode=mode,  # type: ignore[arg-type]
            )
        )
    return parsed_steps, None


# ---- Read Tools (§17.2) -----------------------------------------------------


async def _handle_list_bots(ctx: ToolContext, _args: dict[str, Any]) -> ToolExecutionOutput:
    _, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or user is None:
        return err  # type: ignore[return-value]
    bots = list(
        (
            await ctx.db.execute(
                select(Bot)
                .where(Bot.user_id == user.id)
                .order_by(Bot.is_default.desc(), Bot.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return ToolExecutionOutput(
        status="done",
        output={
            "bots": [
                {
                    "id": str(b.id),
                    "name": b.name,
                    "description": b.description,
                    "is_default": b.is_default,
                    "provider_id": str(b.provider_id) if b.provider_id else None,
                    "model_id": b.model_id,
                    "temperature": b.temperature,
                    "enabled_tools": dict(b.enabled_tools or {}),
                    "execution_policy": b.execution_policy,
                    "created_at": b.created_at.isoformat(),
                    "updated_at": b.updated_at.isoformat(),
                }
                for b in bots
            ]
        },
    )


async def _handle_inspect_bot(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    _, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or user is None:
        return err  # type: ignore[return-value]

    bot, berr = await _resolve_bot_ref(ctx.db, user_id=user.id, ref=args.get("bot"))
    if berr is not None or bot is None:
        return berr  # type: ignore[return-value]

    valid_sections = {"config", "memories", "conversations", "routines", "delegations", "groups"}
    raw_include = args.get("include")
    if isinstance(raw_include, list) and raw_include:
        sections = [
            str(s).strip().lower() for s in raw_include if str(s).strip().lower() in valid_sections
        ]
        if not sections:
            sections = ["config"]
    else:
        sections = ["config", "memories", "conversations", "routines", "delegations", "groups"]

    result: dict[str, Any] = {"id": str(bot.id), "name": bot.name}

    if "config" in sections:
        result["config"] = _bot_summary(bot)

    if "memories" in sections:
        mems = list(
            (
                await ctx.db.execute(
                    select(Memory)
                    .where(
                        Memory.user_id == user.id, Memory.scope == "bot", Memory.bot_id == bot.id
                    )
                    .order_by(desc(Memory.updated_at))
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )
        result["memories"] = [
            {
                "id": str(m.id),
                "content": m.content,
                "tags": list(m.tags or []),
                "source": m.source,
                "updated_at": m.updated_at.isoformat(),
            }
            for m in mems
        ]

    if "conversations" in sections:
        convs = list(
            (
                await ctx.db.execute(
                    select(Conversation)
                    .where(
                        Conversation.user_id == user.id,
                        Conversation.bot_id == bot.id,
                        Conversation.kind == "chat",
                    )
                    .order_by(
                        func.coalesce(Conversation.last_message_at, Conversation.updated_at).desc()
                    )
                    .limit(10)
                )
            )
            .scalars()
            .all()
        )
        conv_ids = [c.id for c in convs]
        recent_messages: list[dict[str, Any]] = []
        if conv_ids:
            # §17.6 #16: at most the last 20 messages, each truncated to 1,000 characters.
            msgs = list(
                (
                    await ctx.db.execute(
                        select(Message)
                        .where(
                            Message.user_id == user.id,
                            Message.conversation_id.in_(conv_ids),
                        )
                        .order_by(desc(Message.created_at), desc(Message.seq))
                        .limit(INSPECT_MAX_MESSAGES)
                    )
                )
                .scalars()
                .all()
            )
            msgs.reverse()
            for m in msgs:
                content = m.content or ""
                if len(content) > INSPECT_MESSAGE_MAX_CHARS:
                    content = content[:INSPECT_MESSAGE_MAX_CHARS]
                recent_messages.append(
                    {
                        "id": str(m.id),
                        "conversation_id": str(m.conversation_id),
                        "role": m.role,
                        "content": content,
                        "status": m.status,
                        "created_at": m.created_at.isoformat(),
                    }
                )
        result["conversations"] = [
            {
                "id": str(c.id),
                "title": c.title,
                "is_archived": c.is_archived,
                "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None,
            }
            for c in convs
        ]
        result["recent_messages"] = recent_messages

    if "routines" in sections:
        routines = list(
            (
                await ctx.db.execute(
                    select(Routine)
                    .where(Routine.user_id == user.id, Routine.bot_id == bot.id)
                    .order_by(Routine.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        result["routines"] = [
            {
                "id": str(r.id),
                "name": r.name,
                "schedule_type": r.schedule_type,
                "is_enabled": r.is_enabled,
                "next_run_at": r.next_run_at.isoformat() if r.next_run_at else None,
            }
            for r in routines
        ]

    if "delegations" in sections:
        dels = list(
            (
                await ctx.db.execute(
                    select(BotDelegation)
                    .where(
                        BotDelegation.user_id == user.id,
                        or_(
                            BotDelegation.caller_bot_id == bot.id,
                            BotDelegation.target_bot_id == bot.id,
                        ),
                    )
                    .order_by(desc(BotDelegation.created_at))
                    .limit(20)
                )
            )
            .scalars()
            .all()
        )
        result["delegations"] = [
            {
                "id": str(d.id),
                "caller_bot_id": str(d.caller_bot_id) if d.caller_bot_id else None,
                "target_bot_id": str(d.target_bot_id) if d.target_bot_id else None,
                "mode": d.mode,
                "status": d.status,
                "task": d.task[:300],
                "created_at": d.created_at.isoformat(),
            }
            for d in dels
        ]

    if "groups" in sections:
        group_rows = (
            await ctx.db.execute(
                select(Conversation, ConversationParticipant)
                .join(
                    ConversationParticipant,
                    ConversationParticipant.conversation_id == Conversation.id,
                )
                .where(
                    Conversation.user_id == user.id,
                    Conversation.kind == "room",
                    ConversationParticipant.bot_id == bot.id,
                )
                .order_by(Conversation.created_at.asc())
            )
        ).all()
        result["groups"] = [
            {
                "id": str(room.id),
                "title": room.title,
                "is_leader": room.coordinator_bot_id == bot.id,
                "position": part.position,
            }
            for room, part in group_rows
        ]

    return ToolExecutionOutput(status="done", output=result)


async def _handle_list_groups(ctx: ToolContext, _args: dict[str, Any]) -> ToolExecutionOutput:
    from app.services.rooms import list_rooms

    _, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or user is None:
        return err  # type: ignore[return-value]
    rooms = await list_rooms(ctx.db, user=user)
    return ToolExecutionOutput(
        status="done",
        output={
            "groups": [
                {
                    "id": str(r.id),
                    "title": r.title,
                    "room_instructions": r.room_instructions,
                    "leader_bot_id": str(r.leader_bot_id) if r.leader_bot_id else None,
                    "workflow_max_turns": r.workflow_max_turns,
                    "default_workflow_id": (
                        str(r.default_workflow_id) if r.default_workflow_id else None
                    ),
                    "participants": [
                        {"bot_id": str(p.bot_id), "name": p.name, "position": p.position}
                        for p in r.participants
                    ],
                }
                for r in rooms
            ]
        },
    )


async def _handle_inspect_group(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    from app.services.rooms import get_room

    _, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or user is None:
        return err  # type: ignore[return-value]
    room_row, rerr = await _resolve_group_ref(ctx.db, user_id=user.id, ref=args.get("group"))
    if rerr is not None or room_row is None:
        return rerr  # type: ignore[return-value]

    room_out = await get_room(ctx.db, room_id=room_row.id, user=user)
    wfs = list(
        (
            await ctx.db.execute(
                select(Workflow)
                .where(Workflow.room_id == room_row.id, Workflow.user_id == user.id)
                .order_by(Workflow.is_default.desc(), Workflow.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return ToolExecutionOutput(
        status="done",
        output={
            "id": str(room_out.id),
            "title": room_out.title,
            "room_instructions": room_out.room_instructions,
            "leader_bot_id": str(room_out.leader_bot_id) if room_out.leader_bot_id else None,
            "workflow_max_turns": room_out.workflow_max_turns,
            "default_workflow_id": (
                str(room_out.default_workflow_id) if room_out.default_workflow_id else None
            ),
            "participants": [
                {
                    "bot_id": str(p.bot_id),
                    "name": p.name,
                    "description": p.description,
                    "position": p.position,
                }
                for p in room_out.participants
            ],
            "workflows": [_workflow_summary(w) for w in wfs],
        },
    )


async def _handle_list_workflows(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    _, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or user is None:
        return err  # type: ignore[return-value]
    group_ref = args.get("group")
    stmt = select(Workflow).where(Workflow.user_id == user.id)
    if group_ref:
        room, rerr = await _resolve_group_ref(ctx.db, user_id=user.id, ref=group_ref)
        if rerr is not None or room is None:
            return rerr  # type: ignore[return-value]
        stmt = stmt.where(Workflow.room_id == room.id)
    wfs = list(
        (await ctx.db.execute(stmt.order_by(Workflow.is_default.desc(), Workflow.created_at.asc())))
        .scalars()
        .all()
    )
    return ToolExecutionOutput(
        status="done",
        output={"workflows": [_workflow_summary(w) for w in wfs]},
    )


# ---- Write Tools: Validation & Handlers (§17.2, §17.6) ----------------------


APPROVAL_FLAGS_KEY = "_mgmt_approval_flags"


def _coerce_flag(value: Any) -> bool:
    """Mirror pydantic lax bool coercion so approval sees what will be stored."""
    try:
        return bool(EnabledTools.model_validate({"shell": value}).shell)
    except Exception:  # noqa: BLE001
        return bool(value)


def _normalized_mcp_ids(value: Any) -> set[str] | None:
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        out: set[str] = set()
        for x in value:
            uid = _try_parse_uuid(x)
            out.add(str(uid) if uid is not None else str(x))
        return out
    return None


async def _validate_create_bot(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[BotCreateRequest | None, Bot | None, User | None, ToolExecutionOutput | None]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, err

    # Check per-run cap (§17.2, §17.6 #2, #13).
    creates_in_run = int(ctx.extra.get("default_bot_creates_in_run", 0))
    if creates_in_run >= ctx.settings.default_bot_max_creates_per_run:
        return (
            None,
            None,
            None,
            _err(
                "max_creates_per_run_exceeded",
                f"Cannot create more than {ctx.settings.default_bot_max_creates_per_run} "
                "bots in a single user message.",
            ),
        )

    # Check per-user cap (§17.2, §17.6 #2, #4).
    existing_count = await _count_default_bot_created_bots(ctx.db, user_id=user.id)
    if existing_count >= ctx.settings.default_bot_max_bots:
        return (
            None,
            None,
            None,
            _err(
                "max_default_bot_bots_exceeded",
                f"Default-bot creation limit reached ({ctx.settings.default_bot_max_bots} bots).",
            ),
        )

    name = str(args.get("name") or "").strip()
    if not name or len(name) > 120:
        return None, None, None, _err("invalid_argument", "name must be 1..120 characters.")

    system_prompt = args.get("system_prompt")
    if system_prompt is None or not isinstance(system_prompt, str):
        return None, None, None, _err("invalid_argument", "system_prompt is required.")

    description = args.get("description")
    if description is not None and not isinstance(description, str):
        return None, None, None, _err("invalid_argument", "description must be a string.")

    # Default provider_id / model_id to default bot's when omitted (§17.2).
    if "provider_id" in args and args["provider_id"] is not None:
        provider_id = _try_parse_uuid(args["provider_id"])
        if provider_id is None:
            return None, None, None, _err("invalid_argument", "provider_id must be a valid UUID.")
        try:
            await get_visible_provider(ctx.db, provider_id=provider_id, user=user)
        except AppError as exc:
            return None, None, None, _err(exc.code, exc.message)
    else:
        provider_id = actor.provider_id

    if "model_id" in args and args["model_id"] is not None:
        model_id = str(args["model_id"]).strip() or None
    else:
        model_id = actor.model_id

    temperature = args.get("temperature", 0.7)
    try:
        temp_val = float(temperature)
        if not (0.0 <= temp_val <= 2.0):
            raise ValueError
    except (TypeError, ValueError):
        return (
            None,
            None,
            None,
            _err("invalid_argument", "temperature must be between 0.0 and 2.0."),
        )

    execution_policy = str(args.get("execution_policy") or "safe_reads_auto")
    if execution_policy not in ("safe_reads_auto", "approve_every", "auto_all"):
        return (
            None,
            None,
            None,
            _err(
                "invalid_argument",
                "execution_policy must be 'safe_reads_auto', 'approve_every', or 'auto_all'.",
            ),
        )

    raw_et = args.get("enabled_tools")
    et_dict: dict[str, Any] = {}
    if raw_et is not None:
        if not isinstance(raw_et, dict):
            return None, None, None, _err("invalid_argument", "enabled_tools must be an object.")
        et_dict = dict(raw_et)
        if "mcp_server_ids" in et_dict:
            if not isinstance(et_dict["mcp_server_ids"], list):
                return (
                    None,
                    None,
                    None,
                    _err("invalid_argument", "enabled_tools.mcp_server_ids must be a list."),
                )
            norm_mcp, merr = await _validate_mcp_server_ids(
                ctx.db, user=user, mcp_ids=et_dict["mcp_server_ids"]
            )
            if merr is not None:
                return None, None, None, merr
            et_dict["mcp_server_ids"] = norm_mcp

    try:
        enabled_tools_model = EnabledTools.model_validate(et_dict)
        payload = BotCreateRequest(
            name=name,
            description=description,
            system_prompt=system_prompt,
            provider_id=provider_id,
            model_id=model_id,
            temperature=temp_val,
            enabled_tools=enabled_tools_model,
            execution_policy=execution_policy,  # type: ignore[arg-type]
        )
    except Exception as exc:  # noqa: BLE001
        return None, None, None, _err("invalid_argument", f"Invalid bot parameters: {exc}")

    # Validate delegation allowlist if provided.
    if enabled_tools_model.delegation_allowed_bot_ids:
        raw_ids = list(dict.fromkeys(enabled_tools_model.delegation_allowed_bot_ids))
        found = set(
            (
                await ctx.db.execute(
                    select(Bot.id).where(Bot.id.in_(raw_ids), Bot.user_id == user.id)
                )
            )
            .scalars()
            .all()
        )
        if len(found) != len(raw_ids):
            return (
                None,
                None,
                None,
                _err("not_found", "One or more bots in delegation_allowed_bot_ids were not found."),
            )

    return payload, actor, user, None


async def _pre_validate_create_bot(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    payload, _, _, err = await _validate_create_bot(ctx, args)
    if err is None and payload is not None:
        et = payload.enabled_tools
        ctx.extra[APPROVAL_FLAGS_KEY] = {
            "shell": bool(et.shell),
            "auto_all": payload.execution_policy == "auto_all",
            "mcp_added": bool(et.mcp_server_ids),
        }
    return err


async def _handle_create_bot(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    lock = _get_user_lock(ctx.user_id)
    async with lock:
        await _acquire_user_db_lock(ctx.db, user_id=ctx.user_id)
        payload, actor, user, err = await _validate_create_bot(ctx, args)
        if err is not None or payload is None or actor is None or user is None:
            return err  # type: ignore[return-value]

        try:
            bot = await svc_create_bot(ctx.db, payload=payload, user=user, commit=False)
        except AppError as exc:
            return _err(exc.code, exc.message)

        ctx.extra["default_bot_creates_in_run"] = (
            int(ctx.extra.get("default_bot_creates_in_run", 0)) + 1
        )
        summary = _bot_summary(bot)
        await record_management_audit(
            ctx.db,
            user_id=user.id,
            actor_bot_id=actor.id,
            conversation_id=ctx.conversation_id,
            message_id=ctx.message_id,
            action="create_bot",
            target_type="bot",
            target_id=bot.id,
            before=None,
            after=summary,
        )
        await ctx.db.commit()
        _emit_workspace_changed(ctx, entity="bot", action="created", entity_id=bot.id)
        return ToolExecutionOutput(status="done", output=summary)


async def _validate_update_bot(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[
    Bot | None, BotUpdateRequest | None, Bot | None, User | None, ToolExecutionOutput | None
]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, None, err

    target, berr = await _resolve_bot_ref(ctx.db, user_id=user.id, ref=args.get("bot"))
    if berr is not None or target is None:
        return None, None, None, None, berr
    if target.is_default:
        return (
            None,
            None,
            None,
            None,
            _err("cannot_modify_default_bot", "The default bot cannot be updated via update_bot."),
        )

    # Record existing MCP server IDs for §17.6 #8 approval check.
    existing_mcp = {str(x) for x in (target.enabled_tools or {}).get("mcp_server_ids", []) if x}
    ctx.extra["_existing_mcp_server_ids"] = existing_mcp

    update_data: dict[str, Any] = {}
    for field_name in (
        "name",
        "description",
        "system_prompt",
        "model_id",
        "temperature",
        "execution_policy",
    ):
        if field_name in args:
            update_data[field_name] = args[field_name]

    if "provider_id" in args:
        if args["provider_id"] is None:
            update_data["provider_id"] = None
        else:
            pid = _try_parse_uuid(args["provider_id"])
            if pid is None:
                return (
                    None,
                    None,
                    None,
                    None,
                    _err("invalid_argument", "provider_id must be a valid UUID."),
                )
            try:
                await get_visible_provider(ctx.db, provider_id=pid, user=user)
            except AppError as exc:
                return None, None, None, None, _err(exc.code, exc.message)
            update_data["provider_id"] = pid

    if "enabled_tools" in args and args["enabled_tools"] is not None:
        if not isinstance(args["enabled_tools"], dict):
            return (
                None,
                None,
                None,
                None,
                _err("invalid_argument", "enabled_tools must be an object."),
            )
        et_patch = dict(args["enabled_tools"])
        if "mcp_server_ids" in et_patch:
            if not isinstance(et_patch["mcp_server_ids"], list):
                return (
                    None,
                    None,
                    None,
                    None,
                    _err("invalid_argument", "enabled_tools.mcp_server_ids must be a list."),
                )
            norm_mcp, merr = await _validate_mcp_server_ids(
                ctx.db, user=user, mcp_ids=et_patch["mcp_server_ids"]
            )
            if merr is not None:
                return None, None, None, None, merr
            et_patch["mcp_server_ids"] = norm_mcp
        update_data["enabled_tools"] = et_patch

    try:
        payload = BotUpdateRequest.model_validate(update_data)
    except Exception as exc:  # noqa: BLE001
        return (
            None,
            None,
            None,
            None,
            _err("invalid_argument", f"Invalid bot update parameters: {exc}"),
        )

    return target, payload, actor, user, None


async def _pre_validate_update_bot(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    target, payload, _, _, err = await _validate_update_bot(ctx, args)
    if err is None and target is not None and payload is not None:
        fields = payload.model_fields_set
        existing = dict(target.enabled_tools or {})
        shell_enabled = False
        mcp_added = False
        if "enabled_tools" in fields and payload.enabled_tools is not None:
            patch_fields = payload.enabled_tools.model_fields_set
            if "shell" in patch_fields:
                shell_enabled = bool(payload.enabled_tools.shell) and not bool(
                    existing.get("shell")
                )
            if "mcp_server_ids" in patch_fields:
                prev = _normalized_mcp_ids(existing.get("mcp_server_ids")) or set()
                new_ids = {str(x) for x in payload.enabled_tools.mcp_server_ids}
                mcp_added = bool(new_ids - prev)
        auto_all = (
            "execution_policy" in fields
            and payload.execution_policy == "auto_all"
            and target.execution_policy != "auto_all"
        )
        ctx.extra[APPROVAL_FLAGS_KEY] = {
            "shell": shell_enabled,
            "auto_all": auto_all,
            "mcp_added": mcp_added,
        }
    return err


async def _handle_update_bot(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    target, payload, actor, user, err = await _validate_update_bot(ctx, args)
    if err is not None or target is None or payload is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    before = _bot_summary(target)
    try:
        updated = await svc_update_bot(ctx.db, bot_id=target.id, payload=payload, user=user)
    except AppError as exc:
        return _err(exc.code, exc.message)

    after = _bot_summary(updated)
    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="update_bot",
        target_type="bot",
        target_id=updated.id,
        before=before,
        after=after,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="bot", action="updated", entity_id=updated.id)
    return ToolExecutionOutput(status="done", output=after)


async def _validate_delete_bot(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[Bot | None, Bot | None, User | None, ToolExecutionOutput | None]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, err
    target, berr = await _resolve_bot_ref(ctx.db, user_id=user.id, ref=args.get("bot"))
    if berr is not None or target is None:
        return None, None, None, berr
    if target.is_default:
        return (
            None,
            None,
            None,
            _err("default_bot_undeletable", "The default bot cannot be deleted."),
        )
    return target, actor, user, None


async def _pre_validate_delete_bot(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, err = await _validate_delete_bot(ctx, args)
    return err


async def _handle_delete_bot(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    target, actor, user, err = await _validate_delete_bot(ctx, args)
    if err is not None or target is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    before = _bot_summary(target)
    target_id = target.id
    try:
        # §17.6 #3: delete_bot tool archives the bot's conversations.
        await svc_delete_bot(ctx.db, bot_id=target_id, user=user, conversations_action="archive")
    except AppError as exc:
        return _err(exc.code, exc.message)

    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="delete_bot",
        target_type="bot",
        target_id=target_id,
        before=before,
        after=None,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="bot", action="deleted", entity_id=target_id)
    return ToolExecutionOutput(
        status="done",
        output={"deleted": True, "id": str(target_id), "name": before["name"]},
    )


async def _validate_create_group(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[RoomCreateRequest | None, Bot | None, User | None, ToolExecutionOutput | None]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, err

    title = str(args.get("title") or "").strip()
    if not title or len(title) > 200:
        return None, None, None, _err("invalid_argument", "title must be 1..200 characters.")

    raw_members = args.get("members")
    if not isinstance(raw_members, list):
        return None, None, None, _err("invalid_argument", "members must be a list of bots.")

    member_ids: list[uuid.UUID] = []
    for ref in raw_members:
        bot, berr = await _resolve_bot_ref(ctx.db, user_id=user.id, ref=ref)
        if berr is not None or bot is None:
            return None, None, None, berr
        if bot.id not in member_ids:
            member_ids.append(bot.id)

    # §17.6 #6: create_group requires 2..10 distinct members.
    if len(member_ids) < 2:
        return (
            None,
            None,
            None,
            _err("min_participants_required", "A group requires at least 2 distinct member bots."),
        )
    if len(member_ids) > 10:
        return (
            None,
            None,
            None,
            _err("max_participants_exceeded", "A group allows at most 10 distinct member bots."),
        )

    leader_id: uuid.UUID | None = None
    if args.get("leader") is not None:
        lbot, lerr = await _resolve_bot_ref(ctx.db, user_id=user.id, ref=args.get("leader"))
        if lerr is not None or lbot is None:
            return None, None, None, lerr
        if lbot.id not in member_ids:
            return (
                None,
                None,
                None,
                _err("invalid_coordinator", "The leader must be one of the group's members."),
            )
        leader_id = lbot.id
    else:
        leader_id = member_ids[0]

    instructions = args.get("instructions")
    if instructions is not None and not isinstance(instructions, str):
        return None, None, None, _err("invalid_argument", "instructions must be a string.")

    payload = RoomCreateRequest(
        title=title,
        bot_ids=member_ids,
        room_instructions=instructions,
        routing_mode="leader",
        leader_bot_id=leader_id,
    )
    return payload, actor, user, None


async def _pre_validate_create_group(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, err = await _validate_create_group(ctx, args)
    return err


async def _handle_create_group(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    from app.services.rooms import create_room

    payload, actor, user, err = await _validate_create_group(ctx, args)
    if err is not None or payload is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    try:
        room_out = await create_room(ctx.db, payload=payload, user=user)
    except AppError as exc:
        return _err(exc.code, exc.message)

    after = {
        "id": str(room_out.id),
        "title": room_out.title,
        "room_instructions": room_out.room_instructions,
        "leader_bot_id": str(room_out.leader_bot_id) if room_out.leader_bot_id else None,
        "member_ids": [str(p.bot_id) for p in room_out.participants],
    }
    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="create_group",
        target_type="room",
        target_id=room_out.id,
        before=None,
        after=after,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="room", action="created", entity_id=room_out.id)
    return ToolExecutionOutput(status="done", output=after)


async def _validate_update_group(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[
    Conversation | None,
    RoomUpdateRequest | None,
    Bot | None,
    User | None,
    ToolExecutionOutput | None,
]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, None, err

    room, rerr = await _resolve_group_ref(ctx.db, user_id=user.id, ref=args.get("group"))
    if rerr is not None or room is None:
        return None, None, None, None, rerr

    update_data: dict[str, Any] = {}
    if "title" in args and args["title"] is not None:
        t = str(args["title"]).strip()
        if not t or len(t) > 200:
            return (
                None,
                None,
                None,
                None,
                _err("invalid_argument", "title must be 1..200 characters."),
            )
        update_data["title"] = t
    if "instructions" in args:
        if args["instructions"] is not None and not isinstance(args["instructions"], str):
            return (
                None,
                None,
                None,
                None,
                _err("invalid_argument", "instructions must be a string."),
            )
        update_data["room_instructions"] = args["instructions"]

    if not update_data:
        return (
            None,
            None,
            None,
            None,
            _err("invalid_argument", "At least one of title or instructions must be provided."),
        )

    try:
        payload = RoomUpdateRequest.model_validate(update_data)
    except Exception as exc:  # noqa: BLE001
        return None, None, None, None, _err("invalid_argument", f"Invalid group update: {exc}")

    return room, payload, actor, user, None


async def _pre_validate_update_group(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, _, err = await _validate_update_group(ctx, args)
    return err


async def _handle_update_group(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    from app.services.rooms import update_room

    room, payload, actor, user, err = await _validate_update_group(ctx, args)
    if err is not None or room is None or payload is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    before = {
        "id": str(room.id),
        "title": room.title,
        "room_instructions": room.room_instructions,
    }
    try:
        updated = await update_room(ctx.db, room_id=room.id, payload=payload, user=user)
    except AppError as exc:
        return _err(exc.code, exc.message)

    after = {
        "id": str(updated.id),
        "title": updated.title,
        "room_instructions": updated.room_instructions,
    }
    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="update_group",
        target_type="room",
        target_id=updated.id,
        before=before,
        after=after,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="room", action="updated", entity_id=updated.id)
    return ToolExecutionOutput(status="done", output=after)


async def _validate_add_group_member(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[Conversation | None, Bot | None, Bot | None, User | None, ToolExecutionOutput | None]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, None, err
    room, rerr = await _resolve_group_ref(ctx.db, user_id=user.id, ref=args.get("group"))
    if rerr is not None or room is None:
        return None, None, None, None, rerr
    bot, berr = await _resolve_bot_ref(ctx.db, user_id=user.id, ref=args.get("bot"))
    if berr is not None or bot is None:
        return None, None, None, None, berr

    parts = list(
        (
            await ctx.db.execute(
                select(ConversationParticipant.bot_id).where(
                    ConversationParticipant.conversation_id == room.id
                )
            )
        )
        .scalars()
        .all()
    )
    if bot.id in parts:
        return (
            None,
            None,
            None,
            None,
            _err("already_participant", "Bot is already a participant in this room."),
        )
    if len(parts) >= 10:
        return (
            None,
            None,
            None,
            None,
            _err("max_participants_exceeded", "A group room allows at most 10 participants."),
        )
    return room, bot, actor, user, None


async def _pre_validate_add_group_member(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, _, err = await _validate_add_group_member(ctx, args)
    return err


async def _handle_add_group_member(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    from app.services.rooms import add_room_participant, get_room

    room, bot, actor, user, err = await _validate_add_group_member(ctx, args)
    if err is not None or room is None or bot is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    before_room = await get_room(ctx.db, room_id=room.id, user=user)
    before = {"member_ids": [str(p.bot_id) for p in before_room.participants]}
    try:
        updated = await add_room_participant(ctx.db, room_id=room.id, bot_id=bot.id, user=user)
    except AppError as exc:
        return _err(exc.code, exc.message)

    after = {
        "id": str(updated.id),
        "title": updated.title,
        "added_bot_id": str(bot.id),
        "member_ids": [str(p.bot_id) for p in updated.participants],
    }
    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="add_group_member",
        target_type="room",
        target_id=updated.id,
        before=before,
        after=after,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="room", action="updated", entity_id=updated.id)
    return ToolExecutionOutput(status="done", output=after)


async def _validate_remove_group_member(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[Conversation | None, Bot | None, Bot | None, User | None, ToolExecutionOutput | None]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, None, err
    room, rerr = await _resolve_group_ref(ctx.db, user_id=user.id, ref=args.get("group"))
    if rerr is not None or room is None:
        return None, None, None, None, rerr
    bot, berr = await _resolve_bot_ref(ctx.db, user_id=user.id, ref=args.get("bot"))
    if berr is not None or bot is None:
        return None, None, None, None, berr

    parts = list(
        (
            await ctx.db.execute(
                select(ConversationParticipant.bot_id).where(
                    ConversationParticipant.conversation_id == room.id
                )
            )
        )
        .scalars()
        .all()
    )
    if bot.id not in parts:
        return None, None, None, None, _err("not_found", "Participant not found in room.")
    if len(parts) <= 2:
        return (
            None,
            None,
            None,
            None,
            _err("min_participants_required", "A group room must have at least 2 participants."),
        )
    return room, bot, actor, user, None


async def _pre_validate_remove_group_member(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, _, err = await _validate_remove_group_member(ctx, args)
    return err


async def _handle_remove_group_member(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    from app.services.rooms import get_room, remove_room_participant

    room, bot, actor, user, err = await _validate_remove_group_member(ctx, args)
    if err is not None or room is None or bot is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    before_room = await get_room(ctx.db, room_id=room.id, user=user)
    before = {
        "leader_bot_id": str(before_room.leader_bot_id) if before_room.leader_bot_id else None,
        "member_ids": [str(p.bot_id) for p in before_room.participants],
    }
    try:
        updated = await remove_room_participant(ctx.db, room_id=room.id, bot_id=bot.id, user=user)
    except AppError as exc:
        return _err(exc.code, exc.message)

    after = {
        "id": str(updated.id),
        "title": updated.title,
        "removed_bot_id": str(bot.id),
        "leader_bot_id": str(updated.leader_bot_id) if updated.leader_bot_id else None,
        "member_ids": [str(p.bot_id) for p in updated.participants],
    }
    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="remove_group_member",
        target_type="room",
        target_id=updated.id,
        before=before,
        after=after,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="room", action="updated", entity_id=updated.id)
    return ToolExecutionOutput(status="done", output=after)


async def _validate_set_group_leader(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[Conversation | None, Bot | None, Bot | None, User | None, ToolExecutionOutput | None]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, None, err
    room, rerr = await _resolve_group_ref(ctx.db, user_id=user.id, ref=args.get("group"))
    if rerr is not None or room is None:
        return None, None, None, None, rerr
    bot, berr = await _resolve_bot_ref(ctx.db, user_id=user.id, ref=args.get("bot"))
    if berr is not None or bot is None:
        return None, None, None, None, berr

    part = (
        await ctx.db.execute(
            select(ConversationParticipant).where(
                ConversationParticipant.conversation_id == room.id,
                ConversationParticipant.bot_id == bot.id,
            )
        )
    ).scalar_one_or_none()
    if part is None:
        return (
            None,
            None,
            None,
            None,
            _err("invalid_coordinator", "The leader must be a current member of the group."),
        )
    return room, bot, actor, user, None


async def _pre_validate_set_group_leader(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, _, err = await _validate_set_group_leader(ctx, args)
    return err


async def _handle_set_group_leader(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    from app.services.rooms import update_room

    room, bot, actor, user, err = await _validate_set_group_leader(ctx, args)
    if err is not None or room is None or bot is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    before = {"leader_bot_id": str(room.coordinator_bot_id) if room.coordinator_bot_id else None}
    try:
        updated = await update_room(
            ctx.db,
            room_id=room.id,
            payload=RoomUpdateRequest(leader_bot_id=bot.id),
            user=user,
        )
    except AppError as exc:
        return _err(exc.code, exc.message)

    after = {
        "id": str(updated.id),
        "title": updated.title,
        "leader_bot_id": str(updated.leader_bot_id) if updated.leader_bot_id else None,
    }
    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="set_group_leader",
        target_type="room",
        target_id=updated.id,
        before=before,
        after=after,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="room", action="updated", entity_id=updated.id)
    return ToolExecutionOutput(status="done", output=after)


async def _validate_create_workflow(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[
    Conversation | None,
    WorkflowCreateRequest | None,
    Bot | None,
    User | None,
    ToolExecutionOutput | None,
]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, None, err
    room, rerr = await _resolve_group_ref(ctx.db, user_id=user.id, ref=args.get("group"))
    if rerr is not None or room is None:
        return None, None, None, None, rerr

    name = str(args.get("name") or "").strip()
    if not name or len(name) > 120:
        return None, None, None, None, _err("invalid_argument", "name must be 1..120 characters.")

    steps, serr = await _validate_steps_arg(
        ctx.db, user_id=user.id, room_id=room.id, raw_steps=args.get("steps")
    )
    if serr is not None or steps is None:
        return None, None, None, None, serr

    payload = WorkflowCreateRequest(
        name=name,
        description=str(args.get("description") or ""),
        rules=str(args.get("rules") or ""),
        is_default=bool(args.get("is_default", False)),
        steps=steps,
    )
    return room, payload, actor, user, None


async def _pre_validate_create_workflow(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, _, err = await _validate_create_workflow(ctx, args)
    return err


async def _handle_create_workflow(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    room, payload, actor, user, err = await _validate_create_workflow(ctx, args)
    if err is not None or room is None or payload is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    try:
        wf = await svc_create_workflow(ctx.db, room_id=room.id, payload=payload, user=user)
    except AppError as exc:
        return _err(exc.code, exc.message)

    after = _workflow_summary(wf)
    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="create_workflow",
        target_type="workflow",
        target_id=wf.id,
        before=None,
        after=after,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="workflow", action="created", entity_id=wf.id)
    return ToolExecutionOutput(status="done", output=after)


async def _validate_update_workflow(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[
    Workflow | None,
    WorkflowUpdateRequest | None,
    Bot | None,
    User | None,
    ToolExecutionOutput | None,
]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, None, err
    wf, werr = await _resolve_workflow_ref(ctx.db, user_id=user.id, ref=args.get("workflow"))
    if werr is not None or wf is None:
        return None, None, None, None, werr

    update_data: dict[str, Any] = {}
    if "name" in args and args["name"] is not None:
        name = str(args["name"]).strip()
        if not name or len(name) > 120:
            return (
                None,
                None,
                None,
                None,
                _err("invalid_argument", "name must be 1..120 characters."),
            )
        update_data["name"] = name
    if "description" in args and args["description"] is not None:
        update_data["description"] = str(args["description"])
    if "rules" in args and args["rules"] is not None:
        update_data["rules"] = str(args["rules"])
    if "is_default" in args and args["is_default"] is not None:
        update_data["is_default"] = bool(args["is_default"])
    if "steps" in args and args["steps"] is not None:
        steps, serr = await _validate_steps_arg(
            ctx.db, user_id=user.id, room_id=wf.room_id, raw_steps=args["steps"]
        )
        if serr is not None or steps is None:
            return None, None, None, None, serr
        update_data["steps"] = steps

    payload = WorkflowUpdateRequest.model_validate(update_data)
    return wf, payload, actor, user, None


async def _pre_validate_update_workflow(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, _, err = await _validate_update_workflow(ctx, args)
    return err


async def _handle_update_workflow(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    wf, payload, actor, user, err = await _validate_update_workflow(ctx, args)
    if err is not None or wf is None or payload is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    before = _workflow_summary(wf)
    try:
        updated = await svc_update_workflow(ctx.db, workflow_id=wf.id, payload=payload, user=user)
    except AppError as exc:
        return _err(exc.code, exc.message)

    after = _workflow_summary(updated)
    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="update_workflow",
        target_type="workflow",
        target_id=updated.id,
        before=before,
        after=after,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="workflow", action="updated", entity_id=updated.id)
    return ToolExecutionOutput(status="done", output=after)


async def _validate_delete_workflow(
    ctx: ToolContext,
    args: dict[str, Any],
) -> tuple[Workflow | None, Bot | None, User | None, ToolExecutionOutput | None]:
    args = strip_null_bytes(args)
    actor, user, err = await _ensure_default_bot_context(ctx)
    if err is not None or actor is None or user is None:
        return None, None, None, err
    wf, werr = await _resolve_workflow_ref(ctx.db, user_id=user.id, ref=args.get("workflow"))
    if werr is not None or wf is None:
        return None, None, None, werr
    return wf, actor, user, None


async def _pre_validate_delete_workflow(
    ctx: ToolContext, args: dict[str, Any]
) -> ToolExecutionOutput | None:
    args = strip_null_bytes(args)
    _, _, _, err = await _validate_delete_workflow(ctx, args)
    return err


async def _handle_delete_workflow(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    args = strip_null_bytes(args)
    wf, actor, user, err = await _validate_delete_workflow(ctx, args)
    if err is not None or wf is None or actor is None or user is None:
        return err  # type: ignore[return-value]

    before = _workflow_summary(wf)
    wf_id = wf.id
    try:
        await svc_delete_workflow(ctx.db, workflow_id=wf_id, user=user)
    except AppError as exc:
        return _err(exc.code, exc.message)

    await record_management_audit(
        ctx.db,
        user_id=user.id,
        actor_bot_id=actor.id,
        conversation_id=ctx.conversation_id,
        message_id=ctx.message_id,
        action="delete_workflow",
        target_type="workflow",
        target_id=wf_id,
        before=before,
        after=None,
    )
    await ctx.db.commit()
    _emit_workspace_changed(ctx, entity="workflow", action="deleted", entity_id=wf_id)
    return ToolExecutionOutput(
        status="done",
        output={"deleted": True, "id": str(wf_id), "name": before["name"]},
    )


# ---- Tool Specs Registry ----------------------------------------------------

_ENABLED_TOOLS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "memory": {"type": "boolean"},
        "shell": {"type": "boolean"},
        "web_search": {"type": "boolean"},
        "mcp_server_ids": {"type": "array", "items": {"type": "string"}},
        "delegation": {"type": "boolean"},
        "delegation_allowed_bot_ids": {"type": "array", "items": {"type": "string"}},
    },
}

_WORKFLOW_STEPS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "minItems": 1,
    "maxItems": 20,
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "title": {"type": "string"},
            "bot_ids": {
                "type": "array",
                "minItems": 1,
                "maxItems": 10,
                "items": {"type": "string"},
                "description": "List of member bot UUIDs or exact names.",
            },
            "instructions": {"type": "string"},
            "mode": {"type": "string", "enum": ["sequential", "parallel"]},
        },
        "required": ["title", "bot_ids"],
    },
}

DEFAULT_BOT_MANAGEMENT_TOOLS: list[ToolSpec] = [
    ToolSpec(
        name="list_bots",
        description="List all bots owned by the user.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        risk="read",
        category="management",
        handler=_handle_list_bots,
    ),
    ToolSpec(
        name="inspect_bot",
        description=(
            "Inspect a bot owned by the user: config, memories, conversations, "
            "routines, delegations, and group memberships."
        ),
        parameters={
            "type": "object",
            "properties": {
                "bot": {"type": "string", "description": "Bot UUID or exact name."},
                "include": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": [
                            "config",
                            "memories",
                            "conversations",
                            "routines",
                            "delegations",
                            "groups",
                        ],
                    },
                },
            },
            "required": ["bot"],
            "additionalProperties": False,
        },
        risk="read",
        category="management",
        handler=_handle_inspect_bot,
    ),
    ToolSpec(
        name="list_groups",
        description="List all groups (rooms) owned by the user, including leaders and members.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        risk="read",
        category="management",
        handler=_handle_list_groups,
    ),
    ToolSpec(
        name="inspect_group",
        description="Inspect a group (room) including its leader, participants, and workflows.",
        parameters={
            "type": "object",
            "properties": {
                "group": {"type": "string", "description": "Group UUID or exact title."},
            },
            "required": ["group"],
            "additionalProperties": False,
        },
        risk="read",
        category="management",
        handler=_handle_inspect_group,
    ),
    ToolSpec(
        name="list_workflows",
        description="List workflows for a specific group or across all of the user's groups.",
        parameters={
            "type": "object",
            "properties": {
                "group": {
                    "type": "string",
                    "description": "Optional group UUID or exact title.",
                },
            },
            "additionalProperties": False,
        },
        risk="read",
        category="management",
        handler=_handle_list_workflows,
    ),
    ToolSpec(
        name="create_bot",
        description="Create a new specialist bot under the user's account.",
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "description": {"type": "string"},
                "system_prompt": {"type": "string"},
                "provider_id": {"type": "string"},
                "model_id": {"type": "string"},
                "temperature": {"type": "number"},
                "enabled_tools": _ENABLED_TOOLS_SCHEMA,
                "execution_policy": {
                    "type": "string",
                    "enum": ["safe_reads_auto", "approve_every", "auto_all"],
                },
            },
            "required": ["name", "system_prompt"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_create_bot,
        pre_validate=_pre_validate_create_bot,
    ),
    ToolSpec(
        name="update_bot",
        description="Update another bot's configuration (cannot target the default bot).",
        parameters={
            "type": "object",
            "properties": {
                "bot": {"type": "string", "description": "Bot UUID or exact name."},
                "name": {"type": "string"},
                "description": {"type": "string"},
                "system_prompt": {"type": "string"},
                "provider_id": {"type": ["string", "null"]},
                "model_id": {"type": ["string", "null"]},
                "temperature": {"type": "number"},
                "enabled_tools": _ENABLED_TOOLS_SCHEMA,
                "execution_policy": {
                    "type": "string",
                    "enum": ["safe_reads_auto", "approve_every", "auto_all"],
                },
            },
            "required": ["bot"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_update_bot,
        pre_validate=_pre_validate_update_bot,
    ),
    ToolSpec(
        name="delete_bot",
        description=(
            "Delete another bot and archive its conversations (cannot target the default bot)."
        ),
        parameters={
            "type": "object",
            "properties": {
                "bot": {"type": "string", "description": "Bot UUID or exact name."},
            },
            "required": ["bot"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_delete_bot,
        pre_validate=_pre_validate_delete_bot,
    ),
    ToolSpec(
        name="create_group",
        description="Create a new team group (room) with 2..10 member bots and an optional leader.",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "members": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 10,
                    "items": {"type": "string"},
                    "description": "List of member bot UUIDs or exact names.",
                },
                "leader": {
                    "type": "string",
                    "description": "Optional leader bot UUID or name (must be in members).",
                },
                "instructions": {"type": "string"},
            },
            "required": ["title", "members"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_create_group,
        pre_validate=_pre_validate_create_group,
    ),
    ToolSpec(
        name="update_group",
        description="Update a group's title and/or instructions.",
        parameters={
            "type": "object",
            "properties": {
                "group": {"type": "string", "description": "Group UUID or exact title."},
                "title": {"type": "string"},
                "instructions": {"type": ["string", "null"]},
            },
            "required": ["group"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_update_group,
        pre_validate=_pre_validate_update_group,
    ),
    ToolSpec(
        name="add_group_member",
        description="Add a bot to an existing group.",
        parameters={
            "type": "object",
            "properties": {
                "group": {"type": "string"},
                "bot": {"type": "string"},
            },
            "required": ["group", "bot"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_add_group_member,
        pre_validate=_pre_validate_add_group_member,
    ),
    ToolSpec(
        name="remove_group_member",
        description="Remove a bot from a group (promotes the next member if it was the leader).",
        parameters={
            "type": "object",
            "properties": {
                "group": {"type": "string"},
                "bot": {"type": "string"},
            },
            "required": ["group", "bot"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_remove_group_member,
        pre_validate=_pre_validate_remove_group_member,
    ),
    ToolSpec(
        name="set_group_leader",
        description="Designate or change a group's leader (must be a current member).",
        parameters={
            "type": "object",
            "properties": {
                "group": {"type": "string"},
                "bot": {"type": "string"},
            },
            "required": ["group", "bot"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_set_group_leader,
        pre_validate=_pre_validate_set_group_leader,
    ),
    ToolSpec(
        name="create_workflow",
        description="Create a workflow for a group with ordered sequential or parallel steps.",
        parameters={
            "type": "object",
            "properties": {
                "group": {"type": "string"},
                "name": {"type": "string"},
                "description": {"type": "string"},
                "rules": {"type": "string"},
                "steps": _WORKFLOW_STEPS_SCHEMA,
                "is_default": {"type": "boolean"},
            },
            "required": ["group", "name", "steps"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_create_workflow,
        pre_validate=_pre_validate_create_workflow,
    ),
    ToolSpec(
        name="update_workflow",
        description=(
            "Update an existing workflow's name, description, rules, steps, or default flag."
        ),
        parameters={
            "type": "object",
            "properties": {
                "workflow": {"type": "string"},
                "name": {"type": "string"},
                "description": {"type": "string"},
                "rules": {"type": "string"},
                "steps": _WORKFLOW_STEPS_SCHEMA,
                "is_default": {"type": "boolean"},
            },
            "required": ["workflow"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_update_workflow,
        pre_validate=_pre_validate_update_workflow,
    ),
    ToolSpec(
        name="delete_workflow",
        description="Delete a workflow from a group.",
        parameters={
            "type": "object",
            "properties": {
                "workflow": {"type": "string"},
            },
            "required": ["workflow"],
            "additionalProperties": False,
        },
        risk="write",
        category="management",
        handler=_handle_delete_workflow,
        pre_validate=_pre_validate_delete_workflow,
    ),
]


def get_management_tools_for_bot(bot: Bot | None) -> list[ToolSpec]:
    """Return management tools ONLY if bot is the user's default bot (§17.2)."""
    if bot is not None and bot.is_default:
        return list(DEFAULT_BOT_MANAGEMENT_TOOLS)
    return []


async def build_default_bot_system_prompt_section(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
) -> str:
    """Build injected system-prompt section with role & compact roster (§17.2)."""
    bots = list(
        (
            await db.execute(
                select(Bot)
                .where(Bot.user_id == user_id)
                .order_by(Bot.is_default.desc(), Bot.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    rooms = list(
        (
            await db.execute(
                select(Conversation)
                .where(Conversation.user_id == user_id, Conversation.kind == "room")
                .order_by(Conversation.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    default_wf_map = await get_default_workflow_map(
        db, room_ids=[r.id for r in rooms], user_id=user_id
    )
    bot_name_by_id = {b.id: b.name for b in bots}

    lines = [
        "[Default Bot Workspace Oversight]",
        (
            "You are the user's default bot. You are the only bot that can inspect and manage "
            "the user's other bots, groups (teams), leaders, and workflows using your management "
            "tools. Never fabricate IDs; use list/inspect tools when you need full details."
        ),
        "Bots:",
    ]
    for b in bots[:50]:
        role_tag = " [default]" if b.is_default else ""
        desc_part = f" — {strip_null_bytes(b.description)[:100]}" if b.description else ""
        lines.append(f"- {b.name}{role_tag} (id: {b.id}){desc_part}")

    if rooms:
        lines.append("Groups:")
        for r in rooms[:30]:
            leader_name = (
                bot_name_by_id.get(r.coordinator_bot_id, str(r.coordinator_bot_id))
                if r.coordinator_bot_id
                else "none"
            )
            wf_tag = " [has default workflow]" if r.id in default_wf_map else ""
            lines.append(f"- {r.title} (id: {r.id}, leader: {leader_name}){wf_tag}")
    else:
        lines.append("Groups: none yet.")

    return "\n".join(lines)
