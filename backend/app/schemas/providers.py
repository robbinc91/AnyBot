"""Schemas for LLM provider configuration, model listing, and connection tests."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderType = Literal["openai", "anthropic", "xai", "ollama", "openai-compatible"]
ProviderScope = Literal["personal", "server"]


class ProviderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: ProviderType
    base_url: str | None = Field(default=None, max_length=2048)
    api_key: str | None = Field(default=None, max_length=4096)
    scope: ProviderScope = "personal"
    extra_config: dict[str, Any] = Field(default_factory=dict)
    is_enabled: bool = True


class ProviderUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=2048)
    api_key: str | None = Field(default=None, max_length=4096)
    extra_config: dict[str, Any] | None = None
    is_enabled: bool | None = None


class ProviderTestUnsavedRequest(BaseModel):
    type: ProviderType
    base_url: str | None = Field(default=None, max_length=2048)
    api_key: str | None = Field(default=None, max_length=4096)
    extra_config: dict[str, Any] = Field(default_factory=dict)


class ProviderOut(BaseModel):
    id: uuid.UUID
    owner_user_id: uuid.UUID | None
    scope: ProviderScope
    name: str
    type: ProviderType
    base_url: str | None
    has_api_key: bool
    api_key_hint: str | None
    extra_config: dict[str, Any]
    is_enabled: bool
    created_at: datetime
    updated_at: datetime


class ProviderListOut(BaseModel):
    items: list[ProviderOut]
    total: int
    limit: int
    offset: int


class ModelInfoOut(BaseModel):
    id: str
    name: str
    supports_vision: bool = False


class TestConnectionOut(BaseModel):
    ok: bool
    models: list[ModelInfoOut] = Field(default_factory=list)
    latency_ms: int | None = None
    error: str | None = None
    error_code: str | None = None


class ModelListOut(BaseModel):
    models: list[ModelInfoOut]
    cached: bool = False
