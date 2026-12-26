"""Pydantic schemas for Scheduled Routines matching frontend/src/types/api.ts."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RoutineScheduleType = Literal["cron", "interval", "once"]
RoutineDeliveryMode = Literal["dedicated", "existing"]
RoutineRunStatus = Literal["running", "success", "failed", "skipped"]


class RoutineCreateRequest(BaseModel):
    bot_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=32000)
    schedule_type: RoutineScheduleType
    schedule_expr: str = Field(min_length=1, max_length=200)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    delivery_mode: RoutineDeliveryMode = "dedicated"
    conversation_id: uuid.UUID | None = None


class RoutineUpdateRequest(BaseModel):
    bot_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    prompt: str | None = Field(default=None, min_length=1, max_length=32000)
    schedule_type: RoutineScheduleType | None = None
    schedule_expr: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    delivery_mode: RoutineDeliveryMode | None = None
    conversation_id: uuid.UUID | None = None
    is_paused: bool | None = None


class RoutineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    bot_id: uuid.UUID
    name: str
    prompt: str
    schedule_type: RoutineScheduleType
    schedule_expr: str
    timezone: str
    delivery_mode: RoutineDeliveryMode
    conversation_id: uuid.UUID | None = None
    is_paused: bool
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_status: str | None = None
    created_at: datetime
    updated_at: datetime


class RoutineRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    routine_id: uuid.UUID
    conversation_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = None
    output_summary: str | None = None
    error_message: str | None = None
