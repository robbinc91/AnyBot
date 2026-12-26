"""LLM provider service: CRUD, AES-256-GCM encryption, SSRF policy, and model caching."""

import time
import uuid
from typing import Any

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import (
    DecryptionError,
    decrypt_secret,
    encrypt_secret,
    mask_api_key,
    parse_master_key,
)
from app.core.errors import AppError
from app.core.ssrf import SSRFBlockedError, validate_provider_base_url
from app.db.base import utcnow
from app.db.models import LLMProvider, User
from app.schemas.providers import (
    ModelInfoOut,
    ProviderCreateRequest,
    ProviderOut,
    ProviderUpdateRequest,
    TestConnectionOut,
)
from app.services.llm.factory import build_adapter
from app.services.llm.types import ModelInfo, ProviderError
from app.services.settings import are_user_local_providers_allowed

_TABLE_NAME = "llm_providers"
_BASE_URL_REQUIRED_TYPES = frozenset({"ollama", "openai-compatible"})

# Lightweight in-process cache for provider model listings: provider_id -> (expires_at, models)
_models_cache: dict[uuid.UUID, tuple[float, list[ModelInfoOut]]] = {}
# Optional transport override hook for integration tests.
_transport_override: httpx.AsyncBaseTransport | None = None


def set_transport_override(transport: httpx.AsyncBaseTransport | None) -> None:
    """Inject a custom httpx transport for testing without live network access."""
    global _transport_override
    _transport_override = transport


def clear_models_cache(provider_id: uuid.UUID | None = None) -> None:
    if provider_id is None:
        _models_cache.clear()
    else:
        _models_cache.pop(provider_id, None)


def to_provider_out(provider: LLMProvider) -> ProviderOut:
    return ProviderOut(
        id=provider.id,
        owner_user_id=provider.owner_user_id,
        scope="server" if provider.owner_user_id is None else "personal",
        name=provider.name,
        type=provider.type,  # type: ignore[arg-type]
        base_url=provider.base_url,
        has_api_key=bool(provider.api_key_ciphertext and provider.api_key_nonce),
        api_key_hint=provider.api_key_hint,
        extra_config=provider.extra_config or {},
        is_enabled=provider.is_enabled,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )


def _master_key_bytes(settings: Settings) -> bytes:
    try:
        return parse_master_key(settings.master_encryption_key)
    except ValueError as exc:
        raise AppError(500, "Server encryption key is misconfigured.", "encryption_error") from exc


async def _allow_private_for(
    db: AsyncSession,
    *,
    user: User,
    is_server_provider: bool,
) -> bool:
    # Admin providers (server-wide or owned by admin) can reach loopback / RFC1918 (e.g. Ollama).
    if is_server_provider or user.role == "admin":
        return True
    return await are_user_local_providers_allowed(db)


async def _validate_base_url_or_raise(base_url: str, *, allow_private: bool) -> str:
    try:
        return await validate_provider_base_url(base_url, allow_private=allow_private)
    except SSRFBlockedError as exc:
        raise AppError(400, str(exc), "ssrf_blocked") from exc


async def list_visible_providers(
    db: AsyncSession,
    *,
    user: User,
    limit: int,
    offset: int,
) -> tuple[list[LLMProvider], int]:
    cond = or_(LLMProvider.owner_user_id.is_(None), LLMProvider.owner_user_id == user.id)
    total_res = await db.execute(select(func.count()).select_from(LLMProvider).where(cond))
    total = int(total_res.scalar_one())
    rows_res = await db.execute(
        select(LLMProvider)
        .where(cond)
        .order_by(LLMProvider.owner_user_id.is_(None).desc(), LLMProvider.created_at.asc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows_res.scalars().all()), total


async def get_visible_provider(
    db: AsyncSession,
    *,
    provider_id: uuid.UUID,
    user: User,
) -> LLMProvider:
    result = await db.execute(
        select(LLMProvider).where(
            LLMProvider.id == provider_id,
            or_(LLMProvider.owner_user_id.is_(None), LLMProvider.owner_user_id == user.id),
        )
    )
    provider = result.scalar_one_or_none()
    if provider is None:
        raise AppError(404, "Provider not found.", "not_found")
    return provider


async def get_mutable_provider(
    db: AsyncSession,
    *,
    provider_id: uuid.UUID,
    user: User,
) -> LLMProvider:
    result = await db.execute(select(LLMProvider).where(LLMProvider.id == provider_id))
    provider = result.scalar_one_or_none()
    if provider is None:
        raise AppError(404, "Provider not found.", "not_found")
    if provider.owner_user_id is None:
        if user.role != "admin":
            raise AppError(
                403,
                "Admin privileges required to modify server-wide providers.",
                "admin_required",
            )
        return provider
    if provider.owner_user_id != user.id:
        # Strict isolation: foreign personal providers return 404 even for admins.
        raise AppError(404, "Provider not found.", "not_found")
    return provider


async def create_provider(
    db: AsyncSession,
    *,
    payload: ProviderCreateRequest,
    user: User,
    settings: Settings,
) -> LLMProvider:
    is_server = payload.scope == "server"
    if is_server and user.role != "admin":
        raise AppError(
            403,
            "Admin privileges required to create server-wide providers.",
            "admin_required",
        )

    cleaned_base_url = (payload.base_url or "").strip() or None
    if payload.type in _BASE_URL_REQUIRED_TYPES and not cleaned_base_url:
        raise AppError(
            422,
            f"base_url is required for provider type '{payload.type}'.",
            "validation_error",
        )

    allow_private = await _allow_private_for(db, user=user, is_server_provider=is_server)
    if cleaned_base_url:
        cleaned_base_url = await _validate_base_url_or_raise(
            cleaned_base_url, allow_private=allow_private
        )

    provider_id = uuid.uuid4()
    ciphertext: bytes | None = None
    nonce: bytes | None = None
    hint: str | None = None

    if payload.api_key:
        key = _master_key_bytes(settings)
        ciphertext, nonce = encrypt_secret(
            payload.api_key,
            table=_TABLE_NAME,
            row_id=provider_id,
            key=key,
        )
        hint = mask_api_key(payload.api_key)

    now = utcnow()
    provider = LLMProvider(
        id=provider_id,
        owner_user_id=None if is_server else user.id,
        name=payload.name.strip(),
        type=payload.type,
        base_url=cleaned_base_url,
        api_key_ciphertext=ciphertext,
        api_key_nonce=nonce,
        api_key_hint=hint,
        extra_config=payload.extra_config,
        is_enabled=payload.is_enabled,
        created_at=now,
        updated_at=now,
    )
    db.add(provider)
    await db.commit()
    await db.refresh(provider)
    return provider


async def update_provider(
    db: AsyncSession,
    *,
    provider_id: uuid.UUID,
    payload: ProviderUpdateRequest,
    user: User,
    settings: Settings,
) -> LLMProvider:
    provider = await get_mutable_provider(db, provider_id=provider_id, user=user)
    is_server = provider.owner_user_id is None
    allow_private = await _allow_private_for(db, user=user, is_server_provider=is_server)

    if payload.name is not None:
        provider.name = payload.name.strip()
    if payload.is_enabled is not None:
        provider.is_enabled = payload.is_enabled
    if payload.extra_config is not None:
        provider.extra_config = payload.extra_config

    if "base_url" in payload.model_fields_set:
        new_base = (payload.base_url or "").strip() or None
        if provider.type in _BASE_URL_REQUIRED_TYPES and not new_base:
            raise AppError(
                422,
                f"base_url is required for provider type '{provider.type}'.",
                "validation_error",
            )
        if new_base:
            new_base = await _validate_base_url_or_raise(new_base, allow_private=allow_private)
        provider.base_url = new_base

    if "api_key" in payload.model_fields_set:
        if payload.api_key:
            key = _master_key_bytes(settings)
            ciphertext, nonce = encrypt_secret(
                payload.api_key,
                table=_TABLE_NAME,
                row_id=provider.id,
                key=key,
            )
            provider.api_key_ciphertext = ciphertext
            provider.api_key_nonce = nonce
            provider.api_key_hint = mask_api_key(payload.api_key)
        else:
            provider.api_key_ciphertext = None
            provider.api_key_nonce = None
            provider.api_key_hint = None

    provider.updated_at = utcnow()
    await db.commit()
    await db.refresh(provider)
    clear_models_cache(provider.id)
    return provider


async def delete_provider(
    db: AsyncSession,
    *,
    provider_id: uuid.UUID,
    user: User,
) -> None:
    provider = await get_mutable_provider(db, provider_id=provider_id, user=user)
    await db.delete(provider)
    await db.commit()
    clear_models_cache(provider_id)


def _decrypt_provider_key(provider: LLMProvider, settings: Settings) -> str | None:
    if not provider.api_key_ciphertext or not provider.api_key_nonce:
        return None
    key = _master_key_bytes(settings)
    return decrypt_secret(
        provider.api_key_ciphertext,
        provider.api_key_nonce,
        table=_TABLE_NAME,
        row_id=provider.id,
        key=key,
    )


def _models_to_out(models: list[ModelInfo]) -> list[ModelInfoOut]:
    return [ModelInfoOut(id=m.id, name=m.name, supports_vision=m.supports_vision) for m in models]


async def test_saved_provider(
    db: AsyncSession,
    *,
    provider_id: uuid.UUID,
    user: User,
    settings: Settings,
) -> TestConnectionOut:
    provider = await get_visible_provider(db, provider_id=provider_id, user=user)
    try:
        api_key = _decrypt_provider_key(provider, settings)
    except DecryptionError:
        return TestConnectionOut(
            ok=False,
            error="Stored credentials could not be decrypted.",
            error_code="credential_error",
        )

    is_server = provider.owner_user_id is None
    allow_private = await _allow_private_for(db, user=user, is_server_provider=is_server)
    adapter = build_adapter(
        provider_type=provider.type,
        base_url=provider.base_url,
        api_key=api_key,
        extra_config=provider.extra_config or {},
        timeout=settings.provider_timeout_seconds,
        allow_private=allow_private,
        transport=_transport_override,
    )
    result = await adapter.test_connection()
    models_out = _models_to_out(result.models)
    if result.ok and settings.provider_models_cache_ttl_seconds > 0:
        _models_cache[provider.id] = (
            time.monotonic() + settings.provider_models_cache_ttl_seconds,
            models_out,
        )
    return TestConnectionOut(
        ok=result.ok,
        models=models_out,
        latency_ms=result.latency_ms,
        error=result.error,
        error_code=result.error_code,
    )


async def test_unsaved_provider(
    db: AsyncSession,
    *,
    provider_type: str,
    base_url: str | None,
    api_key: str | None,
    extra_config: dict[str, Any],
    user: User,
    settings: Settings,
) -> TestConnectionOut:
    cleaned_base_url = (base_url or "").strip() or None
    if provider_type in _BASE_URL_REQUIRED_TYPES and not cleaned_base_url:
        raise AppError(
            422,
            f"base_url is required for provider type '{provider_type}'.",
            "validation_error",
        )

    allow_private = await _allow_private_for(
        db,
        user=user,
        is_server_provider=(user.role == "admin"),
    )
    if cleaned_base_url:
        cleaned_base_url = await _validate_base_url_or_raise(
            cleaned_base_url, allow_private=allow_private
        )

    adapter = build_adapter(
        provider_type=provider_type,
        base_url=cleaned_base_url,
        api_key=api_key or None,
        extra_config=extra_config,
        timeout=settings.provider_timeout_seconds,
        allow_private=allow_private,
        transport=_transport_override,
    )
    result = await adapter.test_connection()
    return TestConnectionOut(
        ok=result.ok,
        models=_models_to_out(result.models),
        latency_ms=result.latency_ms,
        error=result.error,
        error_code=result.error_code,
    )


async def list_provider_models(
    db: AsyncSession,
    *,
    provider_id: uuid.UUID,
    user: User,
    settings: Settings,
) -> tuple[list[ModelInfoOut], bool]:
    provider = await get_visible_provider(db, provider_id=provider_id, user=user)
    cached = _models_cache.get(provider.id)
    now_mono = time.monotonic()
    if cached is not None and cached[0] > now_mono:
        return cached[1], True

    try:
        api_key = _decrypt_provider_key(provider, settings)
    except DecryptionError as exc:
        raise AppError(
            502,
            "Stored credentials could not be decrypted.",
            "credential_error",
        ) from exc

    is_server = provider.owner_user_id is None
    allow_private = await _allow_private_for(db, user=user, is_server_provider=is_server)
    adapter = build_adapter(
        provider_type=provider.type,
        base_url=provider.base_url,
        api_key=api_key,
        extra_config=provider.extra_config or {},
        timeout=settings.provider_timeout_seconds,
        allow_private=allow_private,
        transport=_transport_override,
    )
    try:
        models = await adapter.list_models()
    except ProviderError as exc:
        status_code = 400 if exc.code == "ssrf_blocked" else 502
        raise AppError(status_code, exc.message, exc.code) from exc

    models_out = _models_to_out(models)
    if settings.provider_models_cache_ttl_seconds > 0:
        _models_cache[provider.id] = (
            now_mono + settings.provider_models_cache_ttl_seconds,
            models_out,
        )
    return models_out, False


async def create_adapter_for_provider(
    db: AsyncSession,
    *,
    provider: LLMProvider,
    user: User,
    settings: Settings,
):
    """Build an authenticated LLM adapter for a saved provider (decrypts key just-in-time)."""
    api_key = _decrypt_provider_key(provider, settings)
    is_server = provider.owner_user_id is None
    allow_private = await _allow_private_for(db, user=user, is_server_provider=is_server)
    return build_adapter(
        provider_type=provider.type,
        base_url=provider.base_url,
        api_key=api_key,
        extra_config=provider.extra_config or {},
        timeout=settings.provider_timeout_seconds,
        allow_private=allow_private,
        transport=_transport_override,
    )
