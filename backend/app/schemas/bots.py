"""Pydantic schemas for custom bots."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ExecutionPolicy = Literal["safe_reads_auto", "approve_every", "auto_all"]


class EnabledTools(BaseModel):
    memory: bool = False
    shell: bool = False
    web_search: bool = False
    mcp_server_ids: list[str] = Field(default_factory=list)
    delegation: bool = False
    delegation_allowed_bot_ids: list[uuid.UUID] = Field(default_factory=list)


class BotCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    avatar_icon: str | None = Field(default=None, max_length=256)
    system_prompt: str = Field(default="", max_length=32000)
    provider_id: uuid.UUID | None = None
    model_id: str | None = Field(default=None, max_length=256)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    enabled_tools: EnabledTools = Field(default_factory=EnabledTools)
    execution_policy: ExecutionPolicy = "safe_reads_auto"


class BotUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    avatar_icon: str | None = Field(default=None, max_length=256)
    system_prompt: str | None = Field(default=None, max_length=32000)
    provider_id: uuid.UUID | None = None
    model_id: str | None = Field(default=None, max_length=256)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    enabled_tools: EnabledTools | None = None
    execution_policy: ExecutionPolicy | None = None


class BotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    description: str | None
    avatar_icon: str | None
    system_prompt: str
    provider_id: uuid.UUID | None
    model_id: str | None
    temperature: float
    enabled_tools: EnabledTools
    execution_policy: ExecutionPolicy
    is_default: bool
    created_at: datetime
    updated_at: datetime
