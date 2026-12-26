"""Pydantic schemas for conversations, messages, and SSE control."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.files import FileOut

MessageRole = Literal["user", "assistant", "system", "tool"]
MessageStatus = Literal["pending", "streaming", "complete", "stopped", "error", "awaiting_approval"]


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
    files: list[FileOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class StopGenerationOut(BaseModel):
    ok: bool = True
    message_id: uuid.UUID
    status: MessageStatus
