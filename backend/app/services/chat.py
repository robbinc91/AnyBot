"""Real-time SSE chat engine with background generation, Redis cancellation, and reconnect."""

import asyncio
import base64
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import DecryptionError
from app.core.errors import AppError
from app.core.rate_limit import get_redis_client
from app.db.base import utcnow
from app.db.models import Bot, Conversation, FileRecord, LLMProvider, Message, User
from app.db.session import get_session_factory
from app.services.approvals import create_approval, requires_approval, wait_for_approval
from app.services.conversations import get_owned_conversation
from app.services.files import read_file_bytes
from app.services.llm.types import (
    ChatMessage,
    ChatRequest,
    ContentPart,
    Done,
    ErrorEvent,
    TextDelta,
    ToolCallComplete,
    Usage,
)
from app.services.llm.vision import supports_vision
from app.services.mcp import build_mcp_tool_specs_for_bot
from app.services.memory import build_memory_context
from app.services.providers import create_adapter_for_provider, get_visible_provider
from app.services.settings import (
    KEY_DEFAULT_MODEL_ID,
    KEY_DEFAULT_PROVIDER_ID,
    get_approval_timeout_seconds,
    get_memory_injection_budget,
    get_setting,
)
from app.services.tools import (
    ToolContext,
    ToolExecutionOutput,
    ToolSpec,
    contains_null_byte,
    get_enabled_tools_for_bot,
    serialize_tool_output,
    strip_null_bytes,
)

logger = logging.getLogger(__name__)

HEARTBEAT_INTERVAL_SECONDS = 15.0
PARTIAL_PERSIST_INTERVAL_SECONDS = 0.5
CANCEL_KEY_TTL_SECONDS = 300
MAX_CONTEXT_CHARS = 100_000
MAX_FILE_CONTEXT_CHARS = 30_000

SSEPayload = tuple[int, str, dict[str, Any]] | None


def format_sse_event(event_type: str, data: dict[str, Any], event_id: int | None = None) -> str:
    """Serialize an event in standard SSE wire format."""
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_type}")
    lines.append(f"data: {json.dumps(data, ensure_ascii=False)}")
    return "\n".join(lines) + "\n\n"


def cancel_redis_key(message_id: uuid.UUID) -> str:
    return f"cancel:{message_id}"


@dataclass
class ActiveStream:
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    user_message_id: uuid.UUID
    user_id: uuid.UUID
    provider_id: uuid.UUID | None
    model_id: str | None
    created_at: datetime
    accumulated_text: str = ""
    notices: list[str] = field(default_factory=list)
    event_seq: int = 0
    finished: bool = False
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: list[asyncio.Queue[SSEPayload]] = field(default_factory=list)
    task: asyncio.Task[None] | None = None
    # M4: optional speaker attribution merged into every emitted event (rooms / delegations).
    bot_id: uuid.UUID | None = None
    bot_name: str | None = None
    extra_event_fields: dict[str, Any] = field(default_factory=dict)
    on_emit: Callable[[str, dict[str, Any]], None] | None = None
    delegation_timer: Any = None
    final_status: str = "pending"
    error_code: str | None = None
    error_message: str | None = None

    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {**self.extra_event_fields, **data} if self.extra_event_fields else data
        if self.on_emit is not None:
            self.event_seq += 1
            self.on_emit(event_type, payload)
            return
        self.event_seq += 1
        item: SSEPayload = (self.event_seq, event_type, payload)
        for q in list(self.subscribers):
            q.put_nowait(item)

    def finish(self) -> None:
        self.finished = True
        for q in list(self.subscribers):
            q.put_nowait(None)

    def subscribe(self) -> tuple[str, int, list[str], asyncio.Queue[SSEPayload]]:
        """Atomically snapshot accumulated state and attach a live subscriber queue."""
        q: asyncio.Queue[SSEPayload] = asyncio.Queue()
        snapshot = self.accumulated_text
        start_seq = self.event_seq
        notices_copy = list(self.notices)
        if not self.finished:
            self.subscribers.append(q)
        else:
            q.put_nowait(None)
        return snapshot, start_seq, notices_copy, q

    def unsubscribe(self, q: asyncio.Queue[SSEPayload]) -> None:
        try:
            self.subscribers.remove(q)
        except ValueError:
            pass


# In-process registry of currently streaming assistant replies.
_active_by_conversation: dict[uuid.UUID, ActiveStream] = {}
_active_by_message: dict[uuid.UUID, ActiveStream] = {}


def get_active_stream_for_conversation(conversation_id: uuid.UUID) -> ActiveStream | None:
    return _active_by_conversation.get(conversation_id)


async def wait_for_all_streams() -> None:
    """Wait for all active background stream tasks (used in clean shutdown / tests)."""
    tasks = [s.task for s in list(_active_by_message.values()) if s.task is not None]
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def _is_cancelled(stream: ActiveStream, settings: Settings) -> bool:
    if stream.cancel_event.is_set():
        return True
    try:
        redis = await get_redis_client(settings)
        val = await redis.get(cancel_redis_key(stream.message_id))
        if val:
            stream.cancel_event.set()
            return True
    except Exception as exc:  # noqa: BLE001 - best-effort Redis check
        logger.debug("Redis cancel check skipped: %s", type(exc).__name__)
    return False


async def _watch_redis_cancel(stream: ActiveStream, settings: Settings) -> None:
    """Subscribe to Redis pub/sub cancel channel for cross-worker stop signals."""
    channel = cancel_redis_key(stream.message_id)
    pubsub = None
    try:
        redis = await get_redis_client(settings)
        pubsub = redis.pubsub()
        await pubsub.subscribe(channel)
        while not stream.finished and not stream.cancel_event.is_set():
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.2)
            if msg is not None:
                stream.cancel_event.set()
                return
            await asyncio.sleep(0.05)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - pub/sub optional if Redis is unavailable
        return
    finally:
        if pubsub is not None:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.aclose()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Ignoring pubsub cleanup error: %s", type(exc).__name__)


def _auto_title(content: str, files: list[FileRecord]) -> str:
    text = " ".join(content.strip().split())
    if not text and files:
        text = files[0].original_name
    if not text:
        return "New conversation"
    if len(text) > 60:
        return text[:57].rstrip() + "..."
    return text


async def _next_seq(db: AsyncSession, conversation_id: uuid.UUID) -> int:
    result = await db.execute(
        select(func.coalesce(func.max(Message.seq), 0)).where(
            Message.conversation_id == conversation_id
        )
    )
    return int(result.scalar_one()) + 1


async def _resolve_provider_and_model(
    db: AsyncSession,
    *,
    conv: Conversation,
    bot: Bot | None,
    user: User,
) -> tuple[LLMProvider | None, str | None, str | None]:
    """Resolve effective (provider, model_id, error_message).

    Order: conversation override -> bot config -> server default settings.
    """
    default_pid_raw = await get_setting(db, KEY_DEFAULT_PROVIDER_ID, None)
    default_mid_raw = await get_setting(db, KEY_DEFAULT_MODEL_ID, None)

    default_pid: uuid.UUID | None = None
    if isinstance(default_pid_raw, str) and default_pid_raw.strip():
        try:
            default_pid = uuid.UUID(default_pid_raw)
        except ValueError:
            default_pid = None

    provider_id = (
        conv.provider_id_override or (bot.provider_id if bot is not None else None) or default_pid
    )
    model_id = (
        conv.model_id_override
        or (bot.model_id if bot is not None else None)
        or (default_mid_raw if isinstance(default_mid_raw, str) else None)
    )

    if provider_id is None:
        return (
            None,
            None,
            "No LLM provider is configured. Configure a provider or select one in bot settings.",
        )

    try:
        provider = await get_visible_provider(db, provider_id=provider_id, user=user)
    except AppError:
        return None, None, "Configured LLM provider is unavailable or inaccessible."

    if not provider.is_enabled:
        return None, None, "Configured LLM provider is disabled."

    if not model_id or not model_id.strip():
        return None, None, "No model is configured for this bot or conversation."

    return provider, model_id.strip(), None


def _build_llm_messages(
    *,
    bot: Bot | None,
    history: list[Message],
    files_by_msg: dict[uuid.UUID, list[FileRecord]],
    provider: LLMProvider,
    model_id: str,
    settings: Settings,
    room_instructions: str | None = None,
    speaker_bot_id: uuid.UUID | None = None,
) -> tuple[list[ChatMessage], list[str]]:
    """Build provider-agnostic ChatMessages with extracted text, vision parts, and notices."""
    model_has_vision = supports_vision(provider.type, model_id, provider.extra_config or {})
    notices: list[str] = []
    chat_messages: list[ChatMessage] = []

    system_parts: list[str] = []
    if bot is not None and bot.system_prompt.strip():
        system_parts.append(bot.system_prompt.strip())
    if room_instructions and room_instructions.strip():
        system_parts.append(room_instructions.strip())
    if system_parts:
        chat_messages.append(ChatMessage(role="system", content="\n\n".join(system_parts)))

    history_msgs: list[ChatMessage] = []
    for msg in history:
        if msg.role not in ("user", "assistant", "system", "tool"):
            continue
        if msg.role == "assistant" and not msg.content and msg.status in ("pending", "error"):
            continue

        msg_files = files_by_msg.get(msg.id, [])
        if msg.role == "user" and msg_files:
            text_chunks: list[str] = []
            if msg.content:
                text_chunks.append(msg.content)

            image_parts: list[ContentPart] = []
            for f in msg_files:
                if f.kind == "image":
                    if model_has_vision:
                        try:
                            raw_bytes = read_file_bytes(f, settings)
                            b64 = base64.b64encode(raw_bytes).decode("ascii")
                            image_parts.append(
                                ContentPart(type="image", media_type=f.mime_type, data=b64)
                            )
                        except AppError:
                            notices.append(
                                f"Image attachment '{f.original_name}' could not be read from disk."
                            )
                    else:
                        notices.append(
                            f"Image attachment '{f.original_name}' was omitted because model "
                            f"'{model_id}' does not support vision."
                        )
                elif f.extracted_text:
                    snippet = f.extracted_text[:MAX_FILE_CONTEXT_CHARS]
                    if len(f.extracted_text) > MAX_FILE_CONTEXT_CHARS:
                        snippet += "\n... [truncated]"
                    text_chunks.append(
                        f"\n\n[Attached file: {f.original_name}]\n{snippet}\n[/Attached file]"
                    )

            combined_text = "".join(text_chunks)
            if image_parts:
                parts: list[ContentPart] = []
                if combined_text:
                    parts.append(ContentPart(type="text", text=combined_text))
                parts.extend(image_parts)
                history_msgs.append(ChatMessage(role="user", content=parts))
            else:
                history_msgs.append(ChatMessage(role="user", content=combined_text))
        elif (
            msg.role == "assistant"
            and speaker_bot_id is not None
            and msg.sender_bot_name
            and msg.sender_bot_id != speaker_bot_id
        ):
            history_msgs.append(
                ChatMessage(role="user", content=f"[{msg.sender_bot_name}]: {msg.content}")
            )
        else:
            history_msgs.append(ChatMessage(role=msg.role, content=msg.content))  # type: ignore[arg-type]

    # Trim oldest turns if total character volume exceeds MAX_CONTEXT_CHARS while preserving
    # the system prompt and the most recent message.
    total_chars = sum(
        len(m.content)
        if isinstance(m.content, str)
        else sum(len(p.text or "") for p in m.content if p.type == "text")
        for m in history_msgs
    )
    while len(history_msgs) > 1 and total_chars > MAX_CONTEXT_CHARS:
        dropped = history_msgs.pop(0)
        dropped_len = (
            len(dropped.content)
            if isinstance(dropped.content, str)
            else sum(len(p.text or "") for p in dropped.content if p.type == "text")
        )
        total_chars -= dropped_len

    chat_messages.extend(history_msgs)
    return chat_messages, notices


def _message_start_payload(stream: ActiveStream) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "conversation_id": str(stream.conversation_id),
        "message_id": str(stream.message_id),
        "user_message_id": str(stream.user_message_id),
        "model_id": stream.model_id,
        "provider_id": str(stream.provider_id) if stream.provider_id else None,
        "created_at": stream.created_at.isoformat(),
    }
    if stream.bot_id is not None:
        payload["bot_id"] = str(stream.bot_id)
    if stream.bot_name:
        payload["bot_name"] = stream.bot_name
    if stream.notices:
        payload["notice"] = " ".join(stream.notices)
    return payload


async def _persist_message_state(
    *,
    message_id: uuid.UUID,
    conversation_id: uuid.UUID,
    content: str,
    status: str,
    tool_calls: list[dict[str, Any]] | None = None,
    usage: dict[str, Any] | None = None,
    error: str | None = None,
    update_last_message_at: bool = False,
) -> None:
    factory = get_session_factory()
    now = utcnow()
    async with factory() as db:
        values: dict[str, Any] = {
            "content": strip_null_bytes(content),
            "status": status,
            "updated_at": now,
        }
        if tool_calls is not None:
            values["tool_calls"] = strip_null_bytes(tool_calls)
        if usage is not None:
            values["usage"] = strip_null_bytes(usage)
        if error is not None:
            values["error"] = strip_null_bytes(error)
        await db.execute(update(Message).where(Message.id == message_id).values(**values))
        if update_last_message_at:
            await db.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(last_message_at=now, updated_at=now)
            )
        await db.commit()


async def _run_streaming_task(
    *,
    stream: ActiveStream,
    adapter: Any,
    chat_request: ChatRequest,
    settings: Settings,
    bot_id: uuid.UUID | None = None,
    bot_name: str | None = None,
    enabled_tool_specs: list[ToolSpec] | None = None,
    execution_policy: str = "safe_reads_auto",
    headless_routine: bool = False,
    headless_delegation: bool = False,
    delegation_chain: tuple[uuid.UUID, ...] = (),
    delegation_depth: int = 0,
    parent_stream: ActiveStream | None = None,
    approval_conversation_id: uuid.UUID | None = None,
    approval_message_id: uuid.UUID | None = None,
    manage_registry: bool = True,
    extra_tool_context: dict[str, Any] | None = None,
) -> None:
    """Background task running the bounded agent tool loop and persisting results independently."""
    watcher = asyncio.create_task(_watch_redis_cancel(stream, settings))
    usage_dict: dict[str, Any] | None = None
    total_prompt_tokens = 0
    total_completion_tokens = 0
    finish_reason = "stop"
    final_status = "complete"
    error_code: str | None = None
    error_message: str | None = None
    last_persist = time.monotonic()

    tool_map: dict[str, ToolSpec] = {s.name: s for s in (enabled_tool_specs or [])}
    openai_tools = [s.to_openai_tool() for s in (enabled_tool_specs or [])] or None
    loop_messages = list(chat_request.messages)
    persisted_tool_calls: list[dict[str, Any]] = []
    shared_extra: dict[str, Any] = extra_tool_context if extra_tool_context is not None else {}
    shared_extra.setdefault("delegation_timer", stream.delegation_timer)
    max_iterations = max(1, settings.max_tool_iterations)

    try:
        stream.emit("message_start", _message_start_payload(stream))
        for notice in stream.notices:
            stream.emit("notice", {"message": notice})

        for iteration in range(max_iterations):
            if await _is_cancelled(stream, settings):
                final_status = "stopped"
                finish_reason = "stopped"
                break

            req = ChatRequest(
                model=chat_request.model,
                messages=loop_messages,
                temperature=chat_request.temperature,
                max_tokens=chat_request.max_tokens,
                tools=openai_tools,
            )
            turn_text_parts: list[str] = []
            turn_tool_calls: list[ToolCallComplete] = []
            turn_error = False

            event_iter = adapter.stream_chat(req).__aiter__()
            while True:
                if await _is_cancelled(stream, settings):
                    final_status = "stopped"
                    finish_reason = "stopped"
                    await _close_async_iter(event_iter)
                    break

                next_task = asyncio.create_task(event_iter.__anext__())
                cancel_task = asyncio.create_task(stream.cancel_event.wait())
                done, pending = await asyncio.wait(
                    {next_task, cancel_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for p in pending:
                    p.cancel()
                if cancel_task in done and stream.cancel_event.is_set():
                    if next_task not in done:
                        try:
                            await next_task
                        except BaseException as exc:  # noqa: BLE001
                            logger.debug("Stream task cancelled: %s", type(exc).__name__)
                    await _close_async_iter(event_iter)
                    final_status = "stopped"
                    finish_reason = "stopped"
                    break

                try:
                    event = next_task.result()
                except StopAsyncIteration:
                    break

                if isinstance(event, TextDelta):
                    turn_text_parts.append(event.text)
                    stream.accumulated_text += event.text
                    stream.emit(
                        "token",
                        {"message_id": str(stream.message_id), "delta": event.text},
                    )
                    if time.monotonic() - last_persist >= PARTIAL_PERSIST_INTERVAL_SECONDS:
                        await _persist_message_state(
                            message_id=stream.message_id,
                            conversation_id=stream.conversation_id,
                            content=stream.accumulated_text,
                            status="streaming",
                            tool_calls=persisted_tool_calls if persisted_tool_calls else None,
                        )
                        last_persist = time.monotonic()
                elif isinstance(event, ToolCallComplete):
                    turn_tool_calls.append(event)
                elif isinstance(event, Usage):
                    total_prompt_tokens += event.prompt_tokens
                    total_completion_tokens += event.completion_tokens
                    usage_dict = {
                        "prompt_tokens": total_prompt_tokens,
                        "completion_tokens": total_completion_tokens,
                        "total_tokens": total_prompt_tokens + total_completion_tokens,
                    }
                elif isinstance(event, Done):
                    if not turn_tool_calls:
                        finish_reason = event.finish_reason or "stop"
                        if finish_reason not in ("stop", "stopped", "length", "error"):
                            finish_reason = "stop"
                elif isinstance(event, ErrorEvent):
                    final_status = "error"
                    finish_reason = "error"
                    error_code = event.code
                    error_message = event.message
                    turn_error = True
                    break

            if final_status == "stopped" or turn_error:
                break

            # No tool calls -> generation complete.
            if not turn_tool_calls:
                break

            # Append assistant turn (with tool_calls) before executing tools.
            assistant_turn_calls = [
                {
                    "id": tc.id,
                    "name": tc.name,
                    "arguments": strip_null_bytes(
                        tc.arguments if isinstance(tc.arguments, dict) else {"raw": tc.arguments}
                    ),
                }
                for tc in turn_tool_calls
            ]
            loop_messages.append(
                ChatMessage(
                    role="assistant",
                    content="".join(turn_text_parts),
                    tool_calls=assistant_turn_calls,
                )
            )

            cancelled_during_tools = False
            factory = get_session_factory()
            for tc in turn_tool_calls:
                if await _is_cancelled(stream, settings):
                    final_status = "stopped"
                    finish_reason = "stopped"
                    cancelled_during_tools = True
                    break

                raw_tc_args: dict[str, Any] = (
                    tc.arguments if isinstance(tc.arguments, dict) else {"raw": tc.arguments}
                )
                has_null_args = contains_null_byte(raw_tc_args)
                tc_args: dict[str, Any] = strip_null_bytes(raw_tc_args)
                started_iso = utcnow().isoformat()
                tc_record: dict[str, Any] = {
                    "id": tc.id,
                    "name": tc.name,
                    "arguments": tc_args,
                    "status": "running",
                    "output": None,
                    "error": None,
                    "truncated": False,
                    "output_file_id": None,
                    "approval_id": None,
                    "expires_at": None,
                    "duration_ms": None,
                    "started_at": started_iso,
                    "finished_at": None,
                }
                persisted_tool_calls.append(tc_record)
                start_payload: dict[str, Any] = {
                    "message_id": str(stream.message_id),
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "arguments": tc_args,
                    "started_at": started_iso,
                }
                if tc.name == "delegate_to_bot":
                    start_payload["mode"] = str(tc_args.get("mode") or "sync")
                    if tc_args.get("target_bot"):
                        start_payload["target_bot_name"] = str(tc_args.get("target_bot"))
                stream.emit("tool_call_start", start_payload)
                await _persist_message_state(
                    message_id=stream.message_id,
                    conversation_id=stream.conversation_id,
                    content=stream.accumulated_text,
                    status="streaming",
                    tool_calls=persisted_tool_calls,
                )

                t0 = time.monotonic()
                tool_output: ToolExecutionOutput

                spec = tool_map.get(tc.name)
                if has_null_args:
                    tool_output = ToolExecutionOutput(
                        status="error",
                        output=None,
                        error="Tool arguments must not contain null bytes (\\x00).",
                    )
                elif spec is None:
                    tool_output = ToolExecutionOutput(
                        status="error",
                        output=None,
                        error=f"Tool '{tc.name}' is not enabled or does not exist.",
                    )
                else:
                    pre_err: ToolExecutionOutput | None = None
                    shared_extra.pop("_existing_mcp_server_ids", None)
                    shared_extra.pop("_mgmt_approval_flags", None)
                    if spec.pre_validate is not None:
                        try:
                            async with factory() as pre_db:
                                pre_ctx = ToolContext(
                                    db=pre_db,
                                    settings=settings,
                                    user_id=stream.user_id,
                                    bot_id=bot_id,
                                    conversation_id=stream.conversation_id,
                                    message_id=stream.message_id,
                                    headless_routine=headless_routine,
                                    headless_delegation=headless_delegation,
                                    delegation_chain=delegation_chain
                                    or ((bot_id,) if bot_id is not None else ()),
                                    delegation_depth=delegation_depth,
                                    parent_stream=(
                                        parent_stream if parent_stream is not None else stream
                                    ),
                                    approval_conversation_id=(
                                        approval_conversation_id or stream.conversation_id
                                    ),
                                    approval_message_id=(approval_message_id or stream.message_id),
                                    cancel_event=stream.cancel_event,
                                    extra=shared_extra,
                                )
                                pre_err = await spec.pre_validate(pre_ctx, tc_args)
                        except Exception as pre_exc:  # noqa: BLE001
                            logger.warning(
                                "Tool '%s' pre-validation failed: %s",
                                tc.name,
                                type(pre_exc).__name__,
                            )
                            pre_err = ToolExecutionOutput(
                                status="error",
                                output=None,
                                error=f"Tool validation failed: {type(pre_exc).__name__}.",
                            )
                    existing_mcp = shared_extra.pop("_existing_mcp_server_ids", None)
                    approval_flags = shared_extra.pop("_mgmt_approval_flags", None)
                    if pre_err is not None:
                        approved = False
                        tool_output = pre_err
                    else:
                        need_approval = requires_approval(
                            execution_policy,
                            tc.name,
                            arguments=tc_args,
                            existing_mcp_server_ids=existing_mcp,
                            normalized_approval_flags=approval_flags,
                        )
                        approved = True
                    if pre_err is None and need_approval:
                        if headless_routine or headless_delegation:
                            approved = False
                            reason_code = (
                                "approval_required_in_headless_routine"
                                if headless_routine
                                else "approval_required_in_headless_delegation"
                            )
                            tool_output = ToolExecutionOutput(
                                status="denied",
                                output={
                                    "status": "denied",
                                    "reason": reason_code,
                                },
                                error="Approval required in headless execution.",
                            )
                        else:
                            eff_conv_id = approval_conversation_id or stream.conversation_id
                            eff_msg_id = approval_message_id or stream.message_id
                            async with factory() as app_db:
                                ttl = await get_approval_timeout_seconds(app_db, settings)
                                approval_row = await create_approval(
                                    app_db,
                                    user_id=stream.user_id,
                                    conversation_id=eff_conv_id,
                                    message_id=eff_msg_id,
                                    tool_call_id=tc.id,
                                    tool_name=tc.name,
                                    arguments=tc_args,
                                    timeout_seconds=ttl,
                                    bot_id=bot_id,
                                    bot_name=bot_name,
                                )
                                await app_db.commit()
                                await app_db.refresh(approval_row)

                            tc_record["status"] = "awaiting_approval"
                            tc_record["approval_id"] = str(approval_row.id)
                            tc_record["expires_at"] = approval_row.expires_at.isoformat()
                            await _persist_message_state(
                                message_id=stream.message_id,
                                conversation_id=stream.conversation_id,
                                content=stream.accumulated_text,
                                status="awaiting_approval",
                                tool_calls=persisted_tool_calls,
                            )
                            approval_payload: dict[str, Any] = {
                                "message_id": str(eff_msg_id),
                                "tool_call_id": tc.id,
                                "approval_id": str(approval_row.id),
                                "name": tc.name,
                                "arguments": tc_args,
                                "expires_at": approval_row.expires_at.isoformat(),
                            }
                            if bot_id is not None:
                                approval_payload["bot_id"] = str(bot_id)
                            if bot_name:
                                approval_payload["bot_name"] = bot_name
                            approval_emitter = (
                                parent_stream if parent_stream is not None else stream
                            )
                            approval_emitter.emit("tool_approval_required", approval_payload)

                            timer = stream.delegation_timer
                            if timer is not None:
                                timer.pause(approval_row.id)
                            try:
                                decision = await wait_for_approval(
                                    approval_row.id,
                                    cancel_event=stream.cancel_event,
                                    settings=settings,
                                )
                            finally:
                                if timer is not None:
                                    timer.resume(approval_row.id)
                            if decision == "cancelled":
                                target_app_status = (
                                    "expired"
                                    if (timer is not None and timer.timed_out)
                                    else "denied"
                                )
                                try:
                                    from app.services.approvals import (
                                        expire_or_deny_pending_approval,
                                    )

                                    async with factory() as clean_db:
                                        await expire_or_deny_pending_approval(
                                            clean_db,
                                            approval_id=approval_row.id,
                                            new_status=target_app_status,
                                        )
                                        await clean_db.commit()
                                except Exception as app_exc:  # noqa: BLE001
                                    logger.debug(
                                        "Approval cleanup skipped: %s", type(app_exc).__name__
                                    )
                                final_status = "stopped"
                                finish_reason = "stopped"
                                cancelled_during_tools = True
                                break
                            if decision == "approved":
                                tc_record["status"] = "running"
                                await _persist_message_state(
                                    message_id=stream.message_id,
                                    conversation_id=stream.conversation_id,
                                    content=stream.accumulated_text,
                                    status="streaming",
                                    tool_calls=persisted_tool_calls,
                                )
                            else:
                                approved = False
                                reason = "expired" if decision == "expired" else "denied_by_user"
                                tool_output = ToolExecutionOutput(
                                    status="denied",
                                    output={"status": "denied", "reason": reason},
                                    error=f"Tool execution was {reason}.",
                                )

                    if approved:
                        try:
                            async with factory() as tool_db:
                                ctx = ToolContext(
                                    db=tool_db,
                                    settings=settings,
                                    user_id=stream.user_id,
                                    bot_id=bot_id,
                                    conversation_id=stream.conversation_id,
                                    message_id=stream.message_id,
                                    headless_routine=headless_routine,
                                    headless_delegation=headless_delegation,
                                    delegation_chain=delegation_chain
                                    or ((bot_id,) if bot_id is not None else ()),
                                    delegation_depth=delegation_depth,
                                    parent_stream=(
                                        parent_stream if parent_stream is not None else stream
                                    ),
                                    approval_conversation_id=(
                                        approval_conversation_id or stream.conversation_id
                                    ),
                                    approval_message_id=(approval_message_id or stream.message_id),
                                    cancel_event=stream.cancel_event,
                                    extra=shared_extra,
                                )
                                tool_output = await spec.handler(ctx, tc_args)
                        except Exception as exc:  # noqa: BLE001 - isolate tool errors from loop
                            logger.warning("Tool '%s' failed: %s", tc.name, type(exc).__name__)
                            tool_output = ToolExecutionOutput(
                                status="error",
                                output=None,
                                error=f"Tool execution failed: {type(exc).__name__}.",
                            )

                duration_ms = int((time.monotonic() - t0) * 1000)
                finished_iso = utcnow().isoformat()
                safe_output = strip_null_bytes(tool_output.output)
                safe_error = strip_null_bytes(tool_output.error)
                tc_record["status"] = tool_output.status
                tc_record["output"] = safe_output
                tc_record["error"] = safe_error
                tc_record["truncated"] = tool_output.truncated
                tc_record["output_file_id"] = tool_output.output_file_id
                tc_record["duration_ms"] = duration_ms
                tc_record["finished_at"] = finished_iso

                result_payload: dict[str, Any] = {
                    "message_id": str(stream.message_id),
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "status": tool_output.status,
                    "output": safe_output,
                    "error": safe_error,
                    "truncated": tool_output.truncated,
                    "output_file_id": tool_output.output_file_id,
                    "duration_ms": duration_ms,
                    "finished_at": finished_iso,
                }
                if tc.name == "delegate_to_bot" and isinstance(safe_output, dict):
                    for key in ("delegation_id", "target_bot_id", "target_bot_name", "mode"):
                        if key in safe_output and safe_output[key] is not None:
                            result_payload[key] = safe_output[key]
                            tc_record[key] = safe_output[key]
                stream.emit("tool_call_result", result_payload)
                await _persist_message_state(
                    message_id=stream.message_id,
                    conversation_id=stream.conversation_id,
                    content=stream.accumulated_text,
                    status="streaming",
                    tool_calls=persisted_tool_calls,
                )

                tool_result_payload = (
                    tool_output.output
                    if tool_output.output is not None
                    else {"status": tool_output.status, "error": tool_output.error}
                )
                loop_messages.append(
                    ChatMessage(
                        role="tool",
                        tool_call_id=tc.id,
                        content=serialize_tool_output(tool_result_payload),
                    )
                )

            if cancelled_during_tools:
                break

            if iteration == max_iterations - 1:
                finish_reason = "length"
                stream.emit(
                    "notice",
                    {"message": f"Reached maximum tool iterations ({max_iterations})."},
                )
    except asyncio.CancelledError:
        final_status = "stopped"
        finish_reason = "stopped"
    except Exception as exc:  # noqa: BLE001
        logger.warning("Streaming task failed: %s", type(exc).__name__)
        final_status = "error"
        finish_reason = "error"
        error_code = "internal"
        error_message = "An unexpected error occurred while generating the response."
    finally:
        watcher.cancel()
        try:
            await watcher
        except asyncio.CancelledError:
            pass
        except Exception as watch_exc:  # noqa: BLE001
            logger.debug("Cancel watcher cleanup error: %s", type(watch_exc).__name__)

        try:
            try:
                await _persist_message_state(
                    message_id=stream.message_id,
                    conversation_id=stream.conversation_id,
                    content=stream.accumulated_text,
                    status=final_status,
                    tool_calls=persisted_tool_calls if persisted_tool_calls else None,
                    usage=usage_dict,
                    error=error_message,
                    update_last_message_at=True,
                )
            except Exception as persist_exc:  # noqa: BLE001 - never hang SSE on DB failure
                logger.warning(
                    "Final message state persistence failed: %s",
                    type(persist_exc).__name__,
                )
                if final_status != "error":
                    final_status = "error"
                    finish_reason = "error"
                    error_code = "internal"
                    error_message = "An unexpected error occurred while saving the response."

            if final_status == "error":
                stream.emit(
                    "error",
                    {
                        "message_id": str(stream.message_id),
                        "code": error_code or "internal",
                        "message": error_message or "Generation failed.",
                    },
                )
                stream.emit(
                    "message_end",
                    {
                        "message_id": str(stream.message_id),
                        "finish_reason": "error",
                        "usage": usage_dict,
                    },
                )
            else:
                stream.emit(
                    "message_end",
                    {
                        "message_id": str(stream.message_id),
                        "finish_reason": finish_reason,
                        "usage": usage_dict,
                    },
                )
        finally:
            stream.final_status = final_status
            stream.error_code = error_code
            stream.error_message = error_message
            if manage_registry:
                _active_by_conversation.pop(stream.conversation_id, None)
                _active_by_message.pop(stream.message_id, None)
            stream.finish()


async def _close_async_iter(event_iter: Any) -> None:
    aclose = getattr(event_iter, "aclose", None)
    if aclose is not None:
        try:
            await aclose()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Ignoring upstream close error: %s", type(exc).__name__)


async def _stream_events_from_queue(
    stream: ActiveStream,
    queue: asyncio.Queue[SSEPayload],
):
    """Yield formatted SSE events from a subscriber queue without cancelling generation on close."""
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_INTERVAL_SECONDS)
            except TimeoutError:
                if stream.finished and queue.empty():
                    break
                yield ": ping\n\n"
                continue
            if item is None:
                break
            seq, event_type, data = item
            yield format_sse_event(event_type, data, event_id=seq)
    finally:
        # Disconnect resilience: ONLY unsubscribe; never cancel stream.task!
        stream.unsubscribe(queue)


async def _emit_immediate_error_stream(
    *,
    conversation_id: uuid.UUID,
    assistant_msg: Message,
    user_msg_id: uuid.UUID,
    error_code: str,
    error_message: str,
):
    yield format_sse_event(
        "message_start",
        {
            "conversation_id": str(conversation_id),
            "message_id": str(assistant_msg.id),
            "user_message_id": str(user_msg_id),
            "model_id": assistant_msg.model_id,
            "provider_id": str(assistant_msg.provider_id) if assistant_msg.provider_id else None,
            "created_at": assistant_msg.created_at.isoformat(),
        },
        event_id=1,
    )
    yield format_sse_event(
        "error",
        {
            "message_id": str(assistant_msg.id),
            "code": error_code,
            "message": error_message,
        },
        event_id=2,
    )
    yield format_sse_event(
        "message_end",
        {
            "message_id": str(assistant_msg.id),
            "finish_reason": "error",
            "usage": None,
        },
        event_id=3,
    )


async def start_chat_stream(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: User,
    content: str,
    file_ids: list[uuid.UUID],
    settings: Settings,
):
    """Persist user + assistant messages, start background generation, return SSE generator."""
    conv = await get_owned_conversation(db, conversation_id=conversation_id, user=user)
    if conv.kind == "room":
        raise AppError(
            400,
            f"Group rooms must receive messages via /api/v1/rooms/{conv.id}/messages.",
            "use_room_endpoint",
        )
    if conv.is_archived:
        raise AppError(409, "Archived conversations are read-only.", "conversation_archived")

    # Validate attached files belong to current_user (strict isolation: 404 on foreign IDs).
    attached_files: list[FileRecord] = []
    if file_ids:
        unique_ids = list(dict.fromkeys(file_ids))
        files_res = await db.execute(
            select(FileRecord).where(
                FileRecord.id.in_(unique_ids),
                FileRecord.user_id == user.id,
            )
        )
        found = {f.id: f for f in files_res.scalars().all()}
        if len(found) != len(unique_ids):
            raise AppError(404, "One or more attached files were not found.", "not_found")
        attached_files = [found[fid] for fid in unique_ids]

    bot: Bot | None = None
    if conv.bot_id is not None:
        bot_res = await db.execute(select(Bot).where(Bot.id == conv.bot_id, Bot.user_id == user.id))
        bot = bot_res.scalar_one_or_none()

    # Persist user message and link attachments atomically.
    now = utcnow()
    user_seq = await _next_seq(db, conv.id)
    user_msg = Message(
        id=uuid.uuid4(),
        conversation_id=conv.id,
        user_id=user.id,
        role="user",
        content=content,
        status="complete",
        tool_calls=[],
        seq=user_seq,
        created_at=now,
        updated_at=now,
    )
    db.add(user_msg)
    await db.flush()

    for f in attached_files:
        f.conversation_id = conv.id
        f.message_id = user_msg.id

    if conv.title == "New conversation":
        conv.title = _auto_title(content, attached_files)
    conv.last_message_at = now
    conv.updated_at = now

    provider, model_id, resolve_err = await _resolve_provider_and_model(
        db, conv=conv, bot=bot, user=user
    )

    assistant_msg = Message(
        id=uuid.uuid4(),
        conversation_id=conv.id,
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
    )
    db.add(assistant_msg)
    await db.commit()
    await db.refresh(assistant_msg)

    if resolve_err or provider is None or model_id is None:
        return _emit_immediate_error_stream(
            conversation_id=conv.id,
            assistant_msg=assistant_msg,
            user_msg_id=user_msg.id,
            error_code="no_provider_configured",
            error_message=resolve_err or "No LLM provider is configured.",
        )

    # Build adapter (decrypt key just-in-time).
    try:
        adapter = await create_adapter_for_provider(
            db, provider=provider, user=user, settings=settings
        )
    except DecryptionError:
        err_msg = "Stored provider credentials could not be decrypted."
        await _persist_message_state(
            message_id=assistant_msg.id,
            conversation_id=conv.id,
            content="",
            status="error",
            error=err_msg,
            update_last_message_at=True,
        )
        return _emit_immediate_error_stream(
            conversation_id=conv.id,
            assistant_msg=assistant_msg,
            user_msg_id=user_msg.id,
            error_code="credential_error",
            error_message=err_msg,
        )

    # Load full conversation history & attached files for context.
    hist_res = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conv.id,
            Message.user_id == user.id,
            Message.seq <= user_msg.seq,
        )
        .order_by(Message.seq.asc())
    )
    history = list(hist_res.scalars().all())
    msg_ids = [m.id for m in history]
    files_by_msg: dict[uuid.UUID, list[FileRecord]] = {}
    if msg_ids:
        all_files_res = await db.execute(
            select(FileRecord)
            .where(FileRecord.message_id.in_(msg_ids), FileRecord.user_id == user.id)
            .order_by(FileRecord.created_at.asc())
        )
        for f in all_files_res.scalars().all():
            if f.message_id is not None:
                files_by_msg.setdefault(f.message_id, []).append(f)

    chat_messages, notices = _build_llm_messages(
        bot=bot,
        history=history,
        files_by_msg=files_by_msg,
        provider=provider,
        model_id=model_id,
        settings=settings,
    )

    enabled_tools_cfg = bot.enabled_tools if bot is not None else {}
    enabled_tool_specs = get_enabled_tools_for_bot(enabled_tools_cfg)
    mcp_tool_specs = await build_mcp_tool_specs_for_bot(
        db, user=user, enabled_tools_cfg=enabled_tools_cfg, settings=settings
    )
    if mcp_tool_specs:
        enabled_tool_specs = [*enabled_tool_specs, *mcp_tool_specs]
    if bot is not None and bot.is_default:
        from app.services.management_tools import (
            build_default_bot_system_prompt_section,
            get_management_tools_for_bot,
        )

        enabled_tool_specs = [*enabled_tool_specs, *get_management_tools_for_bot(bot)]
        default_section = await build_default_bot_system_prompt_section(db, user_id=user.id)
        if (
            chat_messages
            and chat_messages[0].role == "system"
            and isinstance(chat_messages[0].content, str)
        ):
            chat_messages[0] = ChatMessage(
                role="system",
                content=f"{chat_messages[0].content}\n\n{default_section}",
            )
        else:
            chat_messages.insert(0, ChatMessage(role="system", content=default_section))
    execution_policy = bot.execution_policy if bot is not None else "safe_reads_auto"

    # Auto-inject relevant memories when enabled on the bot (AC-7.3, §14 ruling #6).
    if enabled_tools_cfg.get("memory"):
        mem_budget = await get_memory_injection_budget(db, settings)
        mem_ctx = await build_memory_context(
            db,
            user_id=user.id,
            bot_id=bot.id if bot is not None else None,
            query=content,
            budget_chars=mem_budget,
            max_items=settings.memory_injection_max_items,
        )
        if mem_ctx:
            insert_idx = 1 if chat_messages and chat_messages[0].role == "system" else 0
            chat_messages.insert(insert_idx, ChatMessage(role="system", content=mem_ctx))

    # Stage uploaded files into user workspace when shell tools are enabled (§14 ruling #1).
    if enabled_tools_cfg.get("shell") and attached_files:
        try:
            from app.services.sandbox import stage_uploaded_files_in_workspace

            staged = stage_uploaded_files_in_workspace(
                attached_files, user_id=user.id, settings=settings
            )
            if staged:
                notices.append(f"Staged {len(staged)} file(s) in workspace uploads/.")
        except ImportError:
            pass
        except OSError as exc:
            logger.warning("Could not stage files into workspace: %s", type(exc).__name__)

    chat_request = ChatRequest(
        model=model_id,
        messages=chat_messages,
        temperature=bot.temperature if bot is not None else 0.7,
    )

    stream = ActiveStream(
        conversation_id=conv.id,
        message_id=assistant_msg.id,
        user_message_id=user_msg.id,
        user_id=user.id,
        provider_id=provider.id,
        model_id=model_id,
        created_at=assistant_msg.created_at,
        notices=notices,
    )
    _, _, _, queue = stream.subscribe()
    _active_by_conversation[conv.id] = stream
    _active_by_message[assistant_msg.id] = stream
    stream.task = asyncio.create_task(
        _run_streaming_task(
            stream=stream,
            adapter=adapter,
            chat_request=chat_request,
            settings=settings,
            bot_id=bot.id if bot is not None else None,
            bot_name=bot.name if bot is not None else None,
            enabled_tool_specs=enabled_tool_specs,
            execution_policy=execution_policy,
        )
    )
    return _stream_events_from_queue(stream, queue)


async def stop_generation(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    user: User,
    settings: Settings,
) -> Message:
    await get_owned_conversation(db, conversation_id=conversation_id, user=user)
    result = await db.execute(
        select(Message).where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.user_id == user.id,
        )
    )
    msg = result.scalar_one_or_none()
    if msg is None:
        raise AppError(404, "Message not found.", "not_found")

    if msg.status not in ("streaming", "pending", "awaiting_approval"):
        return msg

    # Set Redis cancel flag (TTL 5 min) + publish for multi-worker cancellation.
    key = cancel_redis_key(msg.id)
    try:
        redis = await get_redis_client(settings)
        await redis.set(key, "1", ex=CANCEL_KEY_TTL_SECONDS)
        await redis.publish(key, "stop")
    except Exception as exc:  # noqa: BLE001 - local cancel_event still halts stream
        logger.debug("Redis cancel publish skipped: %s", type(exc).__name__)

    active = _active_by_message.get(msg.id)
    if active is not None:
        active.cancel_event.set()
        msg.status = "stopped"
    return msg


async def attach_conversation_stream(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: User,
    after_seq: int | None = None,
):
    """Re-attach to an active stream (replaying prefix without dupes/gaps) or replay final state."""
    await get_owned_conversation(db, conversation_id=conversation_id, user=user)

    active = _active_by_conversation.get(conversation_id)
    if active is not None and not active.finished:
        snapshot, start_seq, notices, queue = active.subscribe()

        async def _live_replay():
            seq_counter = 1
            yield format_sse_event(
                "message_start",
                _message_start_payload(active),
                event_id=seq_counter,
            )
            for notice in notices:
                seq_counter += 1
                yield format_sse_event("notice", {"message": notice}, event_id=seq_counter)
            if snapshot:
                seq_counter += 1
                yield format_sse_event(
                    "token",
                    {"message_id": str(active.message_id), "delta": snapshot},
                    event_id=seq_counter,
                )
            try:
                while True:
                    try:
                        item = await asyncio.wait_for(
                            queue.get(), timeout=HEARTBEAT_INTERVAL_SECONDS
                        )
                    except TimeoutError:
                        yield ": ping\n\n"
                        continue
                    if item is None:
                        break
                    ev_seq, ev_type, ev_data = item
                    if ev_seq <= start_seq:
                        continue
                    # Avoid duplicating message_start or notice already replayed above.
                    if ev_type in ("message_start", "notice"):
                        continue
                    seq_counter += 1
                    yield format_sse_event(ev_type, ev_data, event_id=seq_counter)
            finally:
                active.unsubscribe(queue)

        return _live_replay()

    # No active stream: replay the latest assistant message from DB.
    stmt = select(Message).where(
        Message.conversation_id == conversation_id,
        Message.user_id == user.id,
        Message.role == "assistant",
    )
    if after_seq is not None:
        stmt = stmt.where(Message.seq > after_seq)
    stmt = stmt.order_by(Message.seq.desc()).limit(1)
    msg = (await db.execute(stmt)).scalar_one_or_none()

    async def _replay_completed():
        if msg is None:
            return
        seq_i = 1
        yield format_sse_event(
            "message_start",
            {
                "conversation_id": str(conversation_id),
                "message_id": str(msg.id),
                "user_message_id": None,
                "model_id": msg.model_id,
                "provider_id": str(msg.provider_id) if msg.provider_id else None,
                "created_at": msg.created_at.isoformat(),
            },
            event_id=seq_i,
        )
        if msg.content:
            seq_i += 1
            yield format_sse_event(
                "token",
                {"message_id": str(msg.id), "delta": msg.content},
                event_id=seq_i,
            )
        if msg.status == "error":
            seq_i += 1
            yield format_sse_event(
                "error",
                {
                    "message_id": str(msg.id),
                    "code": "internal",
                    "message": msg.error or "Generation failed.",
                },
                event_id=seq_i,
            )
            finish_reason = "error"
        elif msg.status == "stopped":
            finish_reason = "stopped"
        else:
            finish_reason = "stop"
        seq_i += 1
        yield format_sse_event(
            "message_end",
            {
                "message_id": str(msg.id),
                "finish_reason": finish_reason,
                "usage": msg.usage,
            },
            event_id=seq_i,
        )

    return _replay_completed()


async def run_headless_chat_turn(
    db: AsyncSession,
    *,
    user: User,
    bot: Bot,
    conversation: Conversation,
    prompt: str,
    settings: Settings,
) -> tuple[Message | None, str | None]:
    """Execute one non-interactive agent turn for scheduled routines (headless_routine=True)."""
    now = utcnow()
    user_seq = await _next_seq(db, conversation.id)
    user_msg = Message(
        id=uuid.uuid4(),
        conversation_id=conversation.id,
        user_id=user.id,
        role="user",
        content=prompt,
        status="complete",
        tool_calls=[],
        seq=user_seq,
        created_at=now,
        updated_at=now,
    )
    db.add(user_msg)
    await db.flush()

    conversation.last_message_at = now
    conversation.updated_at = now

    provider, model_id, resolve_err = await _resolve_provider_and_model(
        db, conv=conversation, bot=bot, user=user
    )
    assistant_msg = Message(
        id=uuid.uuid4(),
        conversation_id=conversation.id,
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
    )
    db.add(assistant_msg)
    await db.commit()
    await db.refresh(assistant_msg)

    if resolve_err or provider is None or model_id is None:
        return assistant_msg, resolve_err or "No LLM provider is configured."

    try:
        adapter = await create_adapter_for_provider(
            db, provider=provider, user=user, settings=settings
        )
    except DecryptionError:
        err_msg = "Stored provider credentials could not be decrypted."
        await _persist_message_state(
            message_id=assistant_msg.id,
            conversation_id=conversation.id,
            content="",
            status="error",
            error=err_msg,
            update_last_message_at=True,
        )
        await db.refresh(assistant_msg)
        return assistant_msg, err_msg

    hist_res = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.user_id == user.id,
            Message.seq <= user_msg.seq,
        )
        .order_by(Message.seq.asc())
    )
    history = list(hist_res.scalars().all())
    chat_messages, notices = _build_llm_messages(
        bot=bot,
        history=history,
        files_by_msg={},
        provider=provider,
        model_id=model_id,
        settings=settings,
    )

    enabled_tools_cfg = bot.enabled_tools if bot is not None else {}
    enabled_tool_specs = get_enabled_tools_for_bot(enabled_tools_cfg)
    mcp_tool_specs = await build_mcp_tool_specs_for_bot(
        db, user=user, enabled_tools_cfg=enabled_tools_cfg, settings=settings
    )
    if mcp_tool_specs:
        enabled_tool_specs = [*enabled_tool_specs, *mcp_tool_specs]
    execution_policy = bot.execution_policy if bot is not None else "safe_reads_auto"

    if enabled_tools_cfg.get("memory"):
        mem_budget = await get_memory_injection_budget(db, settings)
        mem_ctx = await build_memory_context(
            db,
            user_id=user.id,
            bot_id=bot.id,
            query=prompt,
            budget_chars=mem_budget,
            max_items=settings.memory_injection_max_items,
        )
        if mem_ctx:
            insert_idx = 1 if chat_messages and chat_messages[0].role == "system" else 0
            chat_messages.insert(insert_idx, ChatMessage(role="system", content=mem_ctx))

    chat_request = ChatRequest(
        model=model_id,
        messages=chat_messages,
        temperature=bot.temperature,
    )
    stream = ActiveStream(
        conversation_id=conversation.id,
        message_id=assistant_msg.id,
        user_message_id=user_msg.id,
        user_id=user.id,
        provider_id=provider.id,
        model_id=model_id,
        created_at=assistant_msg.created_at,
        notices=notices,
    )
    await _run_streaming_task(
        stream=stream,
        adapter=adapter,
        chat_request=chat_request,
        settings=settings,
        bot_id=bot.id,
        bot_name=bot.name,
        enabled_tool_specs=enabled_tool_specs,
        execution_policy=execution_policy,
        headless_routine=True,
    )
    await db.refresh(assistant_msg)
    return assistant_msg, assistant_msg.error
