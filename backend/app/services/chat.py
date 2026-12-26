"""Real-time SSE chat engine with background generation, Redis cancellation, and reconnect."""

import asyncio
import base64
import json
import logging
import time
import uuid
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
from app.services.conversations import get_owned_conversation
from app.services.files import read_file_bytes
from app.services.llm.types import (
    ChatMessage,
    ChatRequest,
    ContentPart,
    Done,
    ErrorEvent,
    TextDelta,
    Usage,
)
from app.services.llm.vision import supports_vision
from app.services.providers import create_adapter_for_provider, get_visible_provider
from app.services.settings import KEY_DEFAULT_MODEL_ID, KEY_DEFAULT_PROVIDER_ID, get_setting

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

    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        self.event_seq += 1
        item: SSEPayload = (self.event_seq, event_type, data)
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
) -> tuple[list[ChatMessage], list[str]]:
    """Build provider-agnostic ChatMessages with extracted text, vision parts, and notices."""
    model_has_vision = supports_vision(provider.type, model_id, provider.extra_config or {})
    notices: list[str] = []
    chat_messages: list[ChatMessage] = []

    if bot is not None and bot.system_prompt.strip():
        chat_messages.append(ChatMessage(role="system", content=bot.system_prompt.strip()))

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
    if stream.notices:
        payload["notice"] = " ".join(stream.notices)
    return payload


async def _persist_message_state(
    *,
    message_id: uuid.UUID,
    conversation_id: uuid.UUID,
    content: str,
    status: str,
    usage: dict[str, Any] | None = None,
    error: str | None = None,
    update_last_message_at: bool = False,
) -> None:
    factory = get_session_factory()
    now = utcnow()
    async with factory() as db:
        values: dict[str, Any] = {
            "content": content,
            "status": status,
            "updated_at": now,
        }
        if usage is not None:
            values["usage"] = usage
        if error is not None:
            values["error"] = error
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
) -> None:
    """Background task running the provider stream and persisting results independently."""
    watcher = asyncio.create_task(_watch_redis_cancel(stream, settings))
    usage_dict: dict[str, Any] | None = None
    finish_reason = "stop"
    final_status = "complete"
    error_code: str | None = None
    error_message: str | None = None
    last_persist = time.monotonic()

    try:
        stream.emit("message_start", _message_start_payload(stream))
        for notice in stream.notices:
            stream.emit("notice", {"message": notice})

        if await _is_cancelled(stream, settings):
            final_status = "stopped"
            finish_reason = "stopped"
        else:
            event_iter = adapter.stream_chat(chat_request).__aiter__()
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
                        )
                        last_persist = time.monotonic()
                elif isinstance(event, Usage):
                    usage_dict = {
                        "prompt_tokens": event.prompt_tokens,
                        "completion_tokens": event.completion_tokens,
                        "total_tokens": event.total_tokens,
                    }
                elif isinstance(event, Done):
                    finish_reason = event.finish_reason or "stop"
                    if finish_reason not in ("stop", "stopped", "length", "error"):
                        finish_reason = "stop"
                elif isinstance(event, ErrorEvent):
                    final_status = "error"
                    finish_reason = "error"
                    error_code = event.code
                    error_message = event.message
                    break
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

        await _persist_message_state(
            message_id=stream.message_id,
            conversation_id=stream.conversation_id,
            content=stream.accumulated_text,
            status=final_status,
            usage=usage_dict,
            error=error_message,
            update_last_message_at=True,
        )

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

    if msg.status not in ("streaming", "pending"):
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
