"""Bot-to-bot collaboration & delegation service (M4, AC-13.1..AC-13.5, §16.2, §16.4)."""

import asyncio
import logging
import time
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import DecryptionError
from app.db.base import utcnow
from app.db.models import Bot, BotDelegation, Conversation, Message, User
from app.db.session import get_session_factory
from app.schemas.conversations import DelegationOut
from app.services.conversations import get_owned_conversation
from app.services.llm.types import ChatMessage, ChatRequest
from app.services.mcp import build_mcp_tool_specs_for_bot
from app.services.memory import build_memory_context
from app.services.providers import create_adapter_for_provider
from app.services.settings import get_memory_injection_budget
from app.services.tools import (
    ToolContext,
    ToolExecutionOutput,
    get_enabled_tools_for_bot,
    strip_null_bytes,
)

logger = logging.getLogger(__name__)

_background_delegation_tasks: set[asyncio.Task[None]] = set()


async def wait_for_all_delegation_tasks() -> None:
    """Await all in-flight async delegation background tasks (used on shutdown / tests)."""
    tasks = list(_background_delegation_tasks)
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


class PausableDelegationTimer:
    """Tracks active compute budget, pausing during interactive approval waits (§16.4 #5)."""

    def __init__(
        self,
        timeout_seconds: float,
        cancel_event: asyncio.Event,
        parent_timer: "PausableDelegationTimer | None" = None,
    ) -> None:
        self.remaining = max(0.01, float(timeout_seconds))
        self.cancel_event = cancel_event
        self.parent_timer = parent_timer
        self.timed_out = False
        self._pause_count = 0
        self._running_since: float | None = None
        self._done = False
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._pause_count == 0:
            self._running_since = time.monotonic()
        self._task = asyncio.create_task(self._watch())

    def pause(self, approval_id: uuid.UUID | None = None) -> None:
        if self._pause_count == 0 and self._running_since is not None:
            elapsed = time.monotonic() - self._running_since
            self.remaining = max(0.0, self.remaining - elapsed)
            self._running_since = None
        self._pause_count += 1
        self._wake.set()
        if self.parent_timer is not None:
            self.parent_timer.pause(approval_id)

    def resume(self, approval_id: uuid.UUID | None = None) -> None:
        if self._pause_count > 0:
            self._pause_count -= 1
            if self._pause_count == 0 and not self._done:
                self._running_since = time.monotonic()
                self._wake.set()
        if self.parent_timer is not None:
            self.parent_timer.resume(approval_id)

    async def stop(self) -> None:
        self._done = True
        self._wake.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _watch(self) -> None:
        try:
            while not self._done and not self.cancel_event.is_set():
                if self._pause_count > 0:
                    self._wake.clear()
                    try:
                        await asyncio.wait_for(self._wake.wait(), timeout=0.2)
                    except TimeoutError:
                        pass
                    continue

                now = time.monotonic()
                if self._running_since is None:
                    self._running_since = now
                elapsed = now - self._running_since
                left = self.remaining - elapsed
                if left <= 0:
                    self.timed_out = True
                    self.cancel_event.set()
                    return

                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=min(0.05, left))
                except TimeoutError:
                    pass
        except asyncio.CancelledError:
            pass


def _parse_allowlist(caller_bot: Bot) -> set[uuid.UUID]:
    cfg = caller_bot.enabled_tools or {}
    raw = cfg.get("delegation_allowed_bot_ids") or []
    result: set[uuid.UUID] = set()
    for item in raw:
        try:
            result.add(uuid.UUID(str(item)))
        except (ValueError, TypeError):
            continue
    return result


async def list_collaborator_bots_for_tool(ctx: ToolContext) -> ToolExecutionOutput:
    """Return bots owned by the same user that caller is permitted to delegate to (§16.2)."""
    if ctx.bot_id is None:
        return ToolExecutionOutput(
            status="error",
            output={"error": "delegation_forbidden", "message": "No caller bot context."},
            error="No caller bot context.",
        )

    caller = (
        await ctx.db.execute(
            select(Bot).where(Bot.id == ctx.bot_id, Bot.user_id == ctx.user_id)
        )
    ).scalar_one_or_none()
    if caller is None or not (caller.enabled_tools or {}).get("delegation"):
        return ToolExecutionOutput(
            status="error",
            output={"error": "delegation_forbidden", "message": "Delegation is not enabled."},
            error="Delegation is not enabled.",
        )

    allowlist = _parse_allowlist(caller)
    stmt = (
        select(Bot)
        .where(Bot.user_id == ctx.user_id, Bot.id != caller.id)
        .order_by(Bot.created_at.asc())
    )
    if allowlist:
        stmt = stmt.where(Bot.id.in_(allowlist))
    bots = list((await ctx.db.execute(stmt)).scalars().all())
    return ToolExecutionOutput(
        status="done",
        output={
            "bots": [
                {"id": str(b.id), "name": b.name, "description": b.description}
                for b in bots
            ]
        },
    )


async def _persist_delegation_create(
    *,
    user_id: uuid.UUID,
    parent_conversation_id: uuid.UUID | None,
    parent_message_id: uuid.UUID | None,
    caller_bot_id: uuid.UUID | None,
    target_bot_id: uuid.UUID | None,
    target_conversation_id: uuid.UUID | None,
    depth: int,
    mode: str,
    task: str,
    context: str | None,
    status: str,
    response_text: str | None = None,
    error: str | None = None,
    duration_ms: int | None = None,
    completed: bool = False,
) -> BotDelegation:
    now = utcnow()
    row = BotDelegation(
        id=uuid.uuid4(),
        user_id=user_id,
        parent_conversation_id=parent_conversation_id,
        parent_message_id=parent_message_id,
        caller_bot_id=caller_bot_id,
        target_bot_id=target_bot_id,
        target_conversation_id=target_conversation_id,
        depth=max(1, depth),
        mode=mode,
        task=strip_null_bytes(task),
        context=strip_null_bytes(context) if context is not None else None,
        status=status,
        response_text=strip_null_bytes(response_text) if response_text is not None else None,
        error=strip_null_bytes(error) if error is not None else None,
        duration_ms=duration_ms,
        created_at=now,
        completed_at=now if completed else None,
    )
    factory = get_session_factory()
    async with factory() as session:
        session.add(row)
        await session.commit()
        await session.refresh(row)
    return row


async def _persist_delegation_update(
    delegation_id: uuid.UUID,
    *,
    status: str,
    target_conversation_id: uuid.UUID | None = None,
    response_text: str | None = None,
    error: str | None = None,
    duration_ms: int | None = None,
    completed: bool = True,
) -> None:
    factory = get_session_factory()
    async with factory() as session:
        row = (
            await session.execute(select(BotDelegation).where(BotDelegation.id == delegation_id))
        ).scalar_one_or_none()
        if row is None:
            return
        row.status = status
        if target_conversation_id is not None:
            row.target_conversation_id = target_conversation_id
        if response_text is not None:
            row.response_text = strip_null_bytes(response_text)
        if error is not None:
            row.error = strip_null_bytes(error)
        if duration_ms is not None:
            row.duration_ms = duration_ms
        if completed:
            row.completed_at = utcnow()
        await session.commit()


async def resolve_target_bot(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    caller_bot: Bot,
    target_ref: str,
) -> tuple[Bot | None, str | None, str | None, list[dict[str, str]] | None]:
    """Resolve target_bot by UUID first, then case-insensitive exact name (§16.2, §16.4 #3).

    Returns (target_bot, error_code, error_message, ambiguous_matches).
    """
    cleaned = target_ref.strip()
    if not cleaned:
        return None, "delegation_forbidden", "target_bot is required.", None

    target: Bot | None = None
    parsed_uuid: uuid.UUID | None = None
    try:
        parsed_uuid = uuid.UUID(cleaned)
    except (ValueError, TypeError):
        parsed_uuid = None

    if parsed_uuid is not None:
        target = (
            await db.execute(
                select(Bot).where(Bot.id == parsed_uuid, Bot.user_id == user_id)
            )
        ).scalar_one_or_none()
        if target is None:
            return None, "delegation_forbidden", "Target bot not found or not accessible.", None
    else:
        matches = list(
            (
                await db.execute(
                    select(Bot)
                    .where(
                        Bot.user_id == user_id,
                        func.lower(Bot.name) == cleaned.lower(),
                    )
                    .order_by(Bot.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        if not matches:
            return None, "delegation_forbidden", "Target bot not found or not accessible.", None
        if len(matches) > 1:
            return (
                None,
                "ambiguous_bot_name",
                f"Multiple bots match '{cleaned}'. Retry with target_bot set to a UUID.",
                [{"id": str(b.id), "name": b.name} for b in matches],
            )
        target = matches[0]

    if target.id == caller_bot.id:
        return target, "delegation_forbidden", "A bot cannot delegate to itself.", None

    allowlist = _parse_allowlist(caller_bot)
    if allowlist and target.id not in allowlist:
        return (
            target,
            "delegation_forbidden",
            f"Bot '{target.name}' is not in the allowed delegation list.",
            None,
        )

    return target, None, None, None


def _compose_delegation_prompt(task: str, context: str | None) -> str:
    if context and context.strip():
        return f"{task.strip()}\n\n[Additional Context]\n{context.strip()}"
    return task.strip()


async def _execute_target_bot_run(
    *,
    delegation_id: uuid.UUID,
    user_id: uuid.UUID,
    caller_bot_id: uuid.UUID,
    caller_bot_name: str,
    target_bot_id: uuid.UUID,
    target_conv_id: uuid.UUID,
    task: str,
    context: str | None,
    chain: tuple[uuid.UUID, ...],
    depth: int,
    settings: Settings,
    headless_delegation: bool,
    parent_stream: Any = None,
    approval_conversation_id: uuid.UUID | None = None,
    approval_message_id: uuid.UUID | None = None,
    parent_cancel_event: asyncio.Event | None = None,
    parent_timer: PausableDelegationTimer | None = None,
) -> tuple[str, str | None, str | None]:
    """Execute one delegated turn; returns (status, reply_text, error_code_or_msg)."""
    from app.services.chat import (
        ActiveStream,
        _next_seq,
        _resolve_provider_and_model,
        _run_streaming_task,
    )

    factory = get_session_factory()
    async with factory() as db:
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        target_conv = (
            await db.execute(select(Conversation).where(Conversation.id == target_conv_id))
        ).scalar_one_or_none()
        target_bot = (
            await db.execute(select(Bot).where(Bot.id == target_bot_id, Bot.user_id == user_id))
        ).scalar_one_or_none()
        if user is None or target_conv is None or target_bot is None:
            return "failed", None, "Target user, bot, or conversation no longer exists."

        prompt = _compose_delegation_prompt(task, context)
        now = utcnow()
        user_seq = await _next_seq(db, target_conv.id)
        user_msg = Message(
            id=uuid.uuid4(),
            conversation_id=target_conv.id,
            user_id=user.id,
            role="user",
            content=prompt,
            status="complete",
            tool_calls=[],
            seq=user_seq,
            created_at=now,
            updated_at=now,
            sender_bot_id=caller_bot_id,
            sender_bot_name=caller_bot_name[:120],
        )
        db.add(user_msg)
        await db.flush()

        target_conv.last_message_at = now
        target_conv.updated_at = now

        provider, model_id, resolve_err = await _resolve_provider_and_model(
            db, conv=target_conv, bot=target_bot, user=user
        )
        assistant_msg = Message(
            id=uuid.uuid4(),
            conversation_id=target_conv.id,
            user_id=user.id,
            role="assistant",
            content="",
            status="error" if resolve_err else "streaming",
            tool_calls=[],
            provider_id=provider.id if provider else None,
            model_id=model_id,
            error=resolve_err,
            seq=user_seq + 1,
            created_at=now,
            updated_at=now,
            sender_bot_id=target_bot.id,
            sender_bot_name=target_bot.name[:120],
        )
        db.add(assistant_msg)
        await db.commit()
        await db.refresh(assistant_msg)

        if resolve_err or provider is None or model_id is None:
            return "failed", None, resolve_err or "No LLM provider is configured for target bot."

        try:
            adapter = await create_adapter_for_provider(
                db, provider=provider, user=user, settings=settings
            )
        except DecryptionError:
            return "failed", None, "Stored provider credentials could not be decrypted."

        chat_messages: list[ChatMessage] = []
        if target_bot.system_prompt and target_bot.system_prompt.strip():
            chat_messages.append(
                ChatMessage(role="system", content=target_bot.system_prompt.strip())
            )

        enabled_tools_cfg = target_bot.enabled_tools or {}
        enabled_tool_specs = get_enabled_tools_for_bot(enabled_tools_cfg)
        mcp_tool_specs = await build_mcp_tool_specs_for_bot(
            db, user=user, enabled_tools_cfg=enabled_tools_cfg, settings=settings
        )
        if mcp_tool_specs:
            enabled_tool_specs = [*enabled_tool_specs, *mcp_tool_specs]

        if enabled_tools_cfg.get("memory"):
            mem_budget = await get_memory_injection_budget(db, settings)
            mem_ctx = await build_memory_context(
                db,
                user_id=user.id,
                bot_id=target_bot.id,
                query=task,
                budget_chars=mem_budget,
                max_items=settings.memory_injection_max_items,
            )
            if mem_ctx:
                insert_idx = 1 if chat_messages and chat_messages[0].role == "system" else 0
                chat_messages.insert(insert_idx, ChatMessage(role="system", content=mem_ctx))

        chat_messages.append(ChatMessage(role="user", content=prompt))
        target_bot_name = target_bot.name
        target_bot_policy = target_bot.execution_policy
        provider_id_val = provider.id
        assistant_msg_id = assistant_msg.id
        user_msg_id = user_msg.id
        assistant_created_at = assistant_msg.created_at
        chat_request = ChatRequest(
            model=model_id,
            messages=chat_messages,
            temperature=target_bot.temperature,
        )

    target_stream = ActiveStream(
        conversation_id=target_conv_id,
        message_id=assistant_msg_id,
        user_message_id=user_msg_id,
        user_id=user_id,
        provider_id=provider_id_val,
        model_id=model_id,
        created_at=assistant_created_at,
        bot_id=target_bot_id,
        bot_name=target_bot_name,
        extra_event_fields={"bot_id": str(target_bot_id), "bot_name": target_bot_name},
    )
    timer = PausableDelegationTimer(
        settings.delegation_timeout_seconds,
        target_stream.cancel_event,
        parent_timer=parent_timer,
    )
    target_stream.delegation_timer = timer

    async def _mirror_parent_cancel() -> None:
        if parent_cancel_event is None:
            return
        while not target_stream.finished:
            if parent_cancel_event.is_set():
                target_stream.cancel_event.set()
                return
            await asyncio.sleep(0.02)

    cancel_mirror = (
        asyncio.create_task(_mirror_parent_cancel()) if parent_cancel_event is not None else None
    )
    timer.start()
    try:
        await _run_streaming_task(
            stream=target_stream,
            adapter=adapter,
            chat_request=chat_request,
            settings=settings,
            bot_id=target_bot_id,
            bot_name=target_bot_name,
            enabled_tool_specs=enabled_tool_specs,
            execution_policy=target_bot_policy,
            headless_routine=False,
            headless_delegation=headless_delegation,
            delegation_chain=chain,
            delegation_depth=depth,
            parent_stream=parent_stream,
            approval_conversation_id=approval_conversation_id,
            approval_message_id=approval_message_id,
            manage_registry=False,
        )
    finally:
        await timer.stop()
        if cancel_mirror is not None:
            cancel_mirror.cancel()
            try:
                await cancel_mirror
            except asyncio.CancelledError:
                pass

    if timer.timed_out:
        return "timed_out", target_stream.accumulated_text or None, "delegation_timed_out"
    if target_stream.final_status == "stopped":
        return "cancelled", target_stream.accumulated_text or None, "delegation_cancelled"
    if target_stream.final_status == "error":
        return (
            "failed",
            target_stream.accumulated_text or None,
            target_stream.error_message or "Target bot generation failed.",
        )
    return "completed", target_stream.accumulated_text, None


async def _run_async_handoff_background(
    *,
    delegation_id: uuid.UUID,
    user_id: uuid.UUID,
    caller_bot_id: uuid.UUID,
    caller_bot_name: str,
    target_bot_id: uuid.UUID,
    target_conv_id: uuid.UUID,
    task: str,
    context: str | None,
    chain: tuple[uuid.UUID, ...],
    depth: int,
    settings: Settings,
) -> None:
    t0 = time.monotonic()
    try:
        await _persist_delegation_update(delegation_id, status="running", completed=False)
        status, reply, err = await _execute_target_bot_run(
            delegation_id=delegation_id,
            user_id=user_id,
            caller_bot_id=caller_bot_id,
            caller_bot_name=caller_bot_name,
            target_bot_id=target_bot_id,
            target_conv_id=target_conv_id,
            task=task,
            context=context,
            chain=chain,
            depth=depth,
            settings=settings,
            headless_delegation=True,
            parent_stream=None,
            parent_cancel_event=None,  # §16.4 #6: Stop does NOT cancel async handoffs.
        )
        duration_ms = int((time.monotonic() - t0) * 1000)
        await _persist_delegation_update(
            delegation_id,
            status=status,
            response_text=reply,
            error=err,
            duration_ms=duration_ms,
            completed=True,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Async delegation %s failed: %s", delegation_id, type(exc).__name__)
        duration_ms = int((time.monotonic() - t0) * 1000)
        await _persist_delegation_update(
            delegation_id,
            status="failed",
            error=f"Async delegation failed: {type(exc).__name__}.",
            duration_ms=duration_ms,
            completed=True,
        )


async def run_delegate_to_bot_tool(ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
    """Execute delegate_to_bot with isolation, allowlist, depth, cycle & timeout guardrails."""
    t0 = time.monotonic()
    raw_target = str(args.get("target_bot") or "").strip()
    raw_task = str(args.get("task") or "").strip()
    raw_context = args.get("context")
    context = str(raw_context) if raw_context is not None else None
    mode = str(args.get("mode") or "sync").strip().lower()

    if mode not in ("sync", "async"):
        return ToolExecutionOutput(
            status="error",
            output={"error": "invalid_mode", "message": "mode must be 'sync' or 'async'."},
            error="mode must be 'sync' or 'async'.",
        )
    if not raw_task:
        return ToolExecutionOutput(
            status="error",
            output={"error": "task_required", "message": "task is required."},
            error="task is required.",
        )

    caller_bot: Bot | None = None
    if ctx.bot_id is not None:
        caller_bot = (
            await ctx.db.execute(
                select(Bot).where(Bot.id == ctx.bot_id, Bot.user_id == ctx.user_id)
            )
        ).scalar_one_or_none()

    if caller_bot is None or not (caller_bot.enabled_tools or {}).get("delegation"):
        row = await _persist_delegation_create(
            user_id=ctx.user_id,
            parent_conversation_id=ctx.approval_conversation_id or ctx.conversation_id,
            parent_message_id=ctx.approval_message_id or ctx.message_id,
            caller_bot_id=caller_bot.id if caller_bot else None,
            target_bot_id=None,
            target_conversation_id=None,
            depth=ctx.delegation_depth + 1,
            mode=mode,
            task=raw_task,
            context=context,
            status="failed",
            error="delegation_forbidden",
            duration_ms=int((time.monotonic() - t0) * 1000),
            completed=True,
        )
        return ToolExecutionOutput(
            status="error",
            output={
                "delegation_id": str(row.id),
                "mode": mode,
                "error": "delegation_forbidden",
                "message": "Bot-to-bot delegation is not enabled on this bot.",
            },
            error="Bot-to-bot delegation is not enabled on this bot.",
        )

    parent_conv_id = ctx.approval_conversation_id or ctx.conversation_id
    parent_msg_id = ctx.approval_message_id or ctx.message_id
    next_depth = ctx.delegation_depth + 1
    current_chain = ctx.delegation_chain or (caller_bot.id,)

    target_bot, err_code, err_msg, matches = await resolve_target_bot(
        ctx.db,
        user_id=ctx.user_id,
        caller_bot=caller_bot,
        target_ref=raw_target,
    )
    if err_code is not None:
        # Never persist foreign/missing/ambiguous target_bot_id (§16.4 #7).
        persisted_target_id = (
            target_bot.id if (target_bot is not None and err_code != "ambiguous_bot_name") else None
        )
        row = await _persist_delegation_create(
            user_id=ctx.user_id,
            parent_conversation_id=parent_conv_id,
            parent_message_id=parent_msg_id,
            caller_bot_id=caller_bot.id,
            target_bot_id=persisted_target_id,
            target_conversation_id=None,
            depth=next_depth,
            mode=mode,
            task=raw_task,
            context=context,
            status="failed",
            error=err_code,
            duration_ms=int((time.monotonic() - t0) * 1000),
            completed=True,
        )
        payload: dict[str, Any] = {
            "delegation_id": str(row.id),
            "mode": mode,
            "error": err_code,
            "message": err_msg or err_code,
        }
        if persisted_target_id is not None and target_bot is not None:
            payload["target_bot_id"] = str(target_bot.id)
            payload["target_bot_name"] = target_bot.name
        if matches:
            payload["matches"] = matches
        return ToolExecutionOutput(status="error", output=payload, error=err_msg or err_code)

    if target_bot is None:
        return ToolExecutionOutput(
            status="error",
            output={"error": "delegation_forbidden", "message": "Target bot not found."},
            error="Target bot not found.",
        )

    # Depth check (§16.2, AC-13.3).
    if next_depth > ctx.settings.delegation_max_depth:
        err_detail = (
            f"Maximum delegation depth ({ctx.settings.delegation_max_depth}) exceeded "
            f"(attempted depth {next_depth})."
        )
        row = await _persist_delegation_create(
            user_id=ctx.user_id,
            parent_conversation_id=parent_conv_id,
            parent_message_id=parent_msg_id,
            caller_bot_id=caller_bot.id,
            target_bot_id=target_bot.id,
            target_conversation_id=None,
            depth=next_depth,
            mode=mode,
            task=raw_task,
            context=context,
            status="failed",
            error="max_depth_exceeded",
            duration_ms=int((time.monotonic() - t0) * 1000),
            completed=True,
        )
        return ToolExecutionOutput(
            status="error",
            output={
                "delegation_id": str(row.id),
                "target_bot_id": str(target_bot.id),
                "target_bot_name": target_bot.name,
                "mode": mode,
                "error": "max_depth_exceeded",
                "message": err_detail,
                "depth": next_depth,
                "max_depth": ctx.settings.delegation_max_depth,
            },
            error=err_detail,
        )

    # Cycle detection (§16.2, AC-13.3).
    if target_bot.id in current_chain:
        err_detail = f"Delegation cycle detected involving bot '{target_bot.name}'."
        row = await _persist_delegation_create(
            user_id=ctx.user_id,
            parent_conversation_id=parent_conv_id,
            parent_message_id=parent_msg_id,
            caller_bot_id=caller_bot.id,
            target_bot_id=target_bot.id,
            target_conversation_id=None,
            depth=next_depth,
            mode=mode,
            task=raw_task,
            context=context,
            status="failed",
            error="delegation_cycle_detected",
            duration_ms=int((time.monotonic() - t0) * 1000),
            completed=True,
        )
        return ToolExecutionOutput(
            status="error",
            output={
                "delegation_id": str(row.id),
                "target_bot_id": str(target_bot.id),
                "target_bot_name": target_bot.name,
                "mode": mode,
                "error": "delegation_cycle_detected",
                "message": err_detail,
            },
            error=err_detail,
        )

    new_chain = (*current_chain, target_bot.id)

    # Create target conversation (§16.4 #6: async handoff creates a NEW 'chat' conversation
    # titled "Handoff from <caller_name>"; sync uses internal kind='delegation').
    now = utcnow()
    conv_kind = "chat" if mode == "async" else "delegation"
    conv_title = (
        f"Handoff from {caller_bot.name}"[:200]
        if mode == "async"
        else f"Delegation: {caller_bot.name} -> {target_bot.name}"[:200]
    )
    factory = get_session_factory()
    async with factory() as conv_db:
        target_conv = Conversation(
            id=uuid.uuid4(),
            user_id=ctx.user_id,
            bot_id=target_bot.id,
            title=conv_title,
            is_archived=False,
            kind=conv_kind,
            created_at=now,
            updated_at=now,
        )
        conv_db.add(target_conv)
        await conv_db.commit()
        target_conv_id = target_conv.id

    delegation_row = await _persist_delegation_create(
        user_id=ctx.user_id,
        parent_conversation_id=parent_conv_id,
        parent_message_id=parent_msg_id,
        caller_bot_id=caller_bot.id,
        target_bot_id=target_bot.id,
        target_conversation_id=target_conv_id,
        depth=next_depth,
        mode=mode,
        task=raw_task,
        context=context,
        status="queued" if mode == "async" else "running",
        completed=False,
    )

    if mode == "async":
        bg_task = asyncio.create_task(
            _run_async_handoff_background(
                delegation_id=delegation_row.id,
                user_id=ctx.user_id,
                caller_bot_id=caller_bot.id,
                caller_bot_name=caller_bot.name,
                target_bot_id=target_bot.id,
                target_conv_id=target_conv_id,
                task=raw_task,
                context=context,
                chain=new_chain,
                depth=next_depth,
                settings=ctx.settings,
            )
        )
        _background_delegation_tasks.add(bg_task)
        bg_task.add_done_callback(_background_delegation_tasks.discard)
        return ToolExecutionOutput(
            status="done",
            output={
                "delegation_id": str(delegation_row.id),
                "target_bot_id": str(target_bot.id),
                "target_bot_name": target_bot.name,
                "target_conversation_id": str(target_conv_id),
                "mode": "async",
                "status": "queued",
            },
        )

    # Sync mode: run target bot inline with pausable timeout & live parent approval surfacing.
    is_headless = bool(ctx.headless_routine or ctx.headless_delegation)
    parent_timer = ctx.extra.get("delegation_timer") if ctx.extra else None
    status, reply, err = await _execute_target_bot_run(
        delegation_id=delegation_row.id,
        user_id=ctx.user_id,
        caller_bot_id=caller_bot.id,
        caller_bot_name=caller_bot.name,
        target_bot_id=target_bot.id,
        target_conv_id=target_conv_id,
        task=raw_task,
        context=context,
        chain=new_chain,
        depth=next_depth,
        settings=ctx.settings,
        headless_delegation=is_headless,
        parent_stream=None if is_headless else ctx.parent_stream,
        approval_conversation_id=parent_conv_id,
        approval_message_id=parent_msg_id,
        parent_cancel_event=ctx.cancel_event,
        parent_timer=parent_timer,
    )
    duration_ms = int((time.monotonic() - t0) * 1000)
    await _persist_delegation_update(
        delegation_row.id,
        status=status,
        response_text=reply,
        error=err,
        duration_ms=duration_ms,
        completed=True,
    )

    if status == "completed":
        return ToolExecutionOutput(
            status="done",
            output={
                "delegation_id": str(delegation_row.id),
                "target_bot_id": str(target_bot.id),
                "target_bot_name": target_bot.name,
                "target_conversation_id": str(target_conv_id),
                "mode": "sync",
                "status": "completed",
                "reply": reply or "",
            },
        )

    return ToolExecutionOutput(
        status="error",
        output={
            "delegation_id": str(delegation_row.id),
            "target_bot_id": str(target_bot.id),
            "target_bot_name": target_bot.name,
            "target_conversation_id": str(target_conv_id),
            "mode": "sync",
            "status": status,
            "error": err or status,
            "message": f"Delegation to '{target_bot.name}' {status}: {err or status}",
        },
        error=err or status,
    )


async def list_delegations_for_conversation(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: User,
) -> list[DelegationOut]:
    """List persisted bot delegations for a conversation owned by user (strict 404 isolation)."""
    await get_owned_conversation(db, conversation_id=conversation_id, user=user)
    rows = list(
        (
            await db.execute(
                select(BotDelegation)
                .where(
                    BotDelegation.parent_conversation_id == conversation_id,
                    BotDelegation.user_id == user.id,
                )
                .order_by(BotDelegation.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return []

    bot_ids: set[uuid.UUID] = set()
    for r in rows:
        if r.caller_bot_id is not None:
            bot_ids.add(r.caller_bot_id)
        if r.target_bot_id is not None:
            bot_ids.add(r.target_bot_id)

    names: dict[uuid.UUID, str] = {}
    if bot_ids:
        bots_res = await db.execute(
            select(Bot.id, Bot.name).where(Bot.id.in_(bot_ids), Bot.user_id == user.id)
        )
        names = {bid: bname for bid, bname in bots_res.all()}

    return [
        DelegationOut(
            id=r.id,
            user_id=r.user_id,
            parent_conversation_id=r.parent_conversation_id,
            parent_message_id=r.parent_message_id,
            caller_bot_id=r.caller_bot_id,
            caller_bot_name=names.get(r.caller_bot_id) if r.caller_bot_id else None,
            target_bot_id=r.target_bot_id,
            target_bot_name=names.get(r.target_bot_id) if r.target_bot_id else None,
            target_conversation_id=r.target_conversation_id,
            depth=r.depth,
            mode=r.mode,  # type: ignore[arg-type]
            task=r.task,
            context=r.context,
            status=r.status,  # type: ignore[arg-type]
            response_text=r.response_text,
            error=r.error,
            duration_ms=r.duration_ms,
            created_at=r.created_at,
            completed_at=r.completed_at,
        )
        for r in rows
    ]
