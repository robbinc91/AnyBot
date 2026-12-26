"""Pydantic schemas for persistent memory (AC-7.1–AC-7.4)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MemoryScope = Literal["global", "bot"]
MemorySource = Literal["tool", "manual"]


class MemoryCreateRequest(BaseModel):
    content: str = Field(min_length=1, max_length=16000)
    scope: MemoryScope = "global"
    bot_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def validate_scope_bot(self) -> "MemoryCreateRequest":
        if self.scope == "bot" and self.bot_id is None:
            raise ValueError("bot_id is required when scope is 'bot'.")
        if self.scope == "global" and self.bot_id is not None:
            raise ValueError("bot_id must be omitted/null when scope is 'global'.")
        return self


class MemoryUpdateRequest(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=16000)
    scope: MemoryScope | None = None
    bot_id: uuid.UUID | None = None
    tags: list[str] | None = Field(default=None, max_length=32)


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    bot_id: uuid.UUID | None = None
    scope: MemoryScope
    content: str
    tags: list[str] = Field(default_factory=list)
    source: MemorySource
    created_at: datetime
    updated_at: datetime
