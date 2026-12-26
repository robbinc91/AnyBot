"""Multi-bot group chat rooms: CRUD, mentions, routing, Stop, attributed SSE (§16.3, §16.4)."""

import asyncio
import json
import logging
import re
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import DecryptionError
from app.core.errors import AppError
from app.core.rate_limit import get_redis_client
from app.db.base import utcnow
from app.db.models import (
    Bot,
    Conversation,
    ConversationParticipant,
    FileRecord,
    Message,
    User,
)
from app.db.session import get_session_factory
from app.schemas.conversations import (
    MessageOut,
    RoomCreateRequest,
    RoomOut,
    RoomParticipantOut,
    RoomUpdateRequest,
)
from app.schemas.files import FileOut
from app.services.chat import (
    ActiveStream,
    _build_llm_messages,
    _next_seq,
    _resolve_provider_and_model,
    _run_streaming_task,
    cancel_redis_key,
    format_sse_event,
)
from app.services.llm.types import ChatMessage, ChatRequest
from app.services.mcp import build_mcp_tool_specs_for_bot
from app.services.memory import build_memory_context
from app.services.providers import create_adapter_for_provider
from app.services.settings import get_memory_injection_budget
from app.services.tools import get_enabled_tools_for_bot, strip_null_bytes

logger = logging.getLogger(__name__)

MIN_ROOM_PARTICIPANTS = 2
MAX_ROOM_PARTICIPANTS = 10
HARD_MAX_BOT_TURNS = 10
ROOM_STOP_TTL_SECONDS = 300
ROOM_EVENTS_TTL_SECONDS = 600
HEARTBEAT_INTERVAL_SECONDS = 15.0

RoomSSEItem = tuple[int, str, dict[str, Any]] | None

# Code-span / fenced-block masking regex (§16.4 #10).
_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")


def room_stop_redis_key(room_id: uuid.UUID) -> str:
    return f"room:stop:{room_id}"


def room_run_stop_redis_key(run_id: uuid.UUID) -> str:
    return f"room:run:{run_id}:stop"


def room_events_redis_key(room_id: uuid.UUID) -> str:
    return f"room:events:{room_id}"


def _mask_code_spans(text: str) -> str:
    """Replace fenced and inline code spans with spaces of equal length so indices stay valid."""
    masked = _FENCED_CODE_RE.sub(lambda m: " " * (m.end() - m.start()), text)
    masked = _INLINE_CODE_RE.sub(lambda m: " " * (m.end() - m.start()), masked)
    return masked


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def parse_bot_mentions(
    text: str,
    participants: list[RoomParticipantOut],
    *,
    exclude_bot_id: uuid.UUID | None = None,
) -> list[RoomParticipantOut]:
    """Parse @BotName mentions (case-insensitive longest-match, ignores code spans, §16.4 #10).

    Supports quoted mentions (@"Backend Engineer", @'Backend Engineer') and unquoted multi-word
    names. Ties on duplicate names in the same room resolve to lowest position.
    Returns matched participants in order of first appearance, deduplicated by bot_id.
    """
    if not text or not participants:
        return []

    masked = _mask_code_spans(text)
    n = len(masked)

    # Sort candidates by longest name first, then lowest position (§16.4 #3).
    ordered = sorted(
        participants,
        key=lambda p: (-len(p.name.strip()), p.position, str(p.bot_id)),
    )

    consumed = [False] * n
    hits: list[tuple[int, RoomParticipantOut]] = []

    def _span_free(start: int, end: int) -> bool:
        return not any(consumed[i] for i in range(start, end))

    def _mark_span(start: int, end: int) -> None:
        for i in range(start, end):
            consumed[i] = True

    def _valid_at_prefix(at_idx: int) -> bool:
        return at_idx == 0 or not _is_word_char(masked[at_idx - 1])

    def _valid_suffix(end_idx: int) -> bool:
        return end_idx >= n or not _is_word_char(masked[end_idx])

    lower_masked = masked.lower()

    # Pass 1: quoted mentions @"Name" or @'Name'.
    for p in ordered:
        name = p.name.strip()
        if not name:
            continue
        for quote in ('"', "'"):
            needle = f"@{quote}{name.lower()}{quote}"
            pos = 0
            while True:
                idx = lower_masked.find(needle, pos)
                if idx == -1:
                    break
                end = idx + len(needle)
                if _valid_at_prefix(idx) and _span_free(idx, end):
                    _mark_span(idx, end)
                    hits.append((idx, p))
                pos = idx + 1

    # Pass 2: unquoted @Name (longest-match first).
    for p in ordered:
        name = p.name.strip()
        if not name:
            continue
        needle = f"@{name.lower()}"
        pos = 0
        while True:
            idx = lower_masked.find(needle, pos)
            if idx == -1:
                break
            end = idx + len(needle)
            if _valid_at_prefix(idx) and _valid_suffix(end) and _span_free(idx, end):
                _mark_span(idx, end)
                hits.append((idx, p))
            pos = idx + 1

    hits.sort(key=lambda item: item[0])
    seen_ids: set[uuid.UUID] = set()
    result: list[RoomParticipantOut] = []
    for _, p in hits:
        if exclude_bot_id is not None and p.bot_id == exclude_bot_id:
            continue
        if p.bot_id in seen_ids:
            continue
        seen_ids.add(p.bot_id)
        result.append(p)
    return result


@dataclass
class ActiveRoomRun:
    room_id: uuid.UUID
    run_id: uuid.UUID
    user_id: uuid.UUID
    settings: Settings
    # Persisted user message that triggered this run; echoed as message_start.user_message_id.
    user_message_id: uuid.UUID
    event_seq: int = 0
    events: list[tuple[int, str, dict[str, Any]]] = field(default_factory=list)
    subscribers: list[asyncio.Queue[RoomSSEItem]] = field(default_factory=list)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    current_bot_stream: ActiveStream | None = None
    finished: bool = False
    task: asyncio.Task[None] | None = None
    _redis_tasks: set[asyncio.Task[None]] = field(default_factory=set)

    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        self.event_seq += 1
        seq = self.event_seq
        payload = dict(data)
        self.events.append((seq, event_type, payload))
        item: RoomSSEItem = (seq, event_type, payload)
        for q in list(self.subscribers):
            q.put_nowait(item)
        # Best-effort persist to Redis list (TTL 600s) for cross-request re-attach (§16.4 #10).
        try:
            loop = asyncio.get_running_loop()
            t = loop.create_task(self._push_redis_event(seq, event_type, payload))
            self._redis_tasks.add(t)
            t.add_done_callback(self._redis_tasks.discard)
        except RuntimeError:
            pass

    async def _push_redis_event(self, seq: int, event_type: str, payload: dict[str, Any]) -> None:
        try:
            redis = await get_redis_client(self.settings)
            key = room_events_redis_key(self.room_id)
            encoded = json.dumps(
                {"seq": seq, "event": event_type, "data": payload}, ensure_ascii=False
            )
            await redis.rpush(key, encoded)
            await redis.expire(key, ROOM_EVENTS_TTL_SECONDS)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Redis room event push skipped: %s", type(exc).__name__)

    async def flush_redis(self) -> None:
        if self._redis_tasks:
            await asyncio.gather(*list(self._redis_tasks), return_exceptions=True)

    def subscribe(
        self, after_seq: int = 0
    ) -> tuple[list[tuple[int, str, dict[str, Any]]], asyncio.Queue[RoomSSEItem]]:
        q: asyncio.Queue[RoomSSEItem] = asyncio.Queue()
        replay = [ev for ev in self.events if ev[0] > after_seq]
        if not self.finished:
            self.subscribers.append(q)
        else:
            q.put_nowait(None)
        return replay, q

    def unsubscribe(self, q: asyncio.Queue[RoomSSEItem]) -> None:
        try:
            self.subscribers.remove(q)
        except ValueError:
            pass

    def finish(self) -> None:
        self.finished = True
        for q in list(self.subscribers):
            q.put_nowait(None)


_active_rooms: dict[uuid.UUID, ActiveRoomRun] = {}


def get_active_room_run(room_id: uuid.UUID) -> ActiveRoomRun | None:
    run = _active_rooms.get(room_id)
    if run is not None and not run.finished:
        return run
    return None


async def wait_for_all_room_runs() -> None:
    """Wait for all active background room runs (used in shutdown / tests)."""
    tasks = [r.task for r in list(_active_rooms.values()) if r.task is not None]
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def _is_room_stopped(run: ActiveRoomRun) -> bool:
    if run.cancel_event.is_set():
        return True
    try:
        redis = await get_redis_client(run.settings)
        if await redis.get(room_stop_redis_key(run.room_id)):
            run.cancel_event.set()
            return True
        if await redis.get(room_run_stop_redis_key(run.run_id)):
            run.cancel_event.set()
            return True
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis room stop check skipped: %s", type(exc).__name__)
    return False


async def _watch_room_stop(run: ActiveRoomRun) -> None:
    """Poll Redis stop flags while a room run executes so multi-worker Stop halts immediately."""
    try:
        while not run.finished:
            if await _is_room_stopped(run):
                if run.current_bot_stream is not None:
                    run.current_bot_stream.cancel_event.set()
                return
            await asyncio.sleep(0.05)
    except asyncio.CancelledError:
        pass


# ---- Room CRUD & Participant Management -------------------------------------


async def get_owned_room(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    user: User,
) -> Conversation:
    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == room_id,
                Conversation.user_id == user.id,
                Conversation.kind == "room",
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise AppError(404, "Room not found.", "not_found")
    return conv


async def _load_room_participants(
    db: AsyncSession,
    *,
    room_ids: list[uuid.UUID],
    user_id: uuid.UUID,
) -> dict[uuid.UUID, list[RoomParticipantOut]]:
    if not room_ids:
        return {}
    rows = (
        await db.execute(
            select(ConversationParticipant, Bot)
            .join(Bot, Bot.id == ConversationParticipant.bot_id)
            .where(
                ConversationParticipant.conversation_id.in_(room_ids),
                Bot.user_id == user_id,
            )
            .order_by(
                ConversationParticipant.position.asc(),
                ConversationParticipant.created_at.asc(),
            )
        )
    ).all()
    grouped: dict[uuid.UUID, list[RoomParticipantOut]] = defaultdict(list)
    for part, bot in rows:
        grouped[part.conversation_id].append(
            RoomParticipantOut(
                bot_id=bot.id,
                name=bot.name,
                description=bot.description,
                avatar_icon=bot.avatar_icon,
                position=part.position,
            )
        )
    return grouped


def _to_room_out(room: Conversation, participants: list[RoomParticipantOut]) -> RoomOut:
    return RoomOut(
        id=room.id,
        user_id=room.user_id,
        title=room.title,
        kind="room",
        room_instructions=room.room_instructions,
        routing_mode=room.routing_mode,  # type: ignore[arg-type]
        coordinator_bot_id=room.coordinator_bot_id,
        max_bot_turns=room.max_bot_turns,
        is_archived=room.is_archived,
        participants=participants,
        last_message_at=room.last_message_at,
        created_at=room.created_at,
        updated_at=room.updated_at,
    )


async def list_rooms(db: AsyncSession, *, user: User) -> list[RoomOut]:
    rooms = list(
        (
            await db.execute(
                select(Conversation)
                .where(Conversation.user_id == user.id, Conversation.kind == "room")
                .order_by(
                    func.coalesce(Conversation.last_message_at, Conversation.updated_at).desc(),
                    Conversation.created_at.desc(),
                )
            )
        )
        .scalars()
        .all()
    )
    parts_map = await _load_room_participants(db, room_ids=[r.id for r in rooms], user_id=user.id)
    return [_to_room_out(r, parts_map.get(r.id, [])) for r in rooms]


async def get_room(db: AsyncSession, *, room_id: uuid.UUID, user: User) -> RoomOut:
    room = await get_owned_room(db, room_id=room_id, user=user)
    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    return _to_room_out(room, parts_map.get(room.id, []))


async def create_room(
    db: AsyncSession,
    *,
    payload: RoomCreateRequest,
    user: User,
) -> RoomOut:
    unique_bot_ids = list(dict.fromkeys(payload.bot_ids))
    if len(unique_bot_ids) < MIN_ROOM_PARTICIPANTS:
        raise AppError(
            422,
            f"A group room requires at least {MIN_ROOM_PARTICIPANTS} unique bots.",
            "min_participants_required",
        )
    if len(unique_bot_ids) > MAX_ROOM_PARTICIPANTS:
        raise AppError(
            422,
            f"A group room allows at most {MAX_ROOM_PARTICIPANTS} participants.",
            "max_participants_exceeded",
        )

    bots_res = await db.execute(
        select(Bot).where(Bot.id.in_(unique_bot_ids), Bot.user_id == user.id)
    )
    found_bots = {b.id: b for b in bots_res.scalars().all()}
    if len(found_bots) != len(unique_bot_ids):
        raise AppError(404, "One or more bots were not found.", "not_found")

    coordinator_id = payload.coordinator_bot_id
    if payload.routing_mode == "coordinator":
        if coordinator_id is None or coordinator_id not in found_bots:
            raise AppError(
                422,
                "coordinator_bot_id must be one of the room's participants "
                "when routing_mode is 'coordinator'.",
                "invalid_coordinator",
            )
    elif coordinator_id is not None and coordinator_id not in found_bots:
        raise AppError(
            422,
            "coordinator_bot_id must be one of the room's participants.",
            "invalid_coordinator",
        )

    now = utcnow()
    room = Conversation(
        id=uuid.uuid4(),
        user_id=user.id,
        bot_id=None,
        title=payload.title.strip(),
        kind="room",
        room_instructions=payload.room_instructions,
        routing_mode=payload.routing_mode,
        coordinator_bot_id=coordinator_id,
        max_bot_turns=payload.max_bot_turns,
        is_archived=False,
        created_at=now,
        updated_at=now,
    )
    db.add(room)
    await db.flush()

    for idx, bid in enumerate(unique_bot_ids):
        db.add(
            ConversationParticipant(
                id=uuid.uuid4(),
                conversation_id=room.id,
                bot_id=bid,
                position=idx,
                created_at=now,
            )
        )

    await db.commit()
    await db.refresh(room)
    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    return _to_room_out(room, parts_map.get(room.id, []))


async def update_room(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    payload: RoomUpdateRequest,
    user: User,
) -> RoomOut:
    room = await get_owned_room(db, room_id=room_id, user=user)
    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    current_parts = parts_map.get(room.id, [])
    participant_ids = {p.bot_id for p in current_parts}

    fields = payload.model_fields_set
    if "title" in fields and payload.title is not None:
        room.title = payload.title.strip()
    if "room_instructions" in fields:
        room.room_instructions = payload.room_instructions
    if "max_bot_turns" in fields and payload.max_bot_turns is not None:
        room.max_bot_turns = payload.max_bot_turns
    if "is_archived" in fields and payload.is_archived is not None:
        room.is_archived = payload.is_archived

    new_mode = (
        payload.routing_mode
        if ("routing_mode" in fields and payload.routing_mode)
        else room.routing_mode
    )
    new_coord = (
        payload.coordinator_bot_id if "coordinator_bot_id" in fields else room.coordinator_bot_id
    )

    if "routing_mode" in fields or "coordinator_bot_id" in fields:
        if new_mode == "coordinator":
            if new_coord is None or new_coord not in participant_ids:
                raise AppError(
                    422,
                    "coordinator_bot_id must be a current participant "
                    "when routing_mode is 'coordinator'.",
                    "invalid_coordinator",
                )
        elif new_coord is not None and new_coord not in participant_ids:
            raise AppError(
                422,
                "coordinator_bot_id must be a current participant.",
                "invalid_coordinator",
            )
        room.routing_mode = new_mode
        room.coordinator_bot_id = new_coord

    room.updated_at = utcnow()
    await db.commit()
    await db.refresh(room)
    return _to_room_out(room, current_parts)


async def delete_room(db: AsyncSession, *, room_id: uuid.UUID, user: User) -> None:
    room = await get_owned_room(db, room_id=room_id, user=user)
    await db.delete(room)
    await db.commit()


async def add_room_participant(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    bot_id: uuid.UUID,
    user: User,
) -> RoomOut:
    room = await get_owned_room(db, room_id=room_id, user=user)
    bot = (
        await db.execute(select(Bot).where(Bot.id == bot_id, Bot.user_id == user.id))
    ).scalar_one_or_none()
    if bot is None:
        raise AppError(404, "Bot not found.", "not_found")

    existing = list(
        (
            await db.execute(
                select(ConversationParticipant).where(
                    ConversationParticipant.conversation_id == room.id
                )
            )
        )
        .scalars()
        .all()
    )
    if any(p.bot_id == bot_id for p in existing):
        raise AppError(409, "Bot is already a participant in this room.", "already_participant")
    if len(existing) >= MAX_ROOM_PARTICIPANTS:
        raise AppError(
            422,
            f"A group room allows at most {MAX_ROOM_PARTICIPANTS} participants.",
            "max_participants_exceeded",
        )

    next_pos = max((p.position for p in existing), default=-1) + 1
    db.add(
        ConversationParticipant(
            id=uuid.uuid4(),
            conversation_id=room.id,
            bot_id=bot_id,
            position=next_pos,
            created_at=utcnow(),
        )
    )
    room.updated_at = utcnow()
    await db.commit()
    await db.refresh(room)
    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    return _to_room_out(room, parts_map.get(room.id, []))


async def remove_room_participant(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    bot_id: uuid.UUID,
    user: User,
) -> RoomOut:
    room = await get_owned_room(db, room_id=room_id, user=user)
    existing = list(
        (
            await db.execute(
                select(ConversationParticipant)
                .where(ConversationParticipant.conversation_id == room.id)
                .order_by(
                    ConversationParticipant.position.asc(),
                    ConversationParticipant.created_at.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    target = next((p for p in existing if p.bot_id == bot_id), None)
    if target is None:
        raise AppError(404, "Participant not found in room.", "not_found")
    remaining = [p for p in existing if p.bot_id != bot_id]
    if len(remaining) < MIN_ROOM_PARTICIPANTS:
        raise AppError(
            422,
            f"A group room must keep at least {MIN_ROOM_PARTICIPANTS} participants.",
            "min_participants_required",
        )

    await db.execute(delete(ConversationParticipant).where(ConversationParticipant.id == target.id))
    if room.coordinator_bot_id == bot_id:
        room.coordinator_bot_id = remaining[0].bot_id
    room.updated_at = utcnow()
    await db.commit()
    await db.refresh(room)
    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    return _to_room_out(room, parts_map.get(room.id, []))


async def list_room_messages(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    user: User,
    after_seq: int | None = None,
    limit: int = 100,
) -> list[MessageOut]:
    await get_owned_room(db, room_id=room_id, user=user)
    stmt = select(Message).where(Message.conversation_id == room_id, Message.user_id == user.id)
    if after_seq is not None:
        stmt = stmt.where(Message.seq > after_seq)
    stmt = stmt.order_by(Message.seq.asc()).limit(limit)
    messages = list((await db.execute(stmt)).scalars().all())
    if not messages:
        return []

    msg_ids = [m.id for m in messages]
    files_res = await db.execute(
        select(FileRecord)
        .where(FileRecord.message_id.in_(msg_ids), FileRecord.user_id == user.id)
        .order_by(FileRecord.created_at.asc())
    )
    files_by_msg: dict[uuid.UUID, list[FileOut]] = defaultdict(list)
    for f in files_res.scalars().all():
        if f.message_id is not None:
            files_by_msg[f.message_id].append(FileOut.model_validate(f))

    return [
        MessageOut(
            id=m.id,
            conversation_id=m.conversation_id,
            user_id=m.user_id,
            role=m.role,  # type: ignore[arg-type]
            content=m.content,
            status=m.status,  # type: ignore[arg-type]
            tool_calls=list(m.tool_calls or []),
            provider_id=m.provider_id,
            model_id=m.model_id,
            usage=m.usage,
            error=m.error,
            seq=m.seq,
            sender_bot_id=m.sender_bot_id,
            sender_bot_name=m.sender_bot_name,
            files=files_by_msg.get(m.id, []),
            created_at=m.created_at,
            updated_at=m.updated_at,
        )
        for m in messages
    ]


# ---- Room Orchestrator & SSE Streaming --------------------------------------


def _build_room_system_instructions(
    room_instructions: str | None,
    participants: list[RoomParticipantOut],
    current_bot_name: str,
) -> str:
    roster = ", ".join(p.name for p in participants)
    header = (
        f"You are participating in a multi-bot group chat room as '{current_bot_name}'. "
        f"Participants: {roster}. "
        "To invite another participant to respond after you, mention them with @BotName "
        '(use @"Bot Name" for multi-word names). Messages from other bots appear prefixed '
        "with [Bot Name]."
    )
    if room_instructions and room_instructions.strip():
        return f"{header}\n\nRoom instructions:\n{room_instructions.strip()}"
    return header


async def _run_room_orchestrator(
    *,
    run: ActiveRoomRun,
    room_title: str,
    room_instructions: str | None,
    participants: list[RoomParticipantOut],
    initial_queue: list[RoomParticipantOut],
    max_turns: int,
    user_content: str,
    attached_file_ids: list[uuid.UUID],
) -> None:
    watcher = asyncio.create_task(_watch_room_stop(run))
    turns_executed = 0
    turns_succeeded = 0
    turns_errored = 0
    stopped = False
    queue: deque[RoomParticipantOut] = deque(initial_queue)
    participant_by_id = {p.bot_id: p for p in participants}
    factory = get_session_factory()

    try:
        while queue and turns_executed < max_turns:
            if await _is_room_stopped(run):
                stopped = True
                break

            speaker = queue.popleft()
            turn_index = turns_executed + 1
            run.emit(
                "turn_start",
                {
                    "room_id": str(run.room_id),
                    "bot_id": str(speaker.bot_id),
                    "bot_name": speaker.name,
                    "avatar_icon": speaker.avatar_icon,
                    "turn_index": turn_index,
                    "max_turns": max_turns,
                },
            )

            async with factory() as db:
                user = (
                    await db.execute(select(User).where(User.id == run.user_id))
                ).scalar_one_or_none()
                room = (
                    await db.execute(select(Conversation).where(Conversation.id == run.room_id))
                ).scalar_one_or_none()
                bot = (
                    await db.execute(
                        select(Bot).where(Bot.id == speaker.bot_id, Bot.user_id == run.user_id)
                    )
                ).scalar_one_or_none()
                if user is None or room is None or bot is None:
                    turns_executed += 1
                    turns_errored += 1
                    run.emit(
                        "error",
                        {
                            "bot_id": str(speaker.bot_id),
                            "bot_name": speaker.name,
                            "code": "not_found",
                            "message": f"Participant bot '{speaker.name}' is no longer available.",
                        },
                    )
                    continue

                now = utcnow()
                seq = await _next_seq(db, room.id)
                provider, model_id, resolve_err = await _resolve_provider_and_model(
                    db, conv=room, bot=bot, user=user
                )
                assistant_msg = Message(
                    id=uuid.uuid4(),
                    conversation_id=room.id,
                    user_id=user.id,
                    role="assistant",
                    content="",
                    status="error" if resolve_err else "streaming",
                    tool_calls=[],
                    provider_id=provider.id if provider else None,
                    model_id=model_id,
                    error=resolve_err,
                    seq=seq,
                    created_at=now,
                    updated_at=now,
                    sender_bot_id=bot.id,
                    sender_bot_name=bot.name[:120],
                )
                db.add(assistant_msg)
                room.last_message_at = now
                room.updated_at = now
                await db.commit()
                await db.refresh(assistant_msg)

                if resolve_err or provider is None or model_id is None:
                    turns_executed += 1
                    turns_errored += 1
                    run.emit(
                        "message_start",
                        {
                            "conversation_id": str(room.id),
                            "message_id": str(assistant_msg.id),
                            "user_message_id": str(run.user_message_id),
                            "bot_id": str(bot.id),
                            "bot_name": bot.name,
                            "model_id": model_id,
                            "provider_id": str(provider.id) if provider else None,
                            "created_at": assistant_msg.created_at.isoformat(),
                        },
                    )
                    run.emit(
                        "error",
                        {
                            "message_id": str(assistant_msg.id),
                            "bot_id": str(bot.id),
                            "bot_name": bot.name,
                            "code": "no_provider_configured",
                            "message": resolve_err or "No LLM provider is configured.",
                        },
                    )
                    run.emit(
                        "message_end",
                        {
                            "message_id": str(assistant_msg.id),
                            "bot_id": str(bot.id),
                            "bot_name": bot.name,
                            "finish_reason": "error",
                            "usage": None,
                        },
                    )
                    continue

                try:
                    adapter = await create_adapter_for_provider(
                        db, provider=provider, user=user, settings=run.settings
                    )
                except DecryptionError:
                    turns_executed += 1
                    turns_errored += 1
                    err_msg = "Stored provider credentials could not be decrypted."
                    assistant_msg.status = "error"
                    assistant_msg.error = err_msg
                    await db.commit()
                    run.emit(
                        "error",
                        {
                            "message_id": str(assistant_msg.id),
                            "bot_id": str(bot.id),
                            "bot_name": bot.name,
                            "code": "credential_error",
                            "message": err_msg,
                        },
                    )
                    run.emit(
                        "message_end",
                        {
                            "message_id": str(assistant_msg.id),
                            "bot_id": str(bot.id),
                            "bot_name": bot.name,
                            "finish_reason": "error",
                            "usage": None,
                        },
                    )
                    continue

                hist_res = await db.execute(
                    select(Message)
                    .where(
                        Message.conversation_id == room.id,
                        Message.user_id == user.id,
                        Message.seq < assistant_msg.seq,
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

                composed_room_instructions = _build_room_system_instructions(
                    room_instructions, participants, bot.name
                )
                chat_messages, notices = _build_llm_messages(
                    bot=bot,
                    history=history,
                    files_by_msg=files_by_msg,
                    provider=provider,
                    model_id=model_id,
                    settings=run.settings,
                    room_instructions=composed_room_instructions,
                    speaker_bot_id=bot.id,
                )

                enabled_tools_cfg = bot.enabled_tools or {}
                enabled_tool_specs = get_enabled_tools_for_bot(enabled_tools_cfg)
                mcp_tool_specs = await build_mcp_tool_specs_for_bot(
                    db,
                    user=user,
                    enabled_tools_cfg=enabled_tools_cfg,
                    settings=run.settings,
                )
                if mcp_tool_specs:
                    enabled_tool_specs = [*enabled_tool_specs, *mcp_tool_specs]

                if enabled_tools_cfg.get("memory"):
                    mem_budget = await get_memory_injection_budget(db, run.settings)
                    mem_ctx = await build_memory_context(
                        db,
                        user_id=user.id,
                        bot_id=bot.id,
                        query=user_content,
                        budget_chars=mem_budget,
                        max_items=run.settings.memory_injection_max_items,
                    )
                    if mem_ctx:
                        insert_idx = 1 if chat_messages and chat_messages[0].role == "system" else 0
                        chat_messages.insert(
                            insert_idx, ChatMessage(role="system", content=mem_ctx)
                        )

                if enabled_tools_cfg.get("shell") and attached_file_ids:
                    try:
                        from app.services.sandbox import stage_uploaded_files_in_workspace

                        latest_files_res = await db.execute(
                            select(FileRecord).where(
                                FileRecord.id.in_(attached_file_ids),
                                FileRecord.user_id == user.id,
                            )
                        )
                        latest_files = list(latest_files_res.scalars().all())
                        staged = stage_uploaded_files_in_workspace(
                            latest_files, user_id=user.id, settings=run.settings
                        )
                        if staged:
                            notices.append(f"Staged {len(staged)} file(s) in workspace uploads/.")
                    except (ImportError, OSError):
                        pass

                bot_id_val = bot.id
                bot_name_val = bot.name
                bot_policy = bot.execution_policy
                provider_id_val = provider.id
                assistant_msg_id = assistant_msg.id
                assistant_created_at = assistant_msg.created_at
                chat_request = ChatRequest(
                    model=model_id,
                    messages=chat_messages,
                    temperature=bot.temperature,
                )

            bot_stream = ActiveStream(
                conversation_id=run.room_id,
                message_id=assistant_msg_id,
                user_message_id=run.user_message_id,
                user_id=run.user_id,
                provider_id=provider_id_val,
                model_id=model_id,
                created_at=assistant_created_at,
                notices=notices,
                bot_id=bot_id_val,
                bot_name=bot_name_val,
                extra_event_fields={"bot_id": str(bot_id_val), "bot_name": bot_name_val},
                on_emit=run.emit,
            )
            run.current_bot_stream = bot_stream
            if run.cancel_event.is_set():
                bot_stream.cancel_event.set()

            await _run_streaming_task(
                stream=bot_stream,
                adapter=adapter,
                chat_request=chat_request,
                settings=run.settings,
                bot_id=bot_id_val,
                bot_name=bot_name_val,
                enabled_tool_specs=enabled_tool_specs,
                execution_policy=bot_policy,
                headless_routine=False,
                parent_stream=bot_stream,
                approval_conversation_id=run.room_id,
                approval_message_id=assistant_msg_id,
                manage_registry=False,
            )
            run.current_bot_stream = None
            turns_executed += 1

            if bot_stream.final_status == "stopped" or await _is_room_stopped(run):
                stopped = True
                break
            if bot_stream.final_status == "error":
                turns_errored += 1
            else:
                turns_succeeded += 1
                follow_ups = parse_bot_mentions(
                    bot_stream.accumulated_text,
                    participants,
                    exclude_bot_id=bot_id_val,
                )
                queued_ids = {p.bot_id for p in queue}
                for fu in follow_ups:
                    if fu.bot_id not in queued_ids and fu.bot_id in participant_by_id:
                        queue.append(fu)
                        queued_ids.add(fu.bot_id)

    except asyncio.CancelledError:
        stopped = True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Room orchestrator failed for %s: %s", run.room_id, type(exc).__name__)
        turns_errored += 1
        run.emit(
            "error",
            {
                "room_id": str(run.room_id),
                "code": "internal",
                "message": "An unexpected error occurred in the group room.",
            },
        )
    finally:
        run.current_bot_stream = None
        watcher.cancel()
        try:
            await watcher
        except asyncio.CancelledError:
            pass
        except Exception as watch_exc:  # noqa: BLE001
            logger.debug("Room stop watcher cleanup error: %s", type(watch_exc).__name__)

        if stopped:
            final_status = "stopped"
        elif turns_errored > 0 and turns_succeeded == 0:
            final_status = "failed"
        elif turns_errored > 0:
            final_status = "partial_error"
        else:
            final_status = "completed"

        run.emit(
            "room_run_end",
            {
                "room_id": str(run.room_id),
                "turns_executed": turns_executed,
                "stopped": stopped,
                "status": final_status,
            },
        )
        await run.flush_redis()
        _active_rooms.pop(run.room_id, None)
        run.finish()


async def _stream_room_events(
    run: ActiveRoomRun,
    replay: list[tuple[int, str, dict[str, Any]]],
    queue: asyncio.Queue[RoomSSEItem],
):
    try:
        for seq, ev_type, ev_data in replay:
            yield format_sse_event(ev_type, ev_data, event_id=seq)
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_INTERVAL_SECONDS)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            if item is None:
                break
            seq, ev_type, ev_data = item
            yield format_sse_event(ev_type, ev_data, event_id=seq)
    finally:
        run.unsubscribe(queue)


async def start_room_message_stream(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    user: User,
    content: str,
    file_ids: list[uuid.UUID],
    settings: Settings,
):
    """Persist user message, validate invariants, clear prior Stop, start attributed room SSE."""
    room = await get_owned_room(db, room_id=room_id, user=user)
    if room.is_archived:
        raise AppError(409, "Archived rooms are read-only.", "conversation_archived")
    if get_active_room_run(room.id) is not None:
        raise AppError(409, "Room run already in progress.", "room_run_in_progress")

    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    participants = parts_map.get(room.id, [])
    if len(participants) < MIN_ROOM_PARTICIPANTS:
        raise AppError(
            400,
            "Room needs at least 2 participants to send messages.",
            "min_participants_required",
        )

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

    safe_content = strip_null_bytes(content)
    now = utcnow()
    user_seq = await _next_seq(db, room.id)
    user_msg = Message(
        id=uuid.uuid4(),
        conversation_id=room.id,
        user_id=user.id,
        role="user",
        content=safe_content,
        status="complete",
        tool_calls=[],
        seq=user_seq,
        created_at=now,
        updated_at=now,
    )
    db.add(user_msg)
    await db.flush()
    for f in attached_files:
        f.conversation_id = room.id
        f.message_id = user_msg.id
    room.last_message_at = now
    room.updated_at = now
    await db.commit()

    # Clear stale room:stop:{room_id} and prior event log at start of every new run (§16.4 #9).
    try:
        redis = await get_redis_client(settings)
        await redis.delete(room_stop_redis_key(room.id))
        await redis.delete(room_events_redis_key(room.id))
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis room key reset skipped: %s", type(exc).__name__)

    mentions = parse_bot_mentions(safe_content, participants)
    if mentions:
        initial_queue = mentions
    elif room.routing_mode == "coordinator":
        coord = next(
            (p for p in participants if p.bot_id == room.coordinator_bot_id),
            participants[0],
        )
        initial_queue = [coord]
    else:
        initial_queue = list(participants)

    effective_max_turns = max(1, min(HARD_MAX_BOT_TURNS, room.max_bot_turns))

    run = ActiveRoomRun(
        room_id=room.id,
        run_id=uuid.uuid4(),
        user_id=user.id,
        settings=settings,
        user_message_id=user_msg.id,
    )
    replay, queue = run.subscribe(after_seq=0)
    _active_rooms[room.id] = run
    run.task = asyncio.create_task(
        _run_room_orchestrator(
            run=run,
            room_title=room.title,
            room_instructions=room.room_instructions,
            participants=participants,
            initial_queue=initial_queue,
            max_turns=effective_max_turns,
            user_content=safe_content,
            attached_file_ids=[f.id for f in attached_files],
        )
    )
    return _stream_room_events(run, replay, queue)


async def stop_room_generation(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    user: User,
    settings: Settings,
) -> uuid.UUID | None:
    """Set Redis room stop flag and cancel active bot stream + queued turns (§16.4 #9)."""
    room = await get_owned_room(db, room_id=room_id, user=user)
    active = get_active_room_run(room.id)
    active_message_id: uuid.UUID | None = None

    try:
        redis = await get_redis_client(settings)
        await redis.set(room_stop_redis_key(room.id), "1", ex=ROOM_STOP_TTL_SECONDS)
        await redis.publish(room_stop_redis_key(room.id), "stop")
        if active is not None:
            await redis.set(room_run_stop_redis_key(active.run_id), "1", ex=ROOM_STOP_TTL_SECONDS)
            if active.current_bot_stream is not None:
                active_message_id = active.current_bot_stream.message_id
                await redis.set(cancel_redis_key(active_message_id), "1", ex=ROOM_STOP_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis room stop publish skipped: %s", type(exc).__name__)

    if active is not None:
        active.cancel_event.set()
        if active.current_bot_stream is not None:
            active_message_id = active.current_bot_stream.message_id
            active.current_bot_stream.cancel_event.set()

    return active_message_id


async def attach_room_stream(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    user: User,
    after_seq: int | None = None,
    settings: Settings,
):
    """Re-attach to an active room run (monotonic per-run seq) or replay missed events."""
    await get_owned_room(db, room_id=room_id, user=user)
    cursor = after_seq or 0

    active = get_active_room_run(room_id)
    if active is not None:
        replay, queue = active.subscribe(after_seq=cursor)
        return _stream_room_events(active, replay, queue)

    redis_events: list[dict[str, Any]] = []
    try:
        redis = await get_redis_client(settings)
        raw_items = await redis.lrange(room_events_redis_key(room_id), 0, -1)
        for raw in raw_items or []:
            parsed = json.loads(raw)
            if int(parsed.get("seq", 0)) > cursor:
                redis_events.append(parsed)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis room replay skipped: %s", type(exc).__name__)

    if redis_events:

        async def _replay_redis():
            for ev in redis_events:
                yield format_sse_event(
                    str(ev["event"]),
                    dict(ev["data"]),
                    event_id=int(ev["seq"]),
                )

        return _replay_redis()

    stmt = select(Message).where(
        Message.conversation_id == room_id,
        Message.user_id == user.id,
        Message.role == "assistant",
    )
    if after_seq is not None:
        stmt = stmt.where(Message.seq > after_seq)
    stmt = stmt.order_by(Message.seq.asc()).limit(50)
    msgs = list((await db.execute(stmt)).scalars().all())

    # Map each assistant turn to the user message that triggered it (latest user
    # message with a lower seq) so replayed message_start carries user_message_id.
    user_rows = (
        await db.execute(
            select(Message.id, Message.seq)
            .where(
                Message.conversation_id == room_id,
                Message.user_id == user.id,
                Message.role == "user",
            )
            .order_by(Message.seq.asc())
        )
    ).all()

    def _triggering_user_message_id(assistant_seq: int) -> str | None:
        trigger: str | None = None
        for user_msg_id, user_seq in user_rows:
            if user_seq >= assistant_seq:
                break
            trigger = str(user_msg_id)
        return trigger

    async def _replay_db():
        if not msgs:
            return
        seq_i = 0
        for msg in msgs:
            bot_id_str = str(msg.sender_bot_id) if msg.sender_bot_id else None
            bot_name_val = msg.sender_bot_name
            seq_i += 1
            yield format_sse_event(
                "message_start",
                {
                    "conversation_id": str(room_id),
                    "message_id": str(msg.id),
                    "user_message_id": _triggering_user_message_id(msg.seq),
                    "bot_id": bot_id_str,
                    "bot_name": bot_name_val,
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
                    {
                        "message_id": str(msg.id),
                        "bot_id": bot_id_str,
                        "bot_name": bot_name_val,
                        "delta": msg.content,
                    },
                    event_id=seq_i,
                )
            if msg.status == "error":
                seq_i += 1
                yield format_sse_event(
                    "error",
                    {
                        "message_id": str(msg.id),
                        "bot_id": bot_id_str,
                        "bot_name": bot_name_val,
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
                    "bot_id": bot_id_str,
                    "bot_name": bot_name_val,
                    "finish_reason": finish_reason,
                    "usage": msg.usage,
                },
                event_id=seq_i,
            )
        seq_i += 1
        yield format_sse_event(
            "room_run_end",
            {
                "room_id": str(room_id),
                "turns_executed": len(msgs),
                "stopped": any(m.status == "stopped" for m in msgs),
                "status": "completed",
            },
            event_id=seq_i,
        )

    return _replay_db()
