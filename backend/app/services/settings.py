"""Server-wide app_settings persistence helpers."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.base import utcnow
from app.db.models import AppSetting

KEY_ALLOW_REGISTRATION = "allow_registration"
KEY_MAX_UPLOAD_BYTES = "max_upload_bytes"
KEY_ALLOW_USER_LOCAL_PROVIDERS = "allow_user_local_providers"
KEY_DEFAULT_PROVIDER_ID = "default_provider_id"
KEY_DEFAULT_MODEL_ID = "default_model_id"


def _defaults() -> dict[str, Any]:
    cfg = get_settings()
    return {
        KEY_ALLOW_REGISTRATION: False,
        KEY_MAX_UPLOAD_BYTES: cfg.max_upload_bytes,
        KEY_ALLOW_USER_LOCAL_PROVIDERS: False,
        KEY_DEFAULT_PROVIDER_ID: None,
        KEY_DEFAULT_MODEL_ID: None,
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


async def get_all_admin_settings(db: AsyncSession) -> dict[str, Any]:
    values = _defaults()
    result = await db.execute(select(AppSetting).where(AppSetting.key.in_(list(values.keys()))))
    for row in result.scalars().all():
        values[row.key] = row.value

    raw_provider_id = values.get(KEY_DEFAULT_PROVIDER_ID)
    provider_uuid: uuid.UUID | None = None
    if isinstance(raw_provider_id, str) and raw_provider_id.strip():
        try:
            provider_uuid = uuid.UUID(raw_provider_id)
        except ValueError:
            provider_uuid = None

    return {
        KEY_ALLOW_REGISTRATION: bool(values[KEY_ALLOW_REGISTRATION]),
        KEY_MAX_UPLOAD_BYTES: int(values[KEY_MAX_UPLOAD_BYTES]),
        KEY_ALLOW_USER_LOCAL_PROVIDERS: bool(values[KEY_ALLOW_USER_LOCAL_PROVIDERS]),
        KEY_DEFAULT_PROVIDER_ID: provider_uuid,
        KEY_DEFAULT_MODEL_ID: values[KEY_DEFAULT_MODEL_ID],
    }


async def is_registration_allowed(db: AsyncSession) -> bool:
    return bool(await get_setting(db, KEY_ALLOW_REGISTRATION, False))


async def are_user_local_providers_allowed(db: AsyncSession) -> bool:
    return bool(await get_setting(db, KEY_ALLOW_USER_LOCAL_PROVIDERS, False))
