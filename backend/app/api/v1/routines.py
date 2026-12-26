"""Scheduled Routines REST API (AC-10.1–10.4). Bare JSON arrays on list endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.schemas.routines import (
    RoutineCreateRequest,
    RoutineOut,
    RoutineRunOut,
    RoutineUpdateRequest,
)
from app.services.routines import (
    create_routine,
    delete_routine,
    get_routine_out,
    list_routine_runs,
    list_routines,
    pause_routine,
    resume_routine,
    to_routine_out,
    trigger_manual_run,
    update_routine,
)

router = APIRouter(prefix="/routines", tags=["routines"])


@router.get("", response_model=list[RoutineOut])
async def list_routines_endpoint(
    bot_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    status_filter: str | None = Query(default=None, alias="status"),
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[RoutineOut]:
    return await list_routines(db, user=user, bot_id=bot_id, status_filter=status_filter)


@router.post("", response_model=RoutineOut, status_code=status.HTTP_201_CREATED)
async def create_routine_endpoint(
    payload: RoutineCreateRequest,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoutineOut:
    routine = await create_routine(db, user_id=user.id, payload=payload)
    return to_routine_out(routine)


@router.get("/{routine_id}", response_model=RoutineOut)
async def get_routine_endpoint(
    routine_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoutineOut:
    return await get_routine_out(db, routine_id=routine_id, user=user)


@router.patch("/{routine_id}", response_model=RoutineOut)
async def update_routine_endpoint(
    routine_id: uuid.UUID,
    payload: RoutineUpdateRequest,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoutineOut:
    await update_routine(db, routine_id=routine_id, user=user, payload=payload)
    return await get_routine_out(db, routine_id=routine_id, user=user)


@router.delete("/{routine_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_routine_endpoint(
    routine_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    await delete_routine(db, routine_id=routine_id, user=user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{routine_id}/pause", response_model=RoutineOut)
async def pause_routine_endpoint(
    routine_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoutineOut:
    await pause_routine(db, routine_id=routine_id, user=user)
    return await get_routine_out(db, routine_id=routine_id, user=user)


@router.post("/{routine_id}/resume", response_model=RoutineOut)
async def resume_routine_endpoint(
    routine_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> RoutineOut:
    await resume_routine(db, routine_id=routine_id, user=user)
    return await get_routine_out(db, routine_id=routine_id, user=user)


@router.post(
    "/{routine_id}/run", response_model=RoutineRunOut, status_code=status.HTTP_202_ACCEPTED
)
async def run_routine_now_endpoint(
    routine_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> RoutineRunOut:
    return await trigger_manual_run(db, routine_id=routine_id, user=user, settings=settings)


@router.get("/{routine_id}/runs", response_model=list[RoutineRunOut])
async def list_routine_runs_endpoint(
    routine_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[RoutineRunOut]:
    return await list_routine_runs(db, routine_id=routine_id, user=user, limit=limit)
