"""Custom bot endpoints (CRUD, duplicate, archive/delete conversations)."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas.bots import BotCreateRequest, BotOut, BotUpdateRequest
from app.services.bots import (
    create_bot,
    delete_bot,
    duplicate_bot,
    get_owned_bot,
    list_bots,
    update_bot,
)

router = APIRouter(prefix="/bots", tags=["bots"])


@router.get("", response_model=list[BotOut])
async def list_bots_endpoint(
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[BotOut]:
    bots = await list_bots(db, user=current_user)
    return [BotOut.model_validate(b) for b in bots]


@router.post("", response_model=BotOut, status_code=status.HTTP_201_CREATED)
async def create_bot_endpoint(
    payload: BotCreateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> BotOut:
    bot = await create_bot(db, payload=payload, user=current_user)
    return BotOut.model_validate(bot)


@router.get("/{bot_id}", response_model=BotOut)
async def get_bot_endpoint(
    bot_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> BotOut:
    bot = await get_owned_bot(db, bot_id=bot_id, user=current_user)
    return BotOut.model_validate(bot)


@router.patch("/{bot_id}", response_model=BotOut)
async def update_bot_endpoint(
    bot_id: uuid.UUID,
    payload: BotUpdateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> BotOut:
    bot = await update_bot(db, bot_id=bot_id, payload=payload, user=current_user)
    return BotOut.model_validate(bot)


@router.post("/{bot_id}/duplicate", response_model=BotOut, status_code=status.HTTP_201_CREATED)
async def duplicate_bot_endpoint(
    bot_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> BotOut:
    bot = await duplicate_bot(db, bot_id=bot_id, user=current_user)
    return BotOut.model_validate(bot)


@router.delete("/{bot_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bot_endpoint(
    bot_id: uuid.UUID,
    conversations: Literal["archive", "delete"] = Query(default="archive"),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    await delete_bot(
        db,
        bot_id=bot_id,
        user=current_user,
        conversations_action=conversations,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
