"""Tool approval policy, DB lifecycle, and Redis pub/sub pause/resume (AC-8.3, AC-8.4, §14)."""

import asyncio
import logging
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.rate_limit import get_redis_client
from app.db.base import utcnow
from app.db.models import ToolApproval, User
from app.db.session import get_session_factory
from app.services.tools import strip_null_bytes

logger = logging.getLogger(__name__)

# Tools auto-approved under 'safe_reads_auto' (§14 ruling #2).
SAFE_AUTO_TOOLS = frozenset(
    {
        "file_read",
        "file_list",
        "web_search",
        "web_fetch",
        "routine_list",
    }
)
# Tools that always ask under 'safe_reads_auto' (plus any 'mcp__*' tool).
ASK_ON_SAFE_READS_TOOLS = frozenset({"shell_exec", "file_write"})
# Tools subject to approval under 'approve_every' (all shell/file/MCP calls).
SHELL_FILE_TOOLS = frozenset({"shell_exec", "file_write", "file_read", "file_list"})


def approval_redis_channel(approval_id: uuid.UUID) -> str:
    return f"approval:{approval_id}"


DELEGATION_TOOLS = frozenset({"delegate_to_bot", "list_collaborator_bots"})
LEADER_TOOLS = frozenset({"run_workflow", "assign_to_member", "skip_workflow"})
MANAGEMENT_READ_TOOLS = frozenset(
    {"list_bots", "inspect_bot", "list_groups", "inspect_group", "list_workflows"}
)
MANAGEMENT_WRITE_TOOLS = frozenset(
    {
        "create_bot",
        "update_bot",
        "delete_bot",
        "create_group",
        "update_group",
        "add_group_member",
        "remove_group_member",
        "set_group_leader",
        "create_workflow",
        "update_workflow",
        "delete_workflow",
    }
)
ALWAYS_APPROVE_MANAGEMENT_TOOLS = frozenset({"delete_bot", "delete_workflow"})


def _bot_write_forces_approval(
    tool_name: str,
    arguments: dict[str, Any] | None,
    existing_mcp_server_ids: set[str] | None = None,
) -> bool:
    """Return True if bot write grants shell, auto_all, or adds new MCP servers (§17.2)."""
    if tool_name not in ("create_bot", "update_bot") or not isinstance(arguments, dict):
        return False
    policy = arguments.get("execution_policy")
    if isinstance(policy, str) and policy.strip().lower() == "auto_all":
        return True
    et = arguments.get("enabled_tools")
    if isinstance(et, dict):
        shell_val = et.get("shell")
        if shell_val is True or (
            isinstance(shell_val, (str, int, float))
            and str(shell_val).strip().lower() in {"true", "yes", "on", "y", "t", "1", "1.0"}
        ):
            return True
        raw_mcp = et.get("mcp_server_ids")
        if "mcp_server_ids" in et and isinstance(raw_mcp, (list, tuple, set)):
            new_ids = {str(x) for x in raw_mcp if x}
            if tool_name == "create_bot":
                if new_ids:
                    return True
            else:
                prev_ids = existing_mcp_server_ids if existing_mcp_server_ids is not None else set()
                if new_ids - prev_ids:
                    return True
    return False


def requires_approval(
    execution_policy: str,
    tool_name: str,
    *,
    arguments: dict[str, Any] | None = None,
    existing_mcp_server_ids: set[str] | None = None,
    normalized_approval_flags: dict[str, Any] | None = None,
) -> bool:
    """Return True if tool_name requires user approval under execution_policy (§14, §17.2)."""
    if (
        tool_name in DELEGATION_TOOLS
        or tool_name in LEADER_TOOLS
        or tool_name in MANAGEMENT_READ_TOOLS
    ):
        return False
    if tool_name in MANAGEMENT_WRITE_TOOLS:
        if tool_name in ALWAYS_APPROVE_MANAGEMENT_TOOLS:
            return True
        if isinstance(normalized_approval_flags, dict) and tool_name in (
            "create_bot",
            "update_bot",
        ):
            # Flags computed from the validated, pydantic-normalized payload (§17.2).
            if any(
                bool(normalized_approval_flags.get(k)) for k in ("shell", "auto_all", "mcp_added")
            ):
                return True
        elif _bot_write_forces_approval(tool_name, arguments, existing_mcp_server_ids):
            return True
        if execution_policy == "auto_all":
            return False
        # Both safe_reads_auto and approve_every require approval for management writes (§17.2).
        return True
    is_mcp = tool_name.startswith("mcp__")
    if execution_policy == "auto_all":
        return False
    if execution_policy == "approve_every":
        return tool_name in SHELL_FILE_TOOLS or is_mcp
    # Default: safe_reads_auto
    if tool_name.startswith("memory_") or tool_name in SAFE_AUTO_TOOLS:
        return False
    if tool_name in ASK_ON_SAFE_READS_TOOLS or is_mcp:
        return True
    return False


async def list_approvals(
    db: AsyncSession,
    *,
    user: User,
    status_filter: str | None = None,
    limit: int = 100,
) -> list[ToolApproval]:
    stmt = select(ToolApproval).where(ToolApproval.user_id == user.id)
    if status_filter:
        stmt = stmt.where(ToolApproval.status == status_filter)
    stmt = stmt.order_by(desc(ToolApproval.created_at)).limit(limit)
    rows = list((await db.execute(stmt)).scalars().all())

    # Opportunistically mark overdue pending rows expired.
    now = utcnow()
    changed = False
    for row in rows:
        exp = row.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=now.tzinfo)
        if row.status == "pending" and exp <= now:
            row.status = "expired"
            row.resolved_at = now
            changed = True
    if changed:
        await db.flush()
    if status_filter:
        rows = [r for r in rows if r.status == status_filter]
    return rows


async def create_approval(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    tool_call_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    timeout_seconds: int = 300,
    bot_id: uuid.UUID | None = None,
    bot_name: str | None = None,
) -> ToolApproval:
    now = utcnow()
    approval = ToolApproval(
        id=uuid.uuid4(),
        user_id=user_id,
        conversation_id=conversation_id,
        message_id=message_id,
        tool_call_id=strip_null_bytes(tool_call_id),
        tool_name=strip_null_bytes(tool_name),
        bot_id=bot_id,
        bot_name=strip_null_bytes(bot_name)[:120] if bot_name else None,
        arguments=strip_null_bytes(arguments),
        status="pending",
        expires_at=now + timedelta(seconds=timeout_seconds),
        resolved_at=None,
        created_at=now,
    )
    db.add(approval)
    await db.flush()
    return approval


async def resolve_approval(
    db: AsyncSession,
    *,
    approval_id: uuid.UUID,
    user: User,
    decision: str,
    settings: Settings,
) -> ToolApproval:
    """Resolve a pending approval owned by user and notify waiting stream via Redis pub/sub."""
    if decision not in ("approved", "denied"):
        raise AppError(400, "Invalid approval decision.", "bad_request")

    res = await db.execute(
        select(ToolApproval).where(
            ToolApproval.id == approval_id,
            ToolApproval.user_id == user.id,
        )
    )
    approval = res.scalar_one_or_none()
    if approval is None:
        raise AppError(404, "Approval not found.", "not_found")

    now = utcnow()
    exp = approval.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=now.tzinfo)

    if approval.status != "pending":
        raise AppError(409, f"Approval is already {approval.status}.", "approval_already_resolved")
    if exp <= now:
        approval.status = "expired"
        approval.resolved_at = now
        await db.commit()
        await _publish_approval_decision(approval.id, "expired", settings)
        raise AppError(409, "Approval has expired.", "approval_expired")

    approval.status = decision
    approval.resolved_at = now
    await db.commit()
    await db.refresh(approval)

    await _publish_approval_decision(approval.id, decision, settings)
    return approval


async def _publish_approval_decision(
    approval_id: uuid.UUID, decision: str, settings: Settings
) -> None:
    try:
        redis = await get_redis_client(settings)
        await redis.publish(approval_redis_channel(approval_id), decision)
    except Exception as exc:  # noqa: BLE001 - DB polling fallback still completes wait
        logger.debug("Redis approval publish skipped: %s", type(exc).__name__)


async def _check_approval_status_db(approval_id: uuid.UUID) -> tuple[str, bool]:
    """Return (status, is_expired) from DB using a fresh session."""
    factory = get_session_factory()
    async with factory() as session:
        res = await session.execute(select(ToolApproval).where(ToolApproval.id == approval_id))
        row = res.scalar_one_or_none()
        if row is None:
            return "expired", True
        now = utcnow()
        exp = row.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=now.tzinfo)
        if row.status == "pending" and exp <= now:
            row.status = "expired"
            row.resolved_at = now
            await session.commit()
            return "expired", True
        return row.status, row.status == "expired"


async def wait_for_approval(
    approval_id: uuid.UUID,
    *,
    cancel_event: asyncio.Event,
    settings: Settings,
    poll_interval_seconds: float = 0.2,
) -> str:
    """Wait until approval is 'approved', 'denied', 'expired', or 'cancelled'.

    Combines Redis pub/sub notification with DB status checks so races never hang.
    """
    channel = approval_redis_channel(approval_id)
    pubsub = None
    try:
        try:
            redis = await get_redis_client(settings)
            pubsub = redis.pubsub()
            await pubsub.subscribe(channel)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Redis approval subscribe skipped: %s", type(exc).__name__)
            pubsub = None

        while True:
            if cancel_event.is_set():
                return "cancelled"

            # Check DB first to avoid missing a decision published before subscribe completed.
            status_val, _ = await _check_approval_status_db(approval_id)
            if status_val in ("approved", "denied", "expired"):
                return status_val

            if pubsub is not None:
                try:
                    msg = await pubsub.get_message(
                        ignore_subscribe_messages=True,
                        timeout=poll_interval_seconds,
                    )
                    if msg is not None:
                        data = msg.get("data")
                        decoded = data.decode("utf-8") if isinstance(data, bytes) else str(data)
                        if decoded in ("approved", "denied", "expired"):
                            return decoded
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Redis pubsub read error: %s", type(exc).__name__)
                    await asyncio.sleep(poll_interval_seconds)
            else:
                await asyncio.sleep(poll_interval_seconds)
    finally:
        if pubsub is not None:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.aclose()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Redis pubsub cleanup error: %s", type(exc).__name__)


async def expire_or_deny_pending_approval(
    db: AsyncSession,
    *,
    approval_id: uuid.UUID,
    new_status: str,
) -> None:
    """Mark a still-pending approval as 'expired' or 'denied' during timeout/cancel (§16.4 #5)."""
    if new_status not in ("expired", "denied"):
        return
    res = await db.execute(select(ToolApproval).where(ToolApproval.id == approval_id))
    row = res.scalar_one_or_none()
    if row is not None and row.status == "pending":
        row.status = new_status
        row.resolved_at = utcnow()
        await db.flush()
