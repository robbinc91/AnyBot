"""Admin-only endpoints: user management, server settings, detailed system health."""

import asyncio
import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.api.v1.health import check_db, check_redis
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.db.base import utcnow
from app.db.models import Bot, Conversation, LLMProvider, User
from app.db.session import get_db
from app.schemas.auth import (
    AdminCreateUserRequest,
    AdminHealthOut,
    AdminResetPasswordRequest,
    AdminSettingsOut,
    AdminSettingsUpdateRequest,
    AdminUpdateUserRequest,
    UserOut,
)
from app.services.settings import (
    KEY_ALLOW_REGISTRATION,
    KEY_ALLOW_USER_LOCAL_PROVIDERS,
    KEY_APPROVAL_TIMEOUT_SECONDS,
    KEY_DEFAULT_MODEL_ID,
    KEY_DEFAULT_PROVIDER_ID,
    KEY_MAX_UPLOAD_BYTES,
    KEY_MEMORY_INJECTION_BUDGET,
    KEY_SANDBOX_CPU_LIMIT,
    KEY_SANDBOX_MEMORY_MB,
    KEY_SANDBOX_TIMEOUT_SECONDS,
    KEY_WEB_SEARCH_BACKEND,
    KEY_WEB_SEARCH_BASE_URL,
    get_all_admin_settings,
    set_setting,
    set_web_search_api_key,
)
from app.services.users import (
    create_user_with_default_bot,
    find_user_by_identifier,
    revoke_all_user_tokens,
)

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[UserOut])
async def list_users(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> list[UserOut]:
    rows_res = await db.execute(
        select(User).order_by(User.created_at.asc()).limit(limit).offset(offset)
    )
    return [UserOut.model_validate(u) for u in rows_res.scalars().all()]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: AdminCreateUserRequest,
    _admin: User = Depends(require_admin),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> UserOut:
    existing = await find_user_by_identifier(
        db, email=str(payload.email), username=payload.username
    )
    if existing is not None:
        raise AppError(409, "A user with that email or username already exists.", "conflict")

    user = await create_user_with_default_bot(
        db,
        email=str(payload.email),
        username=payload.username,
        password=payload.password,
        role=payload.role,
        timezone=payload.timezone,
        must_change_password=payload.must_change_password,
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError(
            409, "A user with that email or username already exists.", "conflict"
        ) from exc
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID,
    payload: AdminUpdateUserRequest,
    admin: User = Depends(require_admin),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> UserOut:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise AppError(404, "User not found.", "not_found")

    if payload.is_active is not None:
        if user.id == admin.id and not payload.is_active:
            raise AppError(400, "Admins cannot disable their own account.", "bad_request")
        user.is_active = payload.is_active
        if not payload.is_active:
            await revoke_all_user_tokens(db, user.id)

    if payload.role is not None:
        if user.id == admin.id and payload.role != "admin":
            raise AppError(400, "Admins cannot demote their own account.", "bad_request")
        user.role = payload.role

    if payload.timezone is not None:
        user.timezone = payload.timezone.strip() or "UTC"

    user.updated_at = utcnow()
    await db.commit()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.post("/users/{user_id}/reset-password", response_model=UserOut)
async def reset_user_password(
    user_id: uuid.UUID,
    payload: AdminResetPasswordRequest,
    _admin: User = Depends(require_admin),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> UserOut:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise AppError(404, "User not found.", "not_found")

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = True
    user.updated_at = utcnow()
    await revoke_all_user_tokens(db, user.id)
    await db.commit()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.get("/settings", response_model=AdminSettingsOut)
async def get_admin_settings(
    _admin: User = Depends(require_admin),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> AdminSettingsOut:
    values = await get_all_admin_settings(db)
    return AdminSettingsOut(**values)


@router.patch("/settings", response_model=AdminSettingsOut)
async def patch_admin_settings(
    payload: AdminSettingsUpdateRequest,
    admin: User = Depends(require_admin),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> AdminSettingsOut:
    fields = payload.model_fields_set
    if KEY_ALLOW_REGISTRATION in fields and payload.allow_registration is not None:
        await set_setting(
            db, KEY_ALLOW_REGISTRATION, bool(payload.allow_registration), updated_by=admin.id
        )
    if KEY_MAX_UPLOAD_BYTES in fields and payload.max_upload_bytes is not None:
        await set_setting(
            db, KEY_MAX_UPLOAD_BYTES, int(payload.max_upload_bytes), updated_by=admin.id
        )
    if KEY_ALLOW_USER_LOCAL_PROVIDERS in fields and payload.allow_user_local_providers is not None:
        await set_setting(
            db,
            KEY_ALLOW_USER_LOCAL_PROVIDERS,
            bool(payload.allow_user_local_providers),
            updated_by=admin.id,
        )
    if KEY_DEFAULT_PROVIDER_ID in fields:
        if payload.default_provider_id is None:
            await set_setting(db, KEY_DEFAULT_PROVIDER_ID, None, updated_by=admin.id)
        else:
            prov_res = await db.execute(
                select(LLMProvider).where(
                    LLMProvider.id == payload.default_provider_id,
                    or_(
                        LLMProvider.owner_user_id.is_(None),
                        LLMProvider.owner_user_id == admin.id,
                    ),
                )
            )
            if prov_res.scalar_one_or_none() is None:
                raise AppError(404, "Default provider not found.", "not_found")
            await set_setting(
                db,
                KEY_DEFAULT_PROVIDER_ID,
                str(payload.default_provider_id),
                updated_by=admin.id,
            )
    if KEY_DEFAULT_MODEL_ID in fields:
        await set_setting(db, KEY_DEFAULT_MODEL_ID, payload.default_model_id, updated_by=admin.id)
    if KEY_WEB_SEARCH_BACKEND in fields and payload.web_search_backend is not None:
        await set_setting(
            db, KEY_WEB_SEARCH_BACKEND, payload.web_search_backend, updated_by=admin.id
        )
    if KEY_WEB_SEARCH_BASE_URL in fields:
        await set_setting(
            db,
            KEY_WEB_SEARCH_BASE_URL,
            (payload.web_search_base_url or "").strip(),
            updated_by=admin.id,
        )
    if "web_search_api_key" in fields:
        await set_web_search_api_key(
            db,
            payload.web_search_api_key,
            settings=settings,
            updated_by=admin.id,
        )
    if KEY_SANDBOX_CPU_LIMIT in fields and payload.sandbox_cpu_limit is not None:
        await set_setting(
            db, KEY_SANDBOX_CPU_LIMIT, float(payload.sandbox_cpu_limit), updated_by=admin.id
        )
    if KEY_SANDBOX_MEMORY_MB in fields and payload.sandbox_memory_mb is not None:
        await set_setting(
            db, KEY_SANDBOX_MEMORY_MB, int(payload.sandbox_memory_mb), updated_by=admin.id
        )
    if KEY_SANDBOX_TIMEOUT_SECONDS in fields and payload.sandbox_timeout_seconds is not None:
        await set_setting(
            db,
            KEY_SANDBOX_TIMEOUT_SECONDS,
            int(payload.sandbox_timeout_seconds),
            updated_by=admin.id,
        )
    if KEY_MEMORY_INJECTION_BUDGET in fields and payload.memory_injection_budget is not None:
        await set_setting(
            db,
            KEY_MEMORY_INJECTION_BUDGET,
            int(payload.memory_injection_budget),
            updated_by=admin.id,
        )
    if KEY_APPROVAL_TIMEOUT_SECONDS in fields and payload.approval_timeout_seconds is not None:
        await set_setting(
            db,
            KEY_APPROVAL_TIMEOUT_SECONDS,
            int(payload.approval_timeout_seconds),
            updated_by=admin.id,
        )

    await db.commit()
    values = await get_all_admin_settings(db)
    return AdminSettingsOut(**values)


@router.get("/health", response_model=AdminHealthOut)
async def admin_health(
    _admin: User = Depends(require_admin),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> AdminHealthOut:
    db_status, redis_status = await asyncio.gather(check_db(), check_redis())
    users_count = int((await db.execute(select(func.count()).select_from(User))).scalar_one())
    active_users_count = int(
        (
            await db.execute(select(func.count()).select_from(User).where(User.is_active.is_(True)))
        ).scalar_one()
    )
    providers_count = int(
        (await db.execute(select(func.count()).select_from(LLMProvider))).scalar_one()
    )
    bots_count = int((await db.execute(select(func.count()).select_from(Bot))).scalar_one())
    conversations_count = int(
        (await db.execute(select(func.count()).select_from(Conversation))).scalar_one()
    )
    healthy = db_status == "ok" and redis_status == "ok"
    return AdminHealthOut(
        status="ok" if healthy else "degraded",
        db=db_status,
        redis=redis_status,
        version=settings.app_version,
        users_count=users_count,
        active_users_count=active_users_count,
        providers_count=providers_count,
        bots_count=bots_count,
        conversations_count=conversations_count,
    )
