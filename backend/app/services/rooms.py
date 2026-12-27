"""Multi-bot group rooms: CRUD, mentions, leader routing, workflows, Stop, SSE (§17.3–17.4)."""

import asyncio
import json
import logging
import re
import uuid
from collections import defaultdict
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
    Workflow,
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
from app.services.tools import (
    ToolContext,
    ToolExecutionOutput,
    ToolSpec,
    get_enabled_tools_for_bot,
    strip_null_bytes,
)
from app.services.workflows import get_default_workflow_map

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
    """Parse @BotName mentions (case-insensitive longest-match, ignores code spans, §16.4 #10)."""
    if not text or not participants:
        return []

    masked = _mask_code_spans(text)
    n = len(masked)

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
    user_message_id: uuid.UUID
    event_seq: int = 0
    events: list[tuple[int, str, dict[str, Any]]] = field(default_factory=list)
    subscribers: list[asyncio.Queue[RoomSSEItem]] = field(default_factory=list)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    active_bot_streams: list[ActiveStream] = field(default_factory=list)
    seq_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    shared_tool_extra: dict[str, Any] = field(default_factory=dict)
    max_turns: int = 20
    finished: bool = False
    task: asyncio.Task[None] | None = None
    _redis_tasks: set[asyncio.Task[None]] = field(default_factory=set)

    @property
    def current_bot_stream(self) -> ActiveStream | None:
        return self.active_bot_streams[0] if self.active_bot_streams else None

    def register_stream(self, stream: ActiveStream) -> None:
        self.active_bot_streams.append(stream)
        if self.cancel_event.is_set():
            stream.cancel_event.set()

    def unregister_stream(self, stream: ActiveStream) -> None:
        try:
            self.active_bot_streams.remove(stream)
        except ValueError:
            pass

    def cancel_all_streams(self) -> None:
        self.cancel_event.set()
        for s in list(self.active_bot_streams):
            s.cancel_event.set()

    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        self.event_seq += 1
        seq = self.event_seq
        payload = dict(data)
        self.events.append((seq, event_type, payload))
        item: RoomSSEItem = (seq, event_type, payload)
        for q in list(self.subscribers):
            q.put_nowait(item)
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
            run.cancel_all_streams()
            return True
        if await redis.get(room_run_stop_redis_key(run.run_id)):
            run.cancel_all_streams()
            return True
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis room stop check skipped: %s", type(exc).__name__)
    return False


async def _watch_room_stop(run: ActiveRoomRun) -> None:
    """Poll Redis stop flags while a room run executes so multi-worker Stop halts immediately."""
    try:
        while not run.finished:
            if await _is_room_stopped(run):
                run.cancel_all_streams()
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


def _to_room_out(
    room: Conversation,
    participants: list[RoomParticipantOut],
    *,
    default_workflow_id: uuid.UUID | None = None,
) -> RoomOut:
    leader_id = room.coordinator_bot_id
    return RoomOut(
        id=room.id,
        user_id=room.user_id,
        title=room.title,
        kind="room",
        room_instructions=room.room_instructions,
        routing_mode=room.routing_mode,  # type: ignore[arg-type]
        leader_bot_id=leader_id,
        coordinator_bot_id=leader_id,
        max_bot_turns=room.max_bot_turns,
        workflow_max_turns=room.workflow_max_turns,
        default_workflow_id=default_workflow_id,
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
    room_ids = [r.id for r in rooms]
    parts_map = await _load_room_participants(db, room_ids=room_ids, user_id=user.id)
    default_wf_map = await get_default_workflow_map(db, room_ids=room_ids, user_id=user.id)
    return [
        _to_room_out(
            r,
            parts_map.get(r.id, []),
            default_workflow_id=default_wf_map.get(r.id),
        )
        for r in rooms
    ]


async def get_room(db: AsyncSession, *, room_id: uuid.UUID, user: User) -> RoomOut:
    room = await get_owned_room(db, room_id=room_id, user=user)
    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    default_wf_map = await get_default_workflow_map(db, room_ids=[room.id], user_id=user.id)
    return _to_room_out(
        room,
        parts_map.get(room.id, []),
        default_workflow_id=default_wf_map.get(room.id),
    )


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

    # §17.3: leader_bot_id (alias of coordinator_bot_id); default to first participant.
    requested_leader = (
        payload.leader_bot_id if payload.leader_bot_id is not None else payload.coordinator_bot_id
    )
    if requested_leader is not None:
        if requested_leader not in found_bots:
            raise AppError(
                422,
                "leader_bot_id must be one of the room's participants.",
                "invalid_coordinator",
            )
        leader_id = requested_leader
    else:
        leader_id = unique_bot_ids[0]

    now = utcnow()
    room = Conversation(
        id=uuid.uuid4(),
        user_id=user.id,
        bot_id=None,
        title=payload.title.strip(),
        kind="room",
        room_instructions=payload.room_instructions,
        # §17.3: always store 'leader' even if legacy client sent round_robin/coordinator.
        routing_mode="leader",
        coordinator_bot_id=leader_id,
        max_bot_turns=payload.max_bot_turns,
        workflow_max_turns=payload.workflow_max_turns,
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
    return _to_room_out(room, parts_map.get(room.id, []), default_workflow_id=None)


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
    if "workflow_max_turns" in fields and payload.workflow_max_turns is not None:
        room.workflow_max_turns = payload.workflow_max_turns
    if "is_archived" in fields and payload.is_archived is not None:
        room.is_archived = payload.is_archived

    # §17.3: routing_mode always stored as 'leader'.
    if "routing_mode" in fields:
        room.routing_mode = "leader"

    leader_specified = "leader_bot_id" in fields or "coordinator_bot_id" in fields
    if leader_specified:
        new_leader = (
            payload.leader_bot_id
            if ("leader_bot_id" in fields and payload.leader_bot_id is not None)
            else payload.coordinator_bot_id
        )
        if new_leader is None or new_leader not in participant_ids:
            raise AppError(
                422,
                "leader_bot_id must be a current participant of the room.",
                "invalid_coordinator",
            )
        room.coordinator_bot_id = new_leader

    room.updated_at = utcnow()
    await db.commit()
    await db.refresh(room)
    default_wf_map = await get_default_workflow_map(db, room_ids=[room.id], user_id=user.id)
    return _to_room_out(room, current_parts, default_workflow_id=default_wf_map.get(room.id))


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
    if room.coordinator_bot_id is None:
        room.coordinator_bot_id = bot_id
    room.updated_at = utcnow()
    await db.commit()
    await db.refresh(room)
    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    default_wf_map = await get_default_workflow_map(db, room_ids=[room.id], user_id=user.id)
    return _to_room_out(
        room,
        parts_map.get(room.id, []),
        default_workflow_id=default_wf_map.get(room.id),
    )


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
    if len(existing) <= MIN_ROOM_PARTICIPANTS:
        raise AppError(
            422,
            f"A group room must have at least {MIN_ROOM_PARTICIPANTS} participants.",
            "min_participants_required",
        )

    await db.execute(delete(ConversationParticipant).where(ConversationParticipant.id == target.id))
    remaining = [p for p in existing if p.id != target.id]
    if room.coordinator_bot_id == bot_id:
        room.coordinator_bot_id = remaining[0].bot_id if remaining else None

    room.updated_at = utcnow()
    await db.commit()
    await db.refresh(room)
    parts_map = await _load_room_participants(db, room_ids=[room.id], user_id=user.id)
    default_wf_map = await get_default_workflow_map(db, room_ids=[room.id], user_id=user.id)
    return _to_room_out(
        room,
        parts_map.get(room.id, []),
        default_workflow_id=default_wf_map.get(room.id),
    )


async def list_room_messages(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    user: User,
    after_seq: int | None = None,
    limit: int = 100,
) -> list[MessageOut]:
    await get_owned_room(db, room_id=room_id, user=user)
    stmt = select(Message).where(
        Message.conversation_id == room_id,
        Message.user_id == user.id,
    )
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
            team_role=m.team_role,  # type: ignore[arg-type]
            workflow_id=m.workflow_id,
            workflow_step_index=m.workflow_step_index,
            workflow_step_title=m.workflow_step_title,
            files=files_by_msg.get(m.id, []),
            created_at=m.created_at,
            updated_at=m.updated_at,
        )
        for m in messages
    ]


# ---- Leader Tools & Prompts (§17.3) -----------------------------------------


@dataclass
class _LeaderPlan:
    workflow_id: uuid.UUID | None = None
    start_step: int = 0
    assignments: list[tuple[uuid.UUID, str]] = field(default_factory=list)
    skipped_workflow: bool = False


@dataclass
class _TurnOutcome:
    message_id: uuid.UUID | None
    bot_id: uuid.UUID
    bot_name: str
    content: str
    status: str  # complete | stopped | error
    error: str | None = None


def _build_leader_tools(
    *,
    plan: _LeaderPlan,
    participants: list[RoomParticipantOut],
    workflows: list[Workflow],
    include_assign_and_skip: bool = True,
    room_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    fallback_workflow_id: uuid.UUID | None = None,
) -> list[ToolSpec]:
    wf_by_id = {w.id: w for w in workflows}
    default_wf = next((w for w in workflows if w.is_default), None)

    async def _current_state() -> tuple[
        dict[uuid.UUID, Workflow], Workflow | None, list[RoomParticipantOut]
    ]:
        """Resolve against current DB state so same-turn management writes are visible."""
        if room_id is None or user_id is None:
            return wf_by_id, default_wf, participants
        factory = get_session_factory()
        async with factory() as db:
            fresh = list(
                (
                    await db.execute(
                        select(Workflow)
                        .where(Workflow.room_id == room_id, Workflow.user_id == user_id)
                        .order_by(Workflow.is_default.desc(), Workflow.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            parts_map = await _load_room_participants(db, room_ids=[room_id], user_id=user_id)
            fresh_parts = parts_map.get(room_id, participants)
            for w in fresh:
                db.expunge(w)
        by_id = {w.id: w for w in fresh}
        dflt = next((w for w in fresh if w.is_default), None)
        return by_id, dflt, fresh_parts

    async def _handle_run_workflow(_ctx: ToolContext, args: dict[str, Any]) -> ToolExecutionOutput:
        cur_wf_by_id, cur_default_wf, _cur_parts = await _current_state()
        if fallback_workflow_id is not None and fallback_workflow_id in cur_wf_by_id:
            # Resume: an omitted workflow means the workflow that failed, not the default.
            cur_default_wf = cur_wf_by_id[fallback_workflow_id]
        raw_wf = args.get("workflow")
        target_wf: Workflow | None = None
        if raw_wf is None or (isinstance(raw_wf, str) and not raw_wf.strip()):
            target_wf = cur_default_wf
            if target_wf is None:
                return ToolExecutionOutput(
                    status="error",
                    output={"code": "not_found"},
                    error="No default workflow is configured for this group; specify a workflow.",
                )
        else:
            ref = str(raw_wf).strip()
            try:
                uid = uuid.UUID(ref)
                target_wf = cur_wf_by_id.get(uid)
            except ValueError:
                matches = [w for w in cur_wf_by_id.values() if w.name.lower() == ref.lower()]
                if len(matches) == 1:
                    target_wf = matches[0]
                elif len(matches) > 1:
                    return ToolExecutionOutput(
                        status="error",
                        output={
                            "code": "ambiguous_name",
                            "candidates": [{"id": str(w.id), "name": w.name} for w in matches],
                        },
                        error=f"Multiple workflows match '{ref}'. Specify a workflow UUID.",
                    )
            if target_wf is None:
                return ToolExecutionOutput(
                    status="error",
                    output={"code": "not_found"},
                    error=f"Workflow '{ref}' not found in this group.",
                )

        raw_start = args.get("start_step", 0)
        try:
            start_step = int(raw_start)
        except (TypeError, ValueError):
            return ToolExecutionOutput(
                status="error",
                output={"code": "invalid_argument"},
                error="start_step must be a 0-based integer.",
            )
        steps = list(target_wf.steps or [])
        if start_step < 0 or start_step >= len(steps):
            return ToolExecutionOutput(
                status="error",
                output={"code": "invalid_argument"},
                error=f"start_step must be between 0 and {max(0, len(steps) - 1)}.",
            )

        plan.workflow_id = target_wf.id
        plan.start_step = start_step
        return ToolExecutionOutput(
            status="done",
            output={
                "scheduled": True,
                "workflow_id": str(target_wf.id),
                "workflow_name": target_wf.name,
                "start_step": start_step,
                "total_steps": len(steps),
            },
        )

    async def _handle_assign_to_member(
        _ctx: ToolContext, args: dict[str, Any]
    ) -> ToolExecutionOutput:
        raw_bot = str(args.get("bot") or "").strip()
        task = str(args.get("task") or "").strip()
        if not raw_bot or not task:
            return ToolExecutionOutput(
                status="error",
                output={"code": "invalid_argument"},
                error="Both 'bot' and 'task' are required.",
            )
        _w, _d, cur_parts = await _current_state()
        cur_part_by_id = {p.bot_id: p for p in cur_parts}
        target: RoomParticipantOut | None = None
        try:
            uid = uuid.UUID(raw_bot)
            target = cur_part_by_id.get(uid)
        except ValueError:
            matches = [p for p in cur_parts if p.name.lower() == raw_bot.lower()]
            if len(matches) == 1:
                target = matches[0]
            elif len(matches) > 1:
                return ToolExecutionOutput(
                    status="error",
                    output={
                        "code": "ambiguous_name",
                        "candidates": [{"id": str(p.bot_id), "name": p.name} for p in matches],
                    },
                    error=f"Multiple members match '{raw_bot}'. Specify a bot UUID.",
                )
        if target is None:
            return ToolExecutionOutput(
                status="error",
                output={"code": "not_found"},
                error=f"Member '{raw_bot}' is not in this group.",
            )
        plan.assignments.append((target.bot_id, task))
        return ToolExecutionOutput(
            status="done",
            output={
                "scheduled": True,
                "bot_id": str(target.bot_id),
                "bot_name": target.name,
                "task": task,
            },
        )

    async def _handle_skip_workflow(
        _ctx: ToolContext, _args: dict[str, Any]
    ) -> ToolExecutionOutput:
        plan.skipped_workflow = True
        return ToolExecutionOutput(status="done", output={"skipped_workflow": True})

    specs: list[ToolSpec] = [
        ToolSpec(
            name="run_workflow",
            description=(
                "Schedule one of this group's workflows to run in phase 2. "
                "start_step is 0-based (default 0)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "workflow": {
                        "type": "string",
                        "description": (
                            "Workflow UUID or exact name (defaults to group's default workflow)."
                        ),
                    },
                    "start_step": {
                        "type": "integer",
                        "minimum": 0,
                        "description": "0-based step index to start from (default 0).",
                    },
                },
                "additionalProperties": False,
            },
            risk="read",
            category="leader",
            handler=_handle_run_workflow,
        )
    ]
    if include_assign_and_skip:
        specs.append(
            ToolSpec(
                name="assign_to_member",
                description="Schedule an ad-hoc task for a group member bot to run in phase 2.",
                parameters={
                    "type": "object",
                    "properties": {
                        "bot": {"type": "string", "description": "Member bot UUID or exact name."},
                        "task": {
                            "type": "string",
                            "description": "Task instructions for the member.",
                        },
                    },
                    "required": ["bot", "task"],
                    "additionalProperties": False,
                },
                risk="read",
                category="leader",
                handler=_handle_assign_to_member,
            )
        )
        specs.append(
            ToolSpec(
                name="skip_workflow",
                description=(
                    "Explicitly skip the group's default workflow for this request and answer "
                    "directly (or use only ad-hoc assignments)."
                ),
                parameters={"type": "object", "properties": {}, "additionalProperties": False},
                risk="read",
                category="leader",
                handler=_handle_skip_workflow,
            )
        )
    return specs


def _build_leader_plan_instructions(
    *,
    room_instructions: str | None,
    participants: list[RoomParticipantOut],
    leader: RoomParticipantOut,
    mentions: list[RoomParticipantOut],
    workflows: list[Workflow],
) -> str:
    roster_lines = [
        f"- {p.name} (id: {p.bot_id})"
        + (" [LEADER]" if p.bot_id == leader.bot_id else "")
        + (f": {p.description}" if p.description else "")
        for p in participants
    ]
    parts = [
        f"You are {leader.name}, the team leader of this group.",
        "Every user message in this group comes to you first. You decide whether to answer "
        "directly or schedule team work using your leader tools (run_workflow, assign_to_member, "
        "skip_workflow). If you schedule work, keep your plan message concise; after the team "
        "finishes, you will write the final answer to the user.",
        "Team members:\n" + "\n".join(roster_lines),
    ]
    if mentions:
        mentioned_names = ", ".join(p.name for p in mentions)
        parts.append(
            f"The user @mentioned: {mentioned_names}. "
            "Involve these member(s) in handling the request."
        )
    if workflows:
        wf_lines = []
        for w in workflows:
            def_tag = " [DEFAULT]" if w.is_default else ""
            step_names = ", ".join(
                f"{idx}: {s.get('title', 'Step')} ({s.get('mode', 'sequential')})"
                for idx, s in enumerate(w.steps or [])
            )
            wf_lines.append(
                f"- {w.name}{def_tag} (id: {w.id}): {w.description or 'No description'} "
                f"| Steps: {step_names}"
            )
        parts.append("Group workflows:\n" + "\n".join(wf_lines))
    if room_instructions and room_instructions.strip():
        parts.append(f"Room instructions:\n{room_instructions.strip()}")
    return "\n\n".join(parts)


def _build_member_instructions(
    *,
    room_instructions: str | None,
    participants: list[RoomParticipantOut],
    speaker: RoomParticipantOut,
    user_content: str,
    workflow_name: str | None,
    workflow_rules: str | None,
    step_index: int | None,
    step_title: str | None,
    step_instructions: str,
    earlier_outputs: list[dict[str, str]],
) -> str:
    roster = ", ".join(p.name for p in participants)
    parts = [
        f"You are {speaker.name}, a member of a team ({roster}).",
        "Complete your assigned step thoroughly and concisely. Your output will be passed to "
        "later steps and to the team leader, who will write the final answer to the user.",
        f"User request:\n{user_content}",
    ]
    if workflow_name:
        parts.append(f"Workflow: {workflow_name}")
    if workflow_rules and workflow_rules.strip():
        parts.append(f"Workflow rules:\n{workflow_rules.strip()}")
    if step_title is not None and step_index is not None:
        parts.append(f"Current step (index {step_index}): {step_title}")
    if step_instructions.strip():
        parts.append(f"Your task instructions:\n{step_instructions.strip()}")
    if earlier_outputs:
        out_lines = [f"[{o['label']}] {o['bot_name']}:\n{o['content']}" for o in earlier_outputs]
        parts.append("Earlier team outputs:\n" + "\n\n".join(out_lines))
    if room_instructions and room_instructions.strip():
        parts.append(f"Room instructions:\n{room_instructions.strip()}")
    return "\n\n".join(parts)


def _build_final_answer_instructions(
    *,
    room_instructions: str | None,
    participants: list[RoomParticipantOut],
    leader: RoomParticipantOut,
    user_content: str,
    collected_outputs: list[dict[str, str]],
    failed_step_notice: str | None = None,
    budget_exhausted: bool = False,
    allow_resume: bool = True,
) -> str:
    roster = ", ".join(p.name for p in participants)
    parts = [
        f"You are {leader.name}, the team leader ({roster}).",
        f"Original user request:\n{user_content}",
    ]
    if collected_outputs:
        out_lines = [f"[{o['label']}] {o['bot_name']}:\n{o['content']}" for o in collected_outputs]
        parts.append("Team member outputs:\n" + "\n\n".join(out_lines))
    if failed_step_notice and allow_resume:
        parts.append(
            f"FAILURE NOTICE: {failed_step_notice}\n"
            "You may call run_workflow(start_step=...) once to resume from a step, "
            "or directly write the final answer reporting the outcome to the user."
        )
    elif failed_step_notice:
        parts.append(
            f"FAILURE NOTICE: {failed_step_notice}\n"
            "The one allowed resume has already been used. Write the final answer "
            "reporting the outcome to the user."
        )
    elif budget_exhausted:
        parts.append(
            "The workflow turn budget was reached. Synthesize the work completed so far "
            "into a clear final answer for the user."
        )
    else:
        parts.append(
            "Synthesize the team's work above into a clear, complete final answer for the user."
        )
    if room_instructions and room_instructions.strip():
        parts.append(f"Room instructions:\n{room_instructions.strip()}")
    return "\n\n".join(parts)


# ---- Single Bot Turn Execution ----------------------------------------------


async def _execute_single_bot_turn(
    *,
    run: ActiveRoomRun,
    participant: RoomParticipantOut,
    turn_index: int,
    team_role: str,
    composed_instructions: str,
    user_content: str,
    attached_file_ids: list[uuid.UUID],
    workflow_id: uuid.UUID | None = None,
    workflow_step_index: int | None = None,
    workflow_step_title: str | None = None,
    extra_tools: list[ToolSpec] | None = None,
    allow_management_tools: bool = False,
    is_workflow_member: bool = False,
    history_max_seq: int | None = None,
) -> _TurnOutcome:
    factory = get_session_factory()
    wf_id_str = str(workflow_id) if workflow_id is not None else None
    team_meta: dict[str, Any] = {
        "team_role": team_role,
        "workflow_id": wf_id_str,
        "workflow_step_index": workflow_step_index,
        "workflow_step_title": workflow_step_title,
    }

    async with factory() as db:
        user = (await db.execute(select(User).where(User.id == run.user_id))).scalar_one_or_none()
        room = (
            await db.execute(
                select(Conversation).where(
                    Conversation.id == run.room_id, Conversation.user_id == run.user_id
                )
            )
        ).scalar_one_or_none()
        bot = (
            await db.execute(
                select(Bot).where(Bot.id == participant.bot_id, Bot.user_id == run.user_id)
            )
        ).scalar_one_or_none()
        if user is None or room is None or bot is None:
            return _TurnOutcome(
                message_id=None,
                bot_id=participant.bot_id,
                bot_name=participant.name,
                content="",
                status="error",
                error="Bot or room no longer exists.",
            )

        provider, model_id, resolve_err = await _resolve_provider_and_model(
            db, user=user, bot=bot, conv=room
        )

        # Serialize seq allocation across parallel member turns so seq never collides.
        async with run.seq_lock:
            now_turn = utcnow()
            assistant_msg = Message(
                id=uuid.uuid4(),
                conversation_id=room.id,
                user_id=user.id,
                role="assistant",
                content="",
                status="pending",
                tool_calls=[],
                provider_id=provider.id if provider else None,
                model_id=model_id,
                seq=await _next_seq(db, room.id),
                sender_bot_id=bot.id,
                sender_bot_name=bot.name,
                team_role=team_role,
                workflow_id=workflow_id,
                workflow_step_index=workflow_step_index,
                workflow_step_title=workflow_step_title,
                created_at=now_turn,
                updated_at=now_turn,
            )
            db.add(assistant_msg)
            await db.commit()
            await db.refresh(assistant_msg)

        run.emit(
            "turn_start",
            {
                "room_id": str(run.room_id),
                "bot_id": str(bot.id),
                "bot_name": bot.name,
                "avatar_icon": bot.avatar_icon,
                "turn_index": turn_index + 1,
                "max_turns": run.max_turns,
                **team_meta,
            },
        )

        if resolve_err or provider is None or not model_id:
            err_msg = (
                resolve_err or f"No enabled LLM provider/model configured for bot '{bot.name}'."
            )
            assistant_msg.status = "error"
            assistant_msg.error = err_msg
            assistant_msg.updated_at = utcnow()
            await db.commit()
            run.emit(
                "message_start",
                {
                    "message_id": str(assistant_msg.id),
                    "user_message_id": str(run.user_message_id),
                    "conversation_id": str(room.id),
                    "bot_id": str(bot.id),
                    "bot_name": bot.name,
                    "provider_id": None,
                    "model_id": None,
                    "created_at": assistant_msg.created_at.isoformat(),
                    **team_meta,
                },
            )
            run.emit(
                "error",
                {
                    "message_id": str(assistant_msg.id),
                    "bot_id": str(bot.id),
                    "bot_name": bot.name,
                    "code": "no_provider_configured",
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
                    **team_meta,
                },
            )
            return _TurnOutcome(
                message_id=assistant_msg.id,
                bot_id=bot.id,
                bot_name=bot.name,
                content="",
                status="error",
                error=err_msg,
            )

        try:
            adapter = await create_adapter_for_provider(
                db, provider=provider, user=user, settings=run.settings
            )
        except DecryptionError:
            err_msg = "Stored provider credentials could not be decrypted."
            assistant_msg.status = "error"
            assistant_msg.error = err_msg
            assistant_msg.updated_at = utcnow()
            await db.commit()
            run.emit(
                "message_start",
                {
                    "message_id": str(assistant_msg.id),
                    "user_message_id": str(run.user_message_id),
                    "conversation_id": str(room.id),
                    "bot_id": str(bot.id),
                    "bot_name": bot.name,
                    "provider_id": str(provider.id),
                    "model_id": model_id,
                    "created_at": assistant_msg.created_at.isoformat(),
                    **team_meta,
                },
            )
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
                    **team_meta,
                },
            )
            return _TurnOutcome(
                message_id=assistant_msg.id,
                bot_id=bot.id,
                bot_name=bot.name,
                content="",
                status="error",
                error=err_msg,
            )

        hist_filters = [
            Message.conversation_id == room.id,
            Message.user_id == user.id,
            Message.seq < assistant_msg.seq,
        ]
        if history_max_seq is not None:
            # Parallel siblings share the history as it was before the step started.
            hist_filters.append(Message.seq <= history_max_seq)
        hist_res = await db.execute(
            select(Message).where(*hist_filters).order_by(Message.seq.asc())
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
            settings=run.settings,
            room_instructions=composed_instructions,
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

        # §17.2 & §17.6 #14: management tools only for default bot in leader_plan turn.
        if allow_management_tools and bot.is_default:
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

        if extra_tools:
            enabled_tool_specs = [*enabled_tool_specs, *extra_tools]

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
                chat_messages.insert(insert_idx, ChatMessage(role="system", content=mem_ctx))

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
        extra_event_fields={
            "bot_id": str(bot_id_val),
            "bot_name": bot_name_val,
            **team_meta,
        },
        on_emit=run.emit,
    )
    run.register_stream(bot_stream)

    if is_workflow_member or not allow_management_tools:
        turn_extra: dict[str, Any] = {
            "is_workflow_member": is_workflow_member,
            "disallow_management_tools": not allow_management_tools,
        }
    else:
        # Share the per-user-message creation counter (§17.6 #13).
        turn_extra = run.shared_tool_extra

    try:
        await _run_streaming_task(
            stream=bot_stream,
            adapter=adapter,
            chat_request=chat_request,
            settings=run.settings,
            bot_id=bot_id_val,
            bot_name=bot_name_val,
            enabled_tool_specs=enabled_tool_specs,
            execution_policy=bot_policy,
            manage_registry=False,
            extra_tool_context=turn_extra,
        )
    finally:
        run.unregister_stream(bot_stream)

    return _TurnOutcome(
        message_id=assistant_msg_id,
        bot_id=bot_id_val,
        bot_name=bot_name_val,
        content=bot_stream.accumulated_text,
        status=bot_stream.final_status,
        error=bot_stream.error_message,
    )


async def _relabel_message_team_role(
    *,
    run: ActiveRoomRun,
    message_id: uuid.UUID,
    new_role: str,
) -> None:
    """Update message team_role in DB and emit team_role_update AFTER message_end (§17.6 #18)."""
    factory = get_session_factory()
    async with factory() as db:
        msg = (
            await db.execute(
                select(Message).where(Message.id == message_id, Message.user_id == run.user_id)
            )
        ).scalar_one_or_none()
        if msg is not None:
            msg.team_role = new_role
            msg.updated_at = utcnow()
            await db.commit()
    run.emit(
        "team_role_update",
        {"message_id": str(message_id), "team_role": new_role},
    )


# ---- Leader & Workflow Orchestrator (§17.3) ---------------------------------


async def _run_room_orchestrator(
    *,
    run: ActiveRoomRun,
    room_instructions: str | None,
    participants: list[RoomParticipantOut],
    leader: RoomParticipantOut,
    mentions: list[RoomParticipantOut],
    workflow_max_turns: int,
    user_content: str,
    attached_file_ids: list[uuid.UUID],
) -> None:
    watcher = asyncio.create_task(_watch_room_stop(run))
    turns_executed = 0
    turns_succeeded = 0
    turns_errored = 0
    stopped = False

    participant_by_id = {p.bot_id: p for p in participants}
    factory = get_session_factory()

    try:
        # Load room's workflows fresh at run start.
        async with factory() as db:
            workflows = list(
                (
                    await db.execute(
                        select(Workflow)
                        .where(Workflow.room_id == run.room_id, Workflow.user_id == run.user_id)
                        .order_by(Workflow.is_default.desc(), Workflow.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
        wf_by_id = {w.id: w for w in workflows}
        default_wf = next((w for w in workflows if w.is_default), None)

        if await _is_room_stopped(run):
            stopped = True
            return

        # ---- Phase 1: Leader turn (team_role=leader_plan) -------------------
        plan = _LeaderPlan()
        leader_tools = _build_leader_tools(
            plan=plan,
            participants=participants,
            workflows=workflows,
            include_assign_and_skip=True,
            room_id=run.room_id,
            user_id=run.user_id,
        )
        leader_prompt = _build_leader_plan_instructions(
            room_instructions=room_instructions,
            participants=participants,
            leader=leader,
            mentions=mentions,
            workflows=workflows,
        )

        phase1 = await _execute_single_bot_turn(
            run=run,
            participant=leader,
            turn_index=turns_executed,
            team_role="leader_plan",
            composed_instructions=leader_prompt,
            user_content=user_content,
            attached_file_ids=attached_file_ids,
            extra_tools=leader_tools,
            allow_management_tools=True,
            is_workflow_member=False,
        )
        turns_executed += 1
        if phase1.status == "stopped" or await _is_room_stopped(run):
            stopped = True
            return
        if phase1.status == "error":
            turns_errored += 1
            return
        turns_succeeded += 1

        # Refresh workflows/participants in case default-bot leader created/edited them in Phase 1.
        async with factory() as db:
            workflows = list(
                (
                    await db.execute(
                        select(Workflow)
                        .where(Workflow.room_id == run.room_id, Workflow.user_id == run.user_id)
                        .order_by(Workflow.is_default.desc(), Workflow.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            parts_map = await _load_room_participants(
                db, room_ids=[run.room_id], user_id=run.user_id
            )
            participants = parts_map.get(run.room_id, participants)
        wf_by_id = {w.id: w for w in workflows}
        default_wf = next((w for w in workflows if w.is_default), None)
        participant_by_id = {p.bot_id: p for p in participants}

        # ---- Phase 2: Default workflow fallback -----------------------------
        if (
            plan.workflow_id is None
            and not plan.assignments
            and default_wf is not None
            and not plan.skipped_workflow
        ):
            plan.workflow_id = default_wf.id
            plan.start_step = 0

        # ---- Phase 3: Direct answer shortcut --------------------------------
        if plan.workflow_id is None and not plan.assignments:
            if phase1.message_id is not None:
                await _relabel_message_team_role(
                    run=run, message_id=phase1.message_id, new_role="final_answer"
                )
            return

        # ---- Phase 4: Member work (team_role=member) ------------------------
        collected_outputs: list[dict[str, str]] = []
        member_turns_used = 0
        budget = max(1, min(50, workflow_max_turns))
        budget_exhausted = False
        failed_step_notice: str | None = None
        failed_workflow_id: uuid.UUID | None = None

        async def _execute_workflow(wf: Workflow, start_step: int) -> bool:
            """Execute workflow steps from start_step. Returns True if stopped."""
            nonlocal turns_executed, turns_succeeded, turns_errored
            nonlocal member_turns_used, budget_exhausted, failed_step_notice
            nonlocal failed_workflow_id

            steps = list(wf.steps or [])
            run.emit(
                "workflow_start",
                {
                    "workflow_id": str(wf.id),
                    "workflow_name": wf.name,
                    "total_steps": len(steps),
                },
            )

            for step_idx in range(start_step, len(steps)):
                if await _is_room_stopped(run):
                    return True

                step = steps[step_idx]
                step_title = str(step.get("title") or f"Step {step_idx + 1}")
                step_mode = str(step.get("mode") or "sequential")
                step_instructions = str(step.get("instructions") or "")
                raw_bot_ids = [str(bid) for bid in (step.get("bot_ids") or [])]

                run.emit(
                    "workflow_step_start",
                    {
                        "workflow_id": str(wf.id),
                        "step_index": step_idx,
                        "step_title": step_title,
                        "mode": step_mode,
                        "bot_ids": raw_bot_ids,
                    },
                )

                valid_members: list[RoomParticipantOut] = []
                for bid_str in raw_bot_ids:
                    try:
                        bid = uuid.UUID(bid_str)
                    except ValueError:
                        bid = None
                    member = participant_by_id.get(bid) if bid is not None else None
                    if member is None:
                        run.emit(
                            "notice",
                            {
                                "message": (
                                    f"Skipped removed or non-member bot {bid_str} "
                                    f"in step '{step_title}'."
                                )
                            },
                        )
                    else:
                        valid_members.append(member)

                if not valid_members:
                    run.emit(
                        "workflow_step_end",
                        {
                            "workflow_id": str(wf.id),
                            "step_index": step_idx,
                            "status": "skipped",
                        },
                    )
                    continue

                if member_turns_used >= budget:
                    budget_exhausted = True
                    run.emit(
                        "notice",
                        {
                            "message": (
                                f"Workflow turn budget ({budget}) reached; moving to final answer."
                            )
                        },
                    )
                    run.emit(
                        "workflow_step_end",
                        {
                            "workflow_id": str(wf.id),
                            "step_index": step_idx,
                            "status": "skipped",
                        },
                    )
                    return False

                step_outcomes: list[_TurnOutcome] = []
                if step_mode == "parallel":
                    remaining_budget = budget - member_turns_used
                    if len(valid_members) > remaining_budget:
                        valid_members = valid_members[:remaining_budget]
                        budget_exhausted = True
                        run.emit(
                            "notice",
                            {
                                "message": (
                                    f"Workflow turn budget ({budget}) reached during parallel "
                                    f"step '{step_title}'; remaining members skipped."
                                )
                            },
                        )

                    # Snapshot earlier outputs so all parallel siblings get the same inputs (§17.3).
                    snapshot_outputs = list(collected_outputs)
                    async with factory() as seq_db:
                        step_start_seq = await seq_db.scalar(
                            select(func.max(Message.seq)).where(
                                Message.conversation_id == run.room_id
                            )
                        )
                    step_start_seq = int(step_start_seq or 0)
                    base_turn_idx = turns_executed
                    member_turns_used += len(valid_members)

                    coros = []
                    for offset, member in enumerate(valid_members):
                        mem_prompt = _build_member_instructions(
                            room_instructions=room_instructions,
                            participants=participants,
                            speaker=member,
                            user_content=user_content,
                            workflow_name=wf.name,
                            workflow_rules=wf.rules,
                            step_index=step_idx,
                            step_title=step_title,
                            step_instructions=step_instructions,
                            earlier_outputs=snapshot_outputs,
                        )
                        coros.append(
                            _execute_single_bot_turn(
                                run=run,
                                participant=member,
                                turn_index=base_turn_idx + offset,
                                team_role="member",
                                composed_instructions=mem_prompt,
                                user_content=user_content,
                                attached_file_ids=attached_file_ids,
                                workflow_id=wf.id,
                                workflow_step_index=step_idx,
                                workflow_step_title=step_title,
                                allow_management_tools=False,
                                is_workflow_member=True,
                                history_max_seq=step_start_seq,
                            )
                        )
                    # §17.6 #11: if one member fails, its siblings finish.
                    raw_results = await asyncio.gather(*coros, return_exceptions=True)
                    turns_executed += len(valid_members)
                    for idx_r, res_item in enumerate(raw_results):
                        if isinstance(res_item, Exception):
                            m = valid_members[idx_r]
                            step_outcomes.append(
                                _TurnOutcome(
                                    message_id=None,
                                    bot_id=m.bot_id,
                                    bot_name=m.name,
                                    content="",
                                    status="error",
                                    error=str(res_item),
                                )
                            )
                        else:
                            step_outcomes.append(res_item)
                else:
                    for member in valid_members:
                        if await _is_room_stopped(run):
                            run.emit(
                                "workflow_step_end",
                                {
                                    "workflow_id": str(wf.id),
                                    "step_index": step_idx,
                                    "status": "stopped",
                                },
                            )
                            return True
                        if member_turns_used >= budget:
                            budget_exhausted = True
                            run.emit(
                                "notice",
                                {
                                    "message": (
                                        f"Workflow turn budget ({budget}) reached; "
                                        "moving to final answer."
                                    )
                                },
                            )
                            break
                        mem_prompt = _build_member_instructions(
                            room_instructions=room_instructions,
                            participants=participants,
                            speaker=member,
                            user_content=user_content,
                            workflow_name=wf.name,
                            workflow_rules=wf.rules,
                            step_index=step_idx,
                            step_title=step_title,
                            step_instructions=step_instructions,
                            earlier_outputs=collected_outputs,
                        )
                        outcome = await _execute_single_bot_turn(
                            run=run,
                            participant=member,
                            turn_index=turns_executed,
                            team_role="member",
                            composed_instructions=mem_prompt,
                            user_content=user_content,
                            attached_file_ids=attached_file_ids,
                            workflow_id=wf.id,
                            workflow_step_index=step_idx,
                            workflow_step_title=step_title,
                            allow_management_tools=False,
                            is_workflow_member=True,
                        )
                        turns_executed += 1
                        member_turns_used += 1
                        step_outcomes.append(outcome)
                        if outcome.status == "complete":
                            collected_outputs.append(
                                {
                                    "label": f"Step {step_idx + 1}: {step_title}",
                                    "bot_name": outcome.bot_name,
                                    "content": outcome.content,
                                }
                            )
                        elif outcome.status == "stopped" or await _is_room_stopped(run):
                            run.emit(
                                "workflow_step_end",
                                {
                                    "workflow_id": str(wf.id),
                                    "step_index": step_idx,
                                    "status": "stopped",
                                },
                            )
                            return True
                        elif outcome.status == "error":
                            break

                # Tally parallel outcomes into collected_outputs.
                if step_mode == "parallel":
                    for o in step_outcomes:
                        if o.status == "complete":
                            collected_outputs.append(
                                {
                                    "label": f"Step {step_idx + 1}: {step_title}",
                                    "bot_name": o.bot_name,
                                    "content": o.content,
                                }
                            )

                any_stopped = any(
                    o.status == "stopped" for o in step_outcomes
                ) or await _is_room_stopped(run)
                failed_outcomes = [o for o in step_outcomes if o.status == "error"]
                for o in step_outcomes:
                    if o.status == "complete":
                        turns_succeeded += 1
                    elif o.status == "error":
                        turns_errored += 1

                if any_stopped:
                    run.emit(
                        "workflow_step_end",
                        {
                            "workflow_id": str(wf.id),
                            "step_index": step_idx,
                            "status": "stopped",
                        },
                    )
                    return True

                if failed_outcomes:
                    failed_workflow_id = wf.id
                    first_fail = failed_outcomes[0]
                    failed_step_notice = (
                        f"Workflow '{wf.name}' failed at step {step_idx} ('{step_title}') "
                        f"for {first_fail.bot_name}: {first_fail.error or 'step failed'}."
                    )
                    run.emit(
                        "workflow_step_end",
                        {
                            "workflow_id": str(wf.id),
                            "step_index": step_idx,
                            "status": "failed",
                        },
                    )
                    return False

                run.emit(
                    "workflow_step_end",
                    {
                        "workflow_id": str(wf.id),
                        "step_index": step_idx,
                        "status": "completed",
                    },
                )
                if budget_exhausted:
                    return False

            return False

        # Run scheduled workflow (if any).
        if plan.workflow_id is not None and plan.workflow_id in wf_by_id:
            if await _execute_workflow(wf_by_id[plan.workflow_id], plan.start_step):
                stopped = True
                return

        # Run ad-hoc member assignments (if not stopped, not failed, and budget remains).
        if plan.assignments and failed_step_notice is None and not budget_exhausted:
            for bot_id, task_text in plan.assignments:
                if await _is_room_stopped(run):
                    stopped = True
                    return
                if member_turns_used >= budget:
                    budget_exhausted = True
                    run.emit(
                        "notice",
                        {
                            "message": (
                                f"Workflow turn budget ({budget}) reached; moving to final answer."
                            )
                        },
                    )
                    break
                member = participant_by_id.get(bot_id)
                if member is None:
                    run.emit(
                        "notice",
                        {"message": f"Skipped removed member {bot_id} for ad-hoc task."},
                    )
                    continue
                mem_prompt = _build_member_instructions(
                    room_instructions=room_instructions,
                    participants=participants,
                    speaker=member,
                    user_content=user_content,
                    workflow_name=None,
                    workflow_rules=None,
                    step_index=None,
                    step_title=None,
                    step_instructions=task_text,
                    earlier_outputs=collected_outputs,
                )
                outcome = await _execute_single_bot_turn(
                    run=run,
                    participant=member,
                    turn_index=turns_executed,
                    team_role="member",
                    composed_instructions=mem_prompt,
                    user_content=user_content,
                    attached_file_ids=attached_file_ids,
                    allow_management_tools=False,
                    is_workflow_member=True,
                )
                turns_executed += 1
                member_turns_used += 1
                if outcome.status == "stopped" or await _is_room_stopped(run):
                    stopped = True
                    return
                if outcome.status == "error":
                    turns_errored += 1
                    failed_step_notice = (
                        f"Assigned task for {member.name} failed: {outcome.error or 'task failed'}."
                    )
                    break
                turns_succeeded += 1
                collected_outputs.append(
                    {
                        "label": "Assigned task",
                        "bot_name": outcome.bot_name,
                        "content": outcome.content,
                    }
                )

        if await _is_room_stopped(run):
            stopped = True
            return

        # ---- Phase 5: Final answer (or single resume after failure) ---------
        if failed_step_notice is not None and workflows:
            resume_plan = _LeaderPlan()
            resume_tools = _build_leader_tools(
                plan=resume_plan,
                participants=participants,
                workflows=workflows,
                include_assign_and_skip=False,
                room_id=run.room_id,
                user_id=run.user_id,
                fallback_workflow_id=failed_workflow_id,
            )
            closing_prompt = _build_final_answer_instructions(
                room_instructions=room_instructions,
                participants=participants,
                leader=leader,
                user_content=user_content,
                collected_outputs=collected_outputs,
                failed_step_notice=failed_step_notice,
                budget_exhausted=budget_exhausted,
            )
            closing = await _execute_single_bot_turn(
                run=run,
                participant=leader,
                turn_index=turns_executed,
                team_role="leader_plan",
                composed_instructions=closing_prompt,
                user_content=user_content,
                attached_file_ids=attached_file_ids,
                extra_tools=resume_tools,
                # §17.6 #14: management tools only in Phase 1 leader_plan.
                allow_management_tools=False,
                is_workflow_member=False,
            )
            turns_executed += 1
            if closing.status == "stopped" or await _is_room_stopped(run):
                stopped = True
                return
            if closing.status == "error":
                turns_errored += 1
                return
            turns_succeeded += 1

            if resume_plan.workflow_id is not None and resume_plan.workflow_id in wf_by_id:
                failed_step_notice = None
                if await _execute_workflow(
                    wf_by_id[resume_plan.workflow_id], resume_plan.start_step
                ):
                    stopped = True
                    return
                if await _is_room_stopped(run):
                    stopped = True
                    return
                # Now produce the final answer with no resume tools. The single resume is
                # used up, so the prompt must not offer another run_workflow call.
                final_prompt = _build_final_answer_instructions(
                    room_instructions=room_instructions,
                    participants=participants,
                    leader=leader,
                    user_content=user_content,
                    collected_outputs=collected_outputs,
                    failed_step_notice=failed_step_notice,
                    budget_exhausted=budget_exhausted,
                    allow_resume=False,
                )
                final_turn = await _execute_single_bot_turn(
                    run=run,
                    participant=leader,
                    turn_index=turns_executed,
                    team_role="final_answer",
                    composed_instructions=final_prompt,
                    user_content=user_content,
                    attached_file_ids=attached_file_ids,
                    allow_management_tools=False,
                    is_workflow_member=False,
                )
                turns_executed += 1
                if final_turn.status == "stopped" or await _is_room_stopped(run):
                    stopped = True
                elif final_turn.status == "error":
                    turns_errored += 1
                else:
                    turns_succeeded += 1
            else:
                # Leader chose not to resume; relabel closing turn as final_answer (§17.6 #18).
                if closing.message_id is not None:
                    await _relabel_message_team_role(
                        run=run, message_id=closing.message_id, new_role="final_answer"
                    )
        else:
            final_prompt = _build_final_answer_instructions(
                room_instructions=room_instructions,
                participants=participants,
                leader=leader,
                user_content=user_content,
                collected_outputs=collected_outputs,
                failed_step_notice=failed_step_notice,
                budget_exhausted=budget_exhausted,
            )
            final_turn = await _execute_single_bot_turn(
                run=run,
                participant=leader,
                turn_index=turns_executed,
                team_role="final_answer",
                composed_instructions=final_prompt,
                user_content=user_content,
                attached_file_ids=attached_file_ids,
                allow_management_tools=False,
                is_workflow_member=False,
            )
            turns_executed += 1
            if final_turn.status == "stopped" or await _is_room_stopped(run):
                stopped = True
            elif final_turn.status == "error":
                turns_errored += 1
            else:
                turns_succeeded += 1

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
        run.active_bot_streams.clear()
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
    """Persist user message, validate invariants, clear prior Stop, start leader-routed room SSE."""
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
            raise AppError(404, "One or more attached files were not found.", "file_not_found")
        for fid in unique_ids:
            f = found[fid]
            if f.message_id is not None:
                raise AppError(409, "File is already attached to a message.", "file_in_use")
            attached_files.append(f)

    now = utcnow()
    safe_content = strip_null_bytes(content)
    user_msg = Message(
        id=uuid.uuid4(),
        conversation_id=room.id,
        user_id=user.id,
        role="user",
        content=safe_content,
        status="complete",
        tool_calls=[],
        seq=await _next_seq(db, room.id),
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

    # Clear stale room:stop:{room_id} and prior event log at start of every new run.
    try:
        redis = await get_redis_client(settings)
        await redis.delete(room_stop_redis_key(room.id))
        await redis.delete(room_events_redis_key(room.id))
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis room key reset skipped: %s", type(exc).__name__)

    # §17.3: every user message goes to the leader; @mentions do not change routing.
    leader = next(
        (p for p in participants if p.bot_id == room.coordinator_bot_id),
        participants[0],
    )
    mentions = parse_bot_mentions(safe_content, participants, exclude_bot_id=leader.bot_id)

    run = ActiveRoomRun(
        room_id=room.id,
        run_id=uuid.uuid4(),
        user_id=user.id,
        max_turns=room.workflow_max_turns,
        settings=settings,
        user_message_id=user_msg.id,
    )
    replay, queue = run.subscribe(after_seq=0)
    _active_rooms[room.id] = run
    run.task = asyncio.create_task(
        _run_room_orchestrator(
            run=run,
            room_instructions=room.room_instructions,
            participants=participants,
            leader=leader,
            mentions=mentions,
            workflow_max_turns=room.workflow_max_turns,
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
    """Set Redis room stop flag and cancel all active bot streams + remaining steps (§17.3)."""
    room = await get_owned_room(db, room_id=room_id, user=user)
    active = get_active_room_run(room.id)
    active_message_id: uuid.UUID | None = None

    try:
        redis = await get_redis_client(settings)
        await redis.set(room_stop_redis_key(room.id), "1", ex=ROOM_STOP_TTL_SECONDS)
        await redis.publish(room_stop_redis_key(room.id), "stop")
        if active is not None:
            await redis.set(room_run_stop_redis_key(active.run_id), "1", ex=ROOM_STOP_TTL_SECONDS)
            for s in list(active.active_bot_streams):
                if active_message_id is None:
                    active_message_id = s.message_id
                await redis.set(cancel_redis_key(s.message_id), "1", ex=ROOM_STOP_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis room stop publish skipped: %s", type(exc).__name__)

    if active is not None:
        if active_message_id is None and active.active_bot_streams:
            active_message_id = active.active_bot_streams[0].message_id
        active.cancel_all_streams()

    return active_message_id


async def attach_room_stream(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    user: User,
    after_seq: int | None,
    settings: Settings,
):
    """Reconnect to a live room run or replay persisted events from Redis/DB."""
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

    replay_room = (
        await db.execute(select(Conversation).where(Conversation.id == room_id))
    ).scalar_one_or_none()
    replay_max_turns = replay_room.workflow_max_turns if replay_room is not None else 20
    sender_ids = {m.sender_bot_id for m in msgs if m.sender_bot_id is not None}
    avatar_by_bot: dict[uuid.UUID, str | None] = {}
    if sender_ids:
        for bid, avatar in (
            await db.execute(select(Bot.id, Bot.avatar_icon).where(Bot.id.in_(sender_ids)))
        ).all():
            avatar_by_bot[bid] = avatar
    turn_no_by_msg: dict[uuid.UUID, int] = {}
    counters: dict[str | None, int] = {}
    for m in msgs:
        trig = _triggering_user_message_id(m.seq)
        counters[trig] = counters.get(trig, 0) + 1
        turn_no_by_msg[m.id] = counters[trig]

    async def _replay_db():
        seq_i = cursor
        for msg in msgs:
            bot_id_str = str(msg.sender_bot_id) if msg.sender_bot_id else None
            bot_name_val = msg.sender_bot_name
            seq_i += 1
            yield format_sse_event(
                "turn_start",
                {
                    "room_id": str(room_id),
                    "bot_id": bot_id_str,
                    "bot_name": bot_name_val,
                    "avatar_icon": avatar_by_bot.get(msg.sender_bot_id)
                    if msg.sender_bot_id
                    else None,
                    "turn_index": turn_no_by_msg[msg.id],
                    "max_turns": replay_max_turns,
                    "team_role": msg.team_role,
                    "workflow_id": str(msg.workflow_id) if msg.workflow_id else None,
                    "workflow_step_index": msg.workflow_step_index,
                    "workflow_step_title": msg.workflow_step_title,
                },
                event_id=seq_i,
            )
            team_meta = {
                "team_role": msg.team_role,
                "workflow_id": str(msg.workflow_id) if msg.workflow_id else None,
                "workflow_step_index": msg.workflow_step_index,
                "workflow_step_title": msg.workflow_step_title,
            }

            seq_i += 1
            yield format_sse_event(
                "message_start",
                {
                    "message_id": str(msg.id),
                    "user_message_id": _triggering_user_message_id(msg.seq),
                    "conversation_id": str(room_id),
                    "bot_id": bot_id_str,
                    "bot_name": bot_name_val,
                    "provider_id": str(msg.provider_id) if msg.provider_id else None,
                    "model_id": msg.model_id,
                    "created_at": msg.created_at.isoformat(),
                    **team_meta,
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
                    **team_meta,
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
