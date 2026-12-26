"""Multi-bot group chat rooms REST & SSE endpoints (M4, AC-13.6..AC-13.10, §16.3)."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.schemas.conversations import (
    MessageOut,
    RoomCreateRequest,
    RoomOut,
    RoomParticipantAddRequest,
    RoomStopOut,
    RoomUpdateRequest,
    SendMessageRequest,
)
from app.services.rooms import (
    add_room_participant,
    attach_room_stream,
    create_room,
    delete_room,
    get_room,
    list_room_messages,
    list_rooms,
    remove_room_participant,
    start_room_message_stream,
    stop_room_generation,
    update_room,
)

router = APIRouter(prefix="/rooms", tags=["rooms"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


@router.get("", response_model=list[RoomOut])
async def list_rooms_endpoint(
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[RoomOut]:
    return await list_rooms(db, user=current_user)


@router.post("", response_model=RoomOut, status_code=status.HTTP_201_CREATED)
async def create_room_endpoint(
    payload: RoomCreateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoomOut:
    return await create_room(db, payload=payload, user=current_user)


@router.get("/{room_id}", response_model=RoomOut)
async def get_room_endpoint(
    room_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoomOut:
    return await get_room(db, room_id=room_id, user=current_user)


@router.patch("/{room_id}", response_model=RoomOut)
async def update_room_endpoint(
    room_id: uuid.UUID,
    payload: RoomUpdateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoomOut:
    return await update_room(db, room_id=room_id, payload=payload, user=current_user)


@router.delete("/{room_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_room_endpoint(
    room_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    await delete_room(db, room_id=room_id, user=current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{room_id}/participants", response_model=RoomOut)
async def add_participant_endpoint(
    room_id: uuid.UUID,
    payload: RoomParticipantAddRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoomOut:
    return await add_room_participant(
        db, room_id=room_id, bot_id=payload.bot_id, user=current_user
    )


@router.delete("/{room_id}/participants/{bot_id}", response_model=RoomOut)
async def remove_participant_endpoint(
    room_id: uuid.UUID,
    bot_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoomOut:
    return await remove_room_participant(
        db, room_id=room_id, bot_id=bot_id, user=current_user
    )


@router.get("/{room_id}/messages", response_model=list[MessageOut])
async def list_room_messages_endpoint(
    room_id: uuid.UUID,
    after_seq: int | None = Query(default=None, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[MessageOut]:
    return await list_room_messages(
        db, room_id=room_id, user=current_user, after_seq=after_seq, limit=limit
    )


@router.post(
    "/{room_id}/messages",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def send_room_message_endpoint(
    room_id: uuid.UUID,
    payload: SendMessageRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> StreamingResponse:
    event_stream = await start_room_message_stream(
        db,
        room_id=room_id,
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


@router.get(
    "/{room_id}/stream",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def attach_room_stream_endpoint(
    room_id: uuid.UUID,
    after_seq: int | None = Query(default=None, ge=0),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> StreamingResponse:
    event_stream = await attach_room_stream(
        db, room_id=room_id, user=current_user, after_seq=after_seq, settings=settings
    )
    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post("/{room_id}/stop", response_model=RoomStopOut)
async def stop_room_endpoint(
    room_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> RoomStopOut:
    active_message_id = await stop_room_generation(
        db, room_id=room_id, user=current_user, settings=settings
    )
    return RoomStopOut(stopped=True, room_id=room_id, active_message_id=active_message_id)
