"""Conversation, message history, SSE streaming, cancellation, and reconnect endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.schemas.conversations import (
    ConversationCreateRequest,
    ConversationOut,
    ConversationUpdateRequest,
    DelegationOut,
    MessageOut,
    SendMessageRequest,
    StopGenerationOut,
)
from app.services.chat import attach_conversation_stream, start_chat_stream, stop_generation
from app.services.conversations import (
    create_conversation,
    delete_conversation,
    get_owned_conversation,
    list_conversations,
    list_messages,
    update_conversation,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


@router.get("", response_model=list[ConversationOut])
async def list_conversations_endpoint(
    bot_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    q: str | None = Query(default=None, max_length=200),
    archived: bool | None = Query(default=None),
    kind: str | None = Query(default=None, max_length=24),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[ConversationOut]:
    convs = await list_conversations(
        db,
        user=current_user,
        bot_id=bot_id,
        q=q,
        archived=archived,
        kind=kind,
        limit=limit,
        offset=offset,
    )
    return [ConversationOut.model_validate(c) for c in convs]


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation_endpoint(
    payload: ConversationCreateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> ConversationOut:
    conv = await create_conversation(db, payload=payload, user=current_user)
    return ConversationOut.model_validate(conv)


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation_endpoint(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> ConversationOut:
    conv = await get_owned_conversation(db, conversation_id=conversation_id, user=current_user)
    return ConversationOut.model_validate(conv)


@router.patch("/{conversation_id}", response_model=ConversationOut)
async def update_conversation_endpoint(
    conversation_id: uuid.UUID,
    payload: ConversationUpdateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> ConversationOut:
    conv = await update_conversation(
        db, conversation_id=conversation_id, payload=payload, user=current_user
    )
    return ConversationOut.model_validate(conv)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation_endpoint(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    await delete_conversation(db, conversation_id=conversation_id, user=current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def list_messages_endpoint(
    conversation_id: uuid.UUID,
    after_seq: int | None = Query(default=None, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[MessageOut]:
    return await list_messages(
        db,
        conversation_id=conversation_id,
        user=current_user,
        after_seq=after_seq,
        limit=limit,
    )


@router.post(
    "/{conversation_id}/messages",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def send_message_endpoint(
    conversation_id: uuid.UUID,
    payload: SendMessageRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> StreamingResponse:
    event_stream = await start_chat_stream(
        db,
        conversation_id=conversation_id,
        user=current_user,
        content=payload.content,
        file_ids=payload.file_ids,
        settings=settings,
    )
    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post(
    "/{conversation_id}/messages/{message_id}/stop",
    response_model=StopGenerationOut,
)
async def stop_message_endpoint(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> StopGenerationOut:
    msg = await stop_generation(
        db,
        conversation_id=conversation_id,
        message_id=message_id,
        user=current_user,
        settings=settings,
    )
    return StopGenerationOut(ok=True, message_id=msg.id, status=msg.status)  # type: ignore[arg-type]


@router.get(
    "/{conversation_id}/stream",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def reconnect_stream_endpoint(
    conversation_id: uuid.UUID,
    after_seq: int | None = Query(default=None, ge=0),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> StreamingResponse:
    event_stream = await attach_conversation_stream(
        db,
        conversation_id=conversation_id,
        user=current_user,
        after_seq=after_seq,
    )
    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.get("/{conversation_id}/delegations", response_model=list[DelegationOut])
async def list_conversation_delegations_endpoint(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[DelegationOut]:
    from app.services.delegation import list_delegations_for_conversation

    return await list_delegations_for_conversation(
        db, conversation_id=conversation_id, user=current_user
    )
