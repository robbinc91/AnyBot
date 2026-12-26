"""Server-wide app_settings persistence helpers (M1 + M2)."""

import base64
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.crypto import (
    DecryptionError,
    decrypt_secret,
    encrypt_secret,
    mask_api_key,
    parse_master_key,
)
from app.db.base import utcnow
from app.db.models import AppSetting

KEY_ALLOW_REGISTRATION = "allow_registration"
KEY_MAX_UPLOAD_BYTES = "max_upload_bytes"
KEY_ALLOW_USER_LOCAL_PROVIDERS = "allow_user_local_providers"
KEY_DEFAULT_PROVIDER_ID = "default_provider_id"
KEY_DEFAULT_MODEL_ID = "default_model_id"

# Milestone 2 settings keys
KEY_WEB_SEARCH_BACKEND = "web_search_backend"
KEY_WEB_SEARCH_BASE_URL = "web_search_base_url"
KEY_WEB_SEARCH_API_KEY_ENCRYPTED = "web_search_api_key_encrypted"
KEY_WEB_SEARCH_API_KEY_HINT = "web_search_api_key_hint"
KEY_SANDBOX_CPU_LIMIT = "sandbox_cpu_limit"
KEY_SANDBOX_MEMORY_MB = "sandbox_memory_mb"
KEY_SANDBOX_TIMEOUT_SECONDS = "sandbox_timeout_seconds"
KEY_MEMORY_INJECTION_BUDGET = "memory_injection_budget"
KEY_APPROVAL_TIMEOUT_SECONDS = "approval_timeout_seconds"

WEB_SEARCH_BACKENDS = ("none", "searxng", "brave", "tavily", "serper")
# Deterministic UUID bound to AAD when encrypting app_settings web search key.
WEB_SEARCH_KEY_AAD_ID = uuid.UUID("00000000-0000-0000-0000-0000000000a2")

_ADMIN_SETTINGS_KEYS = [
    KEY_ALLOW_REGISTRATION,
    KEY_MAX_UPLOAD_BYTES,
    KEY_ALLOW_USER_LOCAL_PROVIDERS,
    KEY_DEFAULT_PROVIDER_ID,
    KEY_DEFAULT_MODEL_ID,
    KEY_WEB_SEARCH_BACKEND,
    KEY_WEB_SEARCH_BASE_URL,
    KEY_WEB_SEARCH_API_KEY_ENCRYPTED,
    KEY_WEB_SEARCH_API_KEY_HINT,
    KEY_SANDBOX_CPU_LIMIT,
    KEY_SANDBOX_MEMORY_MB,
    KEY_SANDBOX_TIMEOUT_SECONDS,
    KEY_MEMORY_INJECTION_BUDGET,
    KEY_APPROVAL_TIMEOUT_SECONDS,
]


def _defaults() -> dict[str, Any]:
    cfg = get_settings()
    return {
        KEY_ALLOW_REGISTRATION: False,
        KEY_MAX_UPLOAD_BYTES: cfg.max_upload_bytes,
        KEY_ALLOW_USER_LOCAL_PROVIDERS: False,
        KEY_DEFAULT_PROVIDER_ID: None,
        KEY_DEFAULT_MODEL_ID: None,
        KEY_WEB_SEARCH_BACKEND: cfg.search_provider or "searxng",
        KEY_WEB_SEARCH_BASE_URL: "",
        KEY_WEB_SEARCH_API_KEY_ENCRYPTED: None,
        KEY_WEB_SEARCH_API_KEY_HINT: None,
        KEY_SANDBOX_CPU_LIMIT: cfg.sandbox_cpu_limit,
        KEY_SANDBOX_MEMORY_MB: cfg.sandbox_memory_mb,
        KEY_SANDBOX_TIMEOUT_SECONDS: cfg.sandbox_timeout_seconds,
        KEY_MEMORY_INJECTION_BUDGET: cfg.memory_injection_budget,
        KEY_APPROVAL_TIMEOUT_SECONDS: cfg.approval_timeout_seconds,
    }


async def get_setting(db: AsyncSession, key: str, default: Any = None) -> Any:
    result = await db.execute(select(AppSetting).where(AppSetting.key == key))
    row = result.scalar_one_or_none()
    if row is None:
        return default
    return row.value


async def set_setting(
    db: AsyncSession,
    key: str,
    value: Any,
    *,
    updated_by: uuid.UUID | None = None,
) -> AppSetting:
    result = await db.execute(select(AppSetting).where(AppSetting.key == key))
    row = result.scalar_one_or_none()
    now = utcnow()
    if row is None:
        row = AppSetting(key=key, value=value, updated_at=now, updated_by=updated_by)
        db.add(row)
    else:
        row.value = value
        row.updated_at = now
        row.updated_by = updated_by
    return row


async def set_web_search_api_key(
    db: AsyncSession,
    api_key: str | None,
    *,
    settings: Settings,
    updated_by: uuid.UUID | None = None,
) -> None:
    """Encrypt and store web search API key (AES-256-GCM + AAD) or clear when empty/None."""
    cleaned = (api_key or "").strip()
    if not cleaned:
        await set_setting(db, KEY_WEB_SEARCH_API_KEY_ENCRYPTED, None, updated_by=updated_by)
        await set_setting(db, KEY_WEB_SEARCH_API_KEY_HINT, None, updated_by=updated_by)
        return

    master_key = parse_master_key(settings.master_encryption_key)
    ciphertext, nonce = encrypt_secret(
        cleaned,
        table="app_settings",
        row_id=WEB_SEARCH_KEY_AAD_ID,
        key=master_key,
    )
    payload = {
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
    }
    await set_setting(db, KEY_WEB_SEARCH_API_KEY_ENCRYPTED, payload, updated_by=updated_by)
    await set_setting(db, KEY_WEB_SEARCH_API_KEY_HINT, mask_api_key(cleaned), updated_by=updated_by)


async def get_web_search_config(
    db: AsyncSession,
    settings: Settings,
) -> tuple[str, str, str | None]:
    """Return (backend, base_url, decrypted_api_key_or_none)."""
    defaults = _defaults()
    result = await db.execute(
        select(AppSetting).where(
            AppSetting.key.in_(
                [
                    KEY_WEB_SEARCH_BACKEND,
                    KEY_WEB_SEARCH_BASE_URL,
                    KEY_WEB_SEARCH_API_KEY_ENCRYPTED,
                ]
            )
        )
    )
    rows = {r.key: r.value for r in result.scalars().all()}

    backend = (
        str(rows.get(KEY_WEB_SEARCH_BACKEND) or defaults[KEY_WEB_SEARCH_BACKEND]).strip().lower()
    )
    if backend not in WEB_SEARCH_BACKENDS:
        backend = "searxng"

    base_url = str(rows.get(KEY_WEB_SEARCH_BASE_URL) or "").strip()
    if not base_url and backend == "searxng":
        base_url = settings.searxng_url.strip()

    api_key: str | None = None
    enc = rows.get(KEY_WEB_SEARCH_API_KEY_ENCRYPTED)
    if isinstance(enc, dict) and enc.get("ciphertext") and enc.get("nonce"):
        try:
            master_key = parse_master_key(settings.master_encryption_key)
            ct = base64.b64decode(enc["ciphertext"], validate=True)
            nonce = base64.b64decode(enc["nonce"], validate=True)
            api_key = decrypt_secret(
                ct,
                nonce,
                table="app_settings",
                row_id=WEB_SEARCH_KEY_AAD_ID,
                key=master_key,
            )
        except (DecryptionError, ValueError):
            api_key = None

    # Env var fallback when no key is stored in DB.
    if not api_key:
        if backend == "brave" and settings.brave_api_key.strip():
            api_key = settings.brave_api_key.strip()
        elif backend == "tavily" and settings.tavily_api_key.strip():
            api_key = settings.tavily_api_key.strip()
        elif backend == "serper" and settings.serper_api_key.strip():
            api_key = settings.serper_api_key.strip()

    return backend, base_url, api_key


async def get_sandbox_limits(db: AsyncSession, settings: Settings) -> tuple[float, int, int]:
    """Return (cpu_limit, memory_mb, timeout_seconds) from app_settings with config fallback."""
    result = await db.execute(
        select(AppSetting).where(
            AppSetting.key.in_(
                [KEY_SANDBOX_CPU_LIMIT, KEY_SANDBOX_MEMORY_MB, KEY_SANDBOX_TIMEOUT_SECONDS]
            )
        )
    )
    rows = {r.key: r.value for r in result.scalars().all()}
    cpu = float(rows.get(KEY_SANDBOX_CPU_LIMIT) or settings.sandbox_cpu_limit)
    mem_mb = int(rows.get(KEY_SANDBOX_MEMORY_MB) or settings.sandbox_memory_mb)
    timeout = int(rows.get(KEY_SANDBOX_TIMEOUT_SECONDS) or settings.sandbox_timeout_seconds)
    return max(0.1, cpu), max(64, mem_mb), max(1, timeout)


async def get_memory_injection_budget(db: AsyncSession, settings: Settings) -> int:
    val = await get_setting(db, KEY_MEMORY_INJECTION_BUDGET, settings.memory_injection_budget)
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return settings.memory_injection_budget


async def get_approval_timeout_seconds(db: AsyncSession, settings: Settings) -> int:
    val = await get_setting(db, KEY_APPROVAL_TIMEOUT_SECONDS, settings.approval_timeout_seconds)
    try:
        return max(10, int(val))
    except (TypeError, ValueError):
        return settings.approval_timeout_seconds


async def get_all_admin_settings(db: AsyncSession) -> dict[str, Any]:
    values = _defaults()
    result = await db.execute(select(AppSetting).where(AppSetting.key.in_(_ADMIN_SETTINGS_KEYS)))
    for row in result.scalars().all():
        values[row.key] = row.value

    raw_provider_id = values.get(KEY_DEFAULT_PROVIDER_ID)
    provider_uuid: uuid.UUID | None = None
    if isinstance(raw_provider_id, str) and raw_provider_id.strip():
        try:
            provider_uuid = uuid.UUID(raw_provider_id)
        except ValueError:
            provider_uuid = None

    backend = str(values[KEY_WEB_SEARCH_BACKEND] or "searxng").strip().lower()
    if backend not in WEB_SEARCH_BACKENDS:
        backend = "searxng"

    enc = values.get(KEY_WEB_SEARCH_API_KEY_ENCRYPTED)
    has_key = isinstance(enc, dict) and bool(enc.get("ciphertext")) and bool(enc.get("nonce"))
    hint = values.get(KEY_WEB_SEARCH_API_KEY_HINT)
    hint_str = hint if isinstance(hint, str) and hint else None

    return {
        KEY_ALLOW_REGISTRATION: bool(values[KEY_ALLOW_REGISTRATION]),
        KEY_MAX_UPLOAD_BYTES: int(values[KEY_MAX_UPLOAD_BYTES]),
        KEY_ALLOW_USER_LOCAL_PROVIDERS: bool(values[KEY_ALLOW_USER_LOCAL_PROVIDERS]),
        KEY_DEFAULT_PROVIDER_ID: provider_uuid,
        KEY_DEFAULT_MODEL_ID: values[KEY_DEFAULT_MODEL_ID],
        KEY_WEB_SEARCH_BACKEND: backend,
        KEY_WEB_SEARCH_BASE_URL: str(values[KEY_WEB_SEARCH_BASE_URL] or ""),
        KEY_WEB_SEARCH_API_KEY_HINT: hint_str,
        "web_search_api_key_configured": has_key,
        KEY_SANDBOX_CPU_LIMIT: float(values[KEY_SANDBOX_CPU_LIMIT]),
        KEY_SANDBOX_MEMORY_MB: int(values[KEY_SANDBOX_MEMORY_MB]),
        KEY_SANDBOX_TIMEOUT_SECONDS: int(values[KEY_SANDBOX_TIMEOUT_SECONDS]),
        KEY_MEMORY_INJECTION_BUDGET: int(values[KEY_MEMORY_INJECTION_BUDGET]),
        KEY_APPROVAL_TIMEOUT_SECONDS: int(values[KEY_APPROVAL_TIMEOUT_SECONDS]),
    }


async def is_registration_allowed(db: AsyncSession) -> bool:
    return bool(await get_setting(db, KEY_ALLOW_REGISTRATION, False))


async def are_user_local_providers_allowed(db: AsyncSession) -> bool:
    return bool(await get_setting(db, KEY_ALLOW_USER_LOCAL_PROVIDERS, False))
