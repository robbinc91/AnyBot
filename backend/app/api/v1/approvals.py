"""Tool approval REST API (AC-8.4). Bare JSON array on list."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.schemas.approvals import ApprovalStatus, ToolApprovalOut
from app.services.approvals import list_approvals, resolve_approval

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("", response_model=list[ToolApprovalOut])
async def list_approvals_endpoint(
    status: ApprovalStatus | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=100, ge=1, le=200),
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[ToolApprovalOut]:
    rows = await list_approvals(db, user=user, status_filter=status, limit=limit)
    await db.commit()
    return [ToolApprovalOut.model_validate(r) for r in rows]


@router.post("/{approval_id}/approve", response_model=ToolApprovalOut)
async def approve_tool_call(
    approval_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> ToolApprovalOut:
    row = await resolve_approval(
        db, approval_id=approval_id, user=user, decision="approved", settings=settings
    )
    return ToolApprovalOut.model_validate(row)


@router.post("/{approval_id}/deny", response_model=ToolApprovalOut)
async def deny_tool_call(
    approval_id: uuid.UUID,
    user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> ToolApprovalOut:
    row = await resolve_approval(
        db, approval_id=approval_id, user=user, decision="denied", settings=settings
    )
    return ToolApprovalOut.model_validate(row)
