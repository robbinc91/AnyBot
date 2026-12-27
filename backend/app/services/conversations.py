"""Conversation and message history queries with literal-safe search and embedded files."""

import uuid
from collections import defaultdict

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import Conversation, FileRecord, Message, User
from app.schemas.conversations import (
    ConversationCreateRequest,
    ConversationUpdateRequest,
    MessageOut,
)
from app.schemas.files import FileOut
from app.services.bots import get_owned_bot
from app.services.providers import get_visible_provider


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def get_owned_conversation(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: User,
) -> Conversation:
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.id,
        )
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        raise AppError(404, "Conversation not found.", "not_found")
    return conv


async def list_conversations(
    db: AsyncSession,
    *,
    user: User,
    bot_id: uuid.UUID | None = None,
    q: str | None = None,
    archived: bool | None = None,
    kind: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Conversation]:
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    if kind is not None:
        stmt = stmt.where(Conversation.kind == kind)
    else:
        stmt = stmt.where(Conversation.kind.notin_(("room", "delegation")))

    if bot_id is not None:
        stmt = stmt.where(Conversation.bot_id == bot_id)

    # Default list hides archived conversations unless explicitly requested with archived=true.
    if archived is None:
        stmt = stmt.where(Conversation.is_archived.is_(False))
    else:
        stmt = stmt.where(Conversation.is_archived.is_(archived))

    if q and q.strip():
        pattern = f"%{_escape_like(q.strip().lower())}%"
        matching_message = exists(
            select(Message.id).where(
                Message.conversation_id == Conversation.id,
                Message.user_id == user.id,
                func.lower(Message.content).like(pattern, escape="\\"),
            )
        )
        stmt = stmt.where(
            or_(
                func.lower(Conversation.title).like(pattern, escape="\\"),
                matching_message,
            )
        )

    stmt = (
        stmt.order_by(
            func.coalesce(Conversation.last_message_at, Conversation.updated_at).desc(),
            Conversation.created_at.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def create_conversation(
    db: AsyncSession,
    *,
    payload: ConversationCreateRequest,
    user: User,
) -> Conversation:
    bot = await get_owned_bot(db, bot_id=payload.bot_id, user=user)
    now = utcnow()
    conv = Conversation(
        id=uuid.uuid4(),
        user_id=user.id,
        bot_id=bot.id,
        title=payload.title.strip() or "New conversation",
        is_archived=False,
        kind="chat",
        created_at=now,
        updated_at=now,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv


async def update_conversation(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    payload: ConversationUpdateRequest,
    user: User,
) -> Conversation:
    conv = await get_owned_conversation(db, conversation_id=conversation_id, user=user)
    fields = payload.model_fields_set

    if "title" in fields and payload.title is not None:
        conv.title = payload.title.strip()
    if "is_archived" in fields and payload.is_archived is not None:
        conv.is_archived = payload.is_archived
    if "provider_id_override" in fields:
        if payload.provider_id_override is not None:
            await get_visible_provider(db, provider_id=payload.provider_id_override, user=user)
        conv.provider_id_override = payload.provider_id_override
    if "model_id_override" in fields:
        conv.model_id_override = (
            payload.model_id_override.strip() if payload.model_id_override else None
        )

    conv.updated_at = utcnow()
    await db.commit()
    await db.refresh(conv)
    return conv


async def delete_conversation(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: User,
) -> None:
    conv = await get_owned_conversation(db, conversation_id=conversation_id, user=user)
    await db.delete(conv)
    await db.commit()


async def list_messages(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: User,
    after_seq: int | None = None,
    limit: int = 100,
) -> list[MessageOut]:
    await get_owned_conversation(db, conversation_id=conversation_id, user=user)

    stmt = select(Message).where(
        Message.conversation_id == conversation_id,
        Message.user_id == user.id,
    )
    if after_seq is not None:
        stmt = stmt.where(Message.seq > after_seq)
    stmt = stmt.order_by(Message.seq.asc()).limit(limit)

    result = await db.execute(stmt)
    messages = list(result.scalars().all())
    if not messages:
        return []

    msg_ids = [m.id for m in messages]
    files_res = await db.execute(
        select(FileRecord)
        .where(
            FileRecord.message_id.in_(msg_ids),
            FileRecord.user_id == user.id,
        )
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
