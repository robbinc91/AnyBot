"""Milestone 5 REST endpoints for workflows and management audit log (§17.4)."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas.workflows import (
    ManagementAuditOut,
    WorkflowCreateRequest,
    WorkflowOut,
    WorkflowUpdateRequest,
)
from app.services.workflows import (
    create_workflow,
    delete_workflow,
    get_owned_workflow,
    list_management_audit,
    list_workflows,
    update_workflow,
)

router = APIRouter(tags=["workflows"])


@router.get("/rooms/{room_id}/workflows", response_model=list[WorkflowOut])
async def list_room_workflows_endpoint(
    room_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[WorkflowOut]:
    rows = await list_workflows(db, room_id=room_id, user=current_user)
    return [WorkflowOut.model_validate(r) for r in rows]


@router.post(
    "/rooms/{room_id}/workflows",
    response_model=WorkflowOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_room_workflow_endpoint(
    room_id: uuid.UUID,
    payload: WorkflowCreateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> WorkflowOut:
    wf = await create_workflow(db, room_id=room_id, payload=payload, user=current_user)
    return WorkflowOut.model_validate(wf)


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
async def get_workflow_endpoint(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> WorkflowOut:
    wf = await get_owned_workflow(db, workflow_id=workflow_id, user=current_user)
    return WorkflowOut.model_validate(wf)


@router.patch("/workflows/{workflow_id}", response_model=WorkflowOut)
async def update_workflow_endpoint(
    workflow_id: uuid.UUID,
    payload: WorkflowUpdateRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> WorkflowOut:
    wf = await update_workflow(db, workflow_id=workflow_id, payload=payload, user=current_user)
    return WorkflowOut.model_validate(wf)


@router.delete("/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_endpoint(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Response:
    await delete_workflow(db, workflow_id=workflow_id, user=current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/management-audit", response_model=list[ManagementAuditOut])
async def list_management_audit_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[ManagementAuditOut]:
    rows = await list_management_audit(db, user=current_user, limit=limit)
    return [ManagementAuditOut.model_validate(r) for r in rows]
