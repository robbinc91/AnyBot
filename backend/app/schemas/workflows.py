"""Pydantic schemas for Milestone 5 workflows and management audit log (§17.1, §17.4)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

WorkflowStepMode = Literal["sequential", "parallel"]
AuditTargetType = Literal["bot", "room", "workflow"]


class WorkflowStepIn(BaseModel):
    id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=120)
    bot_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)
    instructions: str = Field(default="", max_length=8000)
    mode: WorkflowStepMode = "sequential"


class WorkflowStepOut(BaseModel):
    id: uuid.UUID
    title: str
    bot_ids: list[uuid.UUID]
    instructions: str
    mode: WorkflowStepMode


class WorkflowCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    rules: str = Field(default="", max_length=8000)
    is_default: bool = False
    steps: list[WorkflowStepIn] = Field(min_length=1, max_length=20)


class WorkflowUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    rules: str | None = Field(default=None, max_length=8000)
    is_default: bool | None = None
    steps: list[WorkflowStepIn] | None = Field(default=None, min_length=1, max_length=20)


class WorkflowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    room_id: uuid.UUID
    name: str
    description: str
    rules: str
    is_default: bool
    steps: list[WorkflowStepOut]
    created_at: datetime
    updated_at: datetime


class ManagementAuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    actor_bot_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    action: str
    target_type: AuditTargetType
    target_id: uuid.UUID | None = None
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    created_at: datetime
