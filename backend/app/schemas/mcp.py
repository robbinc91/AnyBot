"""Pydantic schemas for MCP Servers and Tools matching frontend/src/types/api.ts."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

McpTransport = Literal["streamable-http", "sse", "stdio"]
McpScope = Literal["personal", "server"]
McpHealthStatus = Literal["unknown", "healthy", "unhealthy", "degraded", "error"]


class McpServerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    transport: McpTransport
    scope: McpScope = "personal"
    url: str | None = Field(default=None, max_length=2048)
    command: str | None = Field(default=None, max_length=512)
    args: list[str] = Field(default_factory=list, max_length=64)
    headers: dict[str, str] | None = None
    env: dict[str, str] | None = None


class McpServerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    transport: McpTransport | None = None
    scope: McpScope | None = None
    url: str | None = Field(default=None, max_length=2048)
    command: str | None = Field(default=None, max_length=512)
    args: list[str] | None = Field(default=None, max_length=64)
    headers: dict[str, str] | None = None
    env: dict[str, str] | None = None


class McpServerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID | None = None
    scope: McpScope
    name: str
    transport: McpTransport
    url: str | None = None
    command: str | None = None
    args: list[str]
    has_headers: bool
    has_env: bool
    health_status: str
    last_error: str | None = None
    tool_count: int
    last_refreshed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class McpToolOut(BaseModel):
    name: str
    namespaced_name: str
    description: str | None = None
    input_schema: dict[str, Any] | None = None
