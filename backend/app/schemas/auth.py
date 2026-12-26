"""Schemas for auth, users, and admin endpoints."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator


def _validate_email_address(v: str) -> str:
    try:
        info = validate_email(v.strip(), check_deliverability=False, test_environment=True)
        return info.normalized
    except EmailNotValidError as exc:
        raise ValueError(str(exc)) from exc


ValidatedEmail = Annotated[str, AfterValidator(_validate_email_address)]


def _normalize_username(v: str) -> str:
    cleaned = v.strip()
    if len(cleaned) < 2 or len(cleaned) > 64:
        raise ValueError("Username must be between 2 and 64 characters.")
    if any(ch.isspace() for ch in cleaned):
        raise ValueError("Username must not contain whitespace.")
    return cleaned


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    username: str
    role: Literal["admin", "user"]
    is_active: bool
    must_change_password: bool
    timezone: str
    last_login_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class SetupStatusOut(BaseModel):
    needs_setup: bool
    allow_registration: bool


class SetupRequest(BaseModel):
    email: ValidatedEmail
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        return _normalize_username(v)


class RegisterRequest(BaseModel):
    email: ValidatedEmail
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        return _normalize_username(v)


class LoginRequest(BaseModel):
    login: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int
    user: UserOut


class RefreshTokenBody(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=1, max_length=512)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class LogoutResponse(BaseModel):
    ok: bool = True


class UpdateMeRequest(BaseModel):
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    current_password: str | None = Field(default=None, min_length=1, max_length=128)
    new_password: str | None = Field(default=None, min_length=8, max_length=128)


class AdminCreateUserRequest(BaseModel):
    email: ValidatedEmail
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["admin", "user"] = "user"
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    must_change_password: bool = False

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        return _normalize_username(v)


class AdminUpdateUserRequest(BaseModel):
    is_active: bool | None = None
    role: Literal["admin", "user"] | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


WebSearchBackend = Literal["none", "searxng", "brave", "tavily", "serper"]


class AdminSettingsOut(BaseModel):
    allow_registration: bool = False
    max_upload_bytes: int = 26214400
    allow_user_local_providers: bool = False
    default_provider_id: uuid.UUID | None = None
    default_model_id: str | None = None
    web_search_backend: WebSearchBackend = "searxng"
    web_search_base_url: str = ""
    web_search_api_key_hint: str | None = None
    web_search_api_key_configured: bool = False
    sandbox_cpu_limit: float = 1.0
    sandbox_memory_mb: int = 512
    sandbox_timeout_seconds: int = 60
    memory_injection_budget: int = 4000
    approval_timeout_seconds: int = 300


class AdminSettingsUpdateRequest(BaseModel):
    allow_registration: bool | None = None
    max_upload_bytes: int | None = Field(default=None, gt=0)
    allow_user_local_providers: bool | None = None
    default_provider_id: uuid.UUID | None = None
    default_model_id: str | None = None
    web_search_backend: WebSearchBackend | None = None
    web_search_base_url: str | None = Field(default=None, max_length=2048)
    web_search_api_key: str | None = Field(default=None, max_length=512)
    sandbox_cpu_limit: float | None = Field(default=None, ge=0.25, le=16.0)
    sandbox_memory_mb: int | None = Field(default=None, ge=64, le=16384)
    sandbox_timeout_seconds: int | None = Field(default=None, ge=5, le=600)
    memory_injection_budget: int | None = Field(default=None, ge=0, le=64000)
    approval_timeout_seconds: int | None = Field(default=None, ge=10, le=3600)


class AdminHealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]
    redis: Literal["ok", "error"]
    version: str
    users_count: int
    active_users_count: int
    providers_count: int
    bots_count: int
    conversations_count: int
