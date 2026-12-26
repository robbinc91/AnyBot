"""Persistent memory CRUD & search REST API (AC-7.1, AC-7.4). Bare JSON array on list."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas.memory import MemoryCreateRequest, MemoryOut, MemoryScope, MemoryUpdateRequest
from app.services.memory import (
    create_memory,
    get_owned_memory,
    search_memories,
    update_memory,
)

router = APIRouter(prefix="/memories", tags=["memories"])


@router.get("", response_model=list[MemoryOut])
async def list_memories_endpoint(
    scope: MemoryScope | None = Query(default=None),  # noqa: B008
    bot_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    q: str | None = Query(default=None, max_length=500),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[MemoryOut]:
    rows = await search_memories(
        db,
        user_id=user.id,
        query=q,
        scope=scope,
        bot_id=bot_id,
        include_global_with_bot=False,
        limit=limit,
        offset=offset,
    )
    return [MemoryOut.model_validate(m) for m in rows]


@router.post("", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
async def create_memory_endpoint(
    payload: MemoryCreateRequest,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> MemoryOut:
    mem = await create_memory(
        db,
        user_id=user.id,
        content=payload.content,
        scope=payload.scope,
        bot_id=payload.bot_id,
        tags=payload.tags,
        source="manual",
    )
    await db.commit()
    await db.refresh(mem)
    return MemoryOut.model_validate(mem)


@router.get("/{memory_id}", response_model=MemoryOut)
async def get_memory_endpoint(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> MemoryOut:
    mem = await get_owned_memory(db, memory_id=memory_id, user=user)
    return MemoryOut.model_validate(mem)


@router.patch("/{memory_id}", response_model=MemoryOut)
async def update_memory_endpoint(
    memory_id: uuid.UUID,
    payload: MemoryUpdateRequest,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> MemoryOut:
    mem = await get_owned_memory(db, memory_id=memory_id, user=user)
    fields = payload.model_fields_set
    await update_memory(
        db,
        memory=mem,
        user=user,
        content=payload.content if "content" in fields else None,
        scope=payload.scope if "scope" in fields else None,
        bot_id=payload.bot_id if "bot_id" in fields else None,
        bot_id_provided="bot_id" in fields,
        tags=payload.tags if "tags" in fields else None,
    )
    await db.commit()
    await db.refresh(mem)
    return MemoryOut.model_validate(mem)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory_endpoint(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    mem = await get_owned_memory(db, memory_id=memory_id, user=user)
    await db.delete(mem)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
