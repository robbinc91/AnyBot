"""Pydantic schemas for conversations, messages, and SSE control."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.files import FileOut

MessageRole = Literal["user", "assistant", "system", "tool"]
MessageStatus = Literal["pending", "streaming", "complete", "stopped", "error", "awaiting_approval"]
RoomRoutingMode = Literal["round_robin", "coordinator", "leader"]
TeamRole = Literal["leader_plan", "member", "final_answer"]
DelegationMode = Literal["sync", "async"]
DelegationStatus = Literal["queued", "running", "completed", "failed", "timed_out", "cancelled"]


class ConversationCreateRequest(BaseModel):
    bot_id: uuid.UUID
    title: str = Field(default="New conversation", min_length=1, max_length=200)


class ConversationUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    is_archived: bool | None = None
    provider_id_override: uuid.UUID | None = None
    model_id_override: str | None = Field(default=None, max_length=256)


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    bot_id: uuid.UUID | None
    title: str
    provider_id_override: uuid.UUID | None
    model_id_override: str | None
    is_archived: bool
    kind: str
    last_message_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SendMessageRequest(BaseModel):
    content: str = Field(default="", max_length=100_000)
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def require_content_or_files(self) -> "SendMessageRequest":
        if not self.content.strip() and not self.file_ids:
            raise ValueError("Either content or at least one file_id is required.")
        return self


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    user_id: uuid.UUID
    role: MessageRole
    content: str
    status: MessageStatus
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    provider_id: uuid.UUID | None = None
    model_id: str | None = None
    usage: dict[str, Any] | None = None
    error: str | None = None
    seq: int
    sender_bot_id: uuid.UUID | None = None
    sender_bot_name: str | None = None
    team_role: TeamRole | None = None
    workflow_id: uuid.UUID | None = None
    workflow_step_index: int | None = None
    workflow_step_title: str | None = None
    files: list[FileOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class StopGenerationOut(BaseModel):
    ok: bool = True
    message_id: uuid.UUID
    status: MessageStatus


class RoomParticipantOut(BaseModel):
    bot_id: uuid.UUID
    name: str
    description: str | None = None
    avatar_icon: str | None = None
    position: int


class RoomCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    bot_ids: list[uuid.UUID] = Field(min_length=2, max_length=10)
    room_instructions: str | None = Field(default=None, max_length=16000)
    routing_mode: RoomRoutingMode = "leader"
    leader_bot_id: uuid.UUID | None = None
    coordinator_bot_id: uuid.UUID | None = None
    max_bot_turns: int = Field(default=5, ge=1, le=10)
    workflow_max_turns: int = Field(default=20, ge=1, le=50)


class RoomUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    room_instructions: str | None = Field(default=None, max_length=16000)
    routing_mode: RoomRoutingMode | None = None
    leader_bot_id: uuid.UUID | None = None
    coordinator_bot_id: uuid.UUID | None = None
    max_bot_turns: int | None = Field(default=None, ge=1, le=10)
    workflow_max_turns: int | None = Field(default=None, ge=1, le=50)
    is_archived: bool | None = None


class RoomParticipantAddRequest(BaseModel):
    bot_id: uuid.UUID


class RoomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    kind: str = "room"
    room_instructions: str | None = None
    routing_mode: RoomRoutingMode = "leader"
    leader_bot_id: uuid.UUID | None = None
    coordinator_bot_id: uuid.UUID | None = None
    max_bot_turns: int = 5
    workflow_max_turns: int = 20
    default_workflow_id: uuid.UUID | None = None
    is_archived: bool = False
    participants: list[RoomParticipantOut] = Field(default_factory=list)
    last_message_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class RoomStopOut(BaseModel):
    stopped: bool = True
    room_id: uuid.UUID
    active_message_id: uuid.UUID | None = None


class DelegationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    parent_conversation_id: uuid.UUID | None = None
    parent_message_id: uuid.UUID | None = None
    caller_bot_id: uuid.UUID | None = None
    caller_bot_name: str | None = None
    target_bot_id: uuid.UUID | None = None
    target_bot_name: str | None = None
    target_conversation_id: uuid.UUID | None = None
    depth: int
    mode: DelegationMode
    task: str
    context: str | None = None
    status: DelegationStatus
    response_text: str | None = None
    error: str | None = None
    duration_ms: int | None = None
    created_at: datetime
    completed_at: datetime | None = None
