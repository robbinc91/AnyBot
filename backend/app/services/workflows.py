"""Milestone 5 workflows CRUD and management audit log service (§17.1, §17.4)."""

import uuid
from typing import Any

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import Conversation, ConversationParticipant, ManagementAudit, User, Workflow
from app.schemas.workflows import WorkflowCreateRequest, WorkflowStepIn, WorkflowUpdateRequest
from app.services.tools import strip_null_bytes


async def _get_owned_room(db: AsyncSession, *, room_id: uuid.UUID, user: User) -> Conversation:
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


async def _get_room_participant_ids(db: AsyncSession, *, room_id: uuid.UUID) -> set[uuid.UUID]:
    res = await db.execute(
        select(ConversationParticipant.bot_id).where(
            ConversationParticipant.conversation_id == room_id
        )
    )
    return set(res.scalars().all())


def _serialize_and_validate_steps(
    steps: list[WorkflowStepIn],
    *,
    participant_ids: set[uuid.UUID],
) -> list[dict[str, Any]]:
    if not (1 <= len(steps) <= 20):
        raise AppError(
            422, "A workflow must have between 1 and 20 steps.", "invalid_workflow_steps"
        )
    serialized: list[dict[str, Any]] = []
    for step in steps:
        unique_bots = list(dict.fromkeys(step.bot_ids))
        if not (1 <= len(unique_bots) <= 10):
            raise AppError(
                422,
                "Each workflow step must have between 1 and 10 unique bots.",
                "invalid_workflow_steps",
            )
        invalid = [bid for bid in unique_bots if bid not in participant_ids]
        if invalid:
            raise AppError(
                422,
                "Every bot_id in a workflow step must be a current participant of the group.",
                "invalid_workflow_step_bot",
            )
        serialized.append(
            {
                "id": str(step.id or uuid.uuid4()),
                "title": strip_null_bytes(step.title.strip()),
                "bot_ids": [str(bid) for bid in unique_bots],
                "instructions": strip_null_bytes(step.instructions),
                "mode": step.mode,
            }
        )
    return serialized


async def get_default_workflow_map(
    db: AsyncSession,
    *,
    room_ids: list[uuid.UUID],
    user_id: uuid.UUID,
) -> dict[uuid.UUID, uuid.UUID]:
    if not room_ids:
        return {}
    res = await db.execute(
        select(Workflow.room_id, Workflow.id).where(
            Workflow.room_id.in_(room_ids),
            Workflow.user_id == user_id,
            Workflow.is_default.is_(True),
        )
    )
    return {room_id: wf_id for room_id, wf_id in res.all()}


async def list_workflows(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    user: User,
) -> list[Workflow]:
    await _get_owned_room(db, room_id=room_id, user=user)
    res = await db.execute(
        select(Workflow)
        .where(Workflow.room_id == room_id, Workflow.user_id == user.id)
        .order_by(Workflow.is_default.desc(), Workflow.created_at.asc())
    )
    return list(res.scalars().all())


async def get_owned_workflow(
    db: AsyncSession,
    *,
    workflow_id: uuid.UUID,
    user: User,
) -> Workflow:
    wf = (
        await db.execute(
            select(Workflow).where(Workflow.id == workflow_id, Workflow.user_id == user.id)
        )
    ).scalar_one_or_none()
    if wf is None:
        raise AppError(404, "Workflow not found.", "not_found")
    return wf


async def create_workflow(
    db: AsyncSession,
    *,
    room_id: uuid.UUID,
    payload: WorkflowCreateRequest,
    user: User,
    commit: bool = True,
) -> Workflow:
    await _get_owned_room(db, room_id=room_id, user=user)
    participant_ids = await _get_room_participant_ids(db, room_id=room_id)
    steps_data = _serialize_and_validate_steps(payload.steps, participant_ids=participant_ids)

    now = utcnow()
    if payload.is_default:
        await db.execute(
            update(Workflow)
            .where(
                Workflow.room_id == room_id,
                Workflow.user_id == user.id,
                Workflow.is_default.is_(True),
            )
            .values(is_default=False, updated_at=now)
        )
        await db.flush()

    wf = Workflow(
        id=uuid.uuid4(),
        user_id=user.id,
        room_id=room_id,
        name=strip_null_bytes(payload.name.strip()),
        description=strip_null_bytes(payload.description),
        rules=strip_null_bytes(payload.rules),
        is_default=payload.is_default,
        steps=steps_data,
        created_at=now,
        updated_at=now,
    )
    db.add(wf)
    if commit:
        await db.commit()
        await db.refresh(wf)
    else:
        await db.flush()
    return wf


async def update_workflow(
    db: AsyncSession,
    *,
    workflow_id: uuid.UUID,
    payload: WorkflowUpdateRequest,
    user: User,
    commit: bool = True,
) -> Workflow:
    wf = await get_owned_workflow(db, workflow_id=workflow_id, user=user)
    fields = payload.model_fields_set
    now = utcnow()

    if "steps" in fields and payload.steps is not None:
        participant_ids = await _get_room_participant_ids(db, room_id=wf.room_id)
        wf.steps = _serialize_and_validate_steps(payload.steps, participant_ids=participant_ids)
    if "name" in fields and payload.name is not None:
        wf.name = strip_null_bytes(payload.name.strip())
    if "description" in fields and payload.description is not None:
        wf.description = strip_null_bytes(payload.description)
    if "rules" in fields and payload.rules is not None:
        wf.rules = strip_null_bytes(payload.rules)
    if "is_default" in fields and payload.is_default is not None:
        if payload.is_default and not wf.is_default:
            await db.execute(
                update(Workflow)
                .where(
                    Workflow.room_id == wf.room_id,
                    Workflow.user_id == user.id,
                    Workflow.id != wf.id,
                    Workflow.is_default.is_(True),
                )
                .values(is_default=False, updated_at=now)
            )
            await db.flush()
        wf.is_default = payload.is_default

    wf.updated_at = now
    if commit:
        await db.commit()
        await db.refresh(wf)
    else:
        await db.flush()
    return wf


async def delete_workflow(
    db: AsyncSession,
    *,
    workflow_id: uuid.UUID,
    user: User,
    commit: bool = True,
) -> None:
    wf = await get_owned_workflow(db, workflow_id=workflow_id, user=user)
    await db.delete(wf)
    if commit:
        await db.commit()
    else:
        await db.flush()


async def record_management_audit(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    actor_bot_id: uuid.UUID | None,
    conversation_id: uuid.UUID | None,
    message_id: uuid.UUID | None,
    action: str,
    target_type: str,
    target_id: uuid.UUID | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> ManagementAudit:
    row = ManagementAudit(
        id=uuid.uuid4(),
        user_id=user_id,
        actor_bot_id=actor_bot_id,
        conversation_id=conversation_id,
        message_id=message_id,
        action=strip_null_bytes(action)[:64],
        target_type=target_type,
        target_id=target_id,
        before=strip_null_bytes(before) if before is not None else None,
        after=strip_null_bytes(after) if after is not None else None,
        created_at=utcnow(),
    )
    db.add(row)
    await db.flush()
    return row


async def list_management_audit(
    db: AsyncSession,
    *,
    user: User,
    limit: int = 50,
) -> list[ManagementAudit]:
    res = await db.execute(
        select(ManagementAudit)
        .where(ManagementAudit.user_id == user.id)
        .order_by(desc(ManagementAudit.created_at), desc(ManagementAudit.id))
        .limit(limit)
    )
    return list(res.scalars().all())
