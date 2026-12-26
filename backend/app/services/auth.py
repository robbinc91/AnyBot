"""Authentication service: setup, register, login, token rotation, logout, password change."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    needs_password_rehash,
    verify_dummy_password,
    verify_password,
)
from app.db.base import utcnow
from app.db.models import RefreshToken, User
from app.services.settings import is_registration_allowed
from app.services.users import (
    count_users,
    create_user_with_default_bot,
    find_user_by_identifier,
    find_user_by_login,
    revoke_all_user_tokens,
)

# Constant advisory lock key for serializing first-run setup across PostgreSQL workers.
_SETUP_ADVISORY_LOCK_ID = 728_391_042
# In-process lock serializing concurrent setup calls on SQLite (tests).
_setup_local_lock = asyncio.Lock()


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def issue_token_pair(
    db: AsyncSession,
    user: User,
    settings: Settings,
    *,
    user_agent: str | None = None,
    family_id: uuid.UUID | None = None,
) -> tuple[str, str, int, RefreshToken]:
    access_token, expires_in = create_access_token(user.id, user.role, settings)
    raw_refresh = generate_refresh_token()
    token_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        family_id=family_id or uuid.uuid4(),
        expires_at=utcnow() + timedelta(days=settings.refresh_token_ttl_days),
        user_agent=(user_agent[:512] if user_agent else None),
    )
    db.add(token_row)
    await db.flush()
    return access_token, raw_refresh, expires_in, token_row


async def setup_first_admin(
    db: AsyncSession,
    *,
    email: str,
    username: str,
    password: str,
    timezone: str,
    settings: Settings,
    user_agent: str | None = None,
) -> tuple[User, str, str, int]:
    """Create the initial Admin account atomically while the users table is empty."""
    dialect = db.get_bind().dialect.name if db.bind else ""
    async with _setup_local_lock:
        if dialect == "postgresql":
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {"key": _SETUP_ADVISORY_LOCK_ID},
            )
        if await count_users(db) > 0:
            await db.rollback()
            raise AppError(409, "Initial setup has already been completed.", "already_initialized")

        user = await create_user_with_default_bot(
            db,
            email=email,
            username=username,
            password=password,
            role="admin",
            timezone=timezone,
        )
        access_token, raw_refresh, expires_in, _ = await issue_token_pair(
            db, user, settings, user_agent=user_agent
        )
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise AppError(
                409, "Initial setup has already been completed.", "already_initialized"
            ) from exc
        await db.refresh(user)
        return user, access_token, raw_refresh, expires_in


async def register_user(
    db: AsyncSession,
    *,
    email: str,
    username: str,
    password: str,
    timezone: str,
    settings: Settings,
    user_agent: str | None = None,
) -> tuple[User, str, str, int]:
    if not await is_registration_allowed(db):
        raise AppError(403, "Public registration is disabled.", "registration_disabled")

    existing = await find_user_by_identifier(db, email=email, username=username)
    if existing is not None:
        raise AppError(409, "An account with that email or username already exists.", "conflict")

    user = await create_user_with_default_bot(
        db,
        email=email,
        username=username,
        password=password,
        role="user",
        timezone=timezone,
    )
    access_token, raw_refresh, expires_in, _ = await issue_token_pair(
        db, user, settings, user_agent=user_agent
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError(
            409, "An account with that email or username already exists.", "conflict"
        ) from exc
    await db.refresh(user)
    return user, access_token, raw_refresh, expires_in


async def authenticate_user(
    db: AsyncSession,
    *,
    login: str,
    password: str,
    settings: Settings,
    user_agent: str | None = None,
) -> tuple[User, str, str, int]:
    user = await find_user_by_login(db, login)
    if user is None:
        verify_dummy_password(password)
        raise AppError(401, "Invalid credentials.", "invalid_credentials")

    if not verify_password(password, user.password_hash):
        raise AppError(401, "Invalid credentials.", "invalid_credentials")

    if not user.is_active:
        raise AppError(403, "Account is disabled.", "account_disabled")

    if needs_password_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    user.last_login_at = utcnow()
    access_token, raw_refresh, expires_in, _ = await issue_token_pair(
        db, user, settings, user_agent=user_agent
    )
    await db.commit()
    await db.refresh(user)
    return user, access_token, raw_refresh, expires_in


async def rotate_refresh_token(
    db: AsyncSession,
    *,
    raw_refresh_token: str,
    settings: Settings,
    user_agent: str | None = None,
) -> tuple[User, str, str, int]:
    token_hash = hash_refresh_token(raw_refresh_token)
    result = await db.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    token_row = result.scalar_one_or_none()
    if token_row is None:
        raise AppError(401, "Invalid refresh token.", "invalid_refresh_token")

    now = utcnow()
    if token_row.revoked_at is not None:
        # Reuse of a rotated/revoked token invalidates the entire rotation family.
        await db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == token_row.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await db.commit()
        raise AppError(401, "Refresh token has been revoked.", "refresh_token_reused")

    if _as_utc(token_row.expires_at) <= now:
        token_row.revoked_at = now
        await db.commit()
        raise AppError(401, "Refresh token has expired.", "refresh_token_expired")

    user_res = await db.execute(select(User).where(User.id == token_row.user_id))
    user = user_res.scalar_one_or_none()
    if user is None or not user.is_active:
        await revoke_all_user_tokens(db, token_row.user_id)
        await db.commit()
        raise AppError(401, "Account is inactive or unavailable.", "account_disabled")

    # Atomically claim the refresh token so concurrent requests cannot double-rotate it.
    claim_res = await db.execute(
        update(RefreshToken)
        .where(RefreshToken.id == token_row.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    if claim_res.rowcount != 1:
        await db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == token_row.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await db.commit()
        raise AppError(401, "Refresh token has been revoked.", "refresh_token_reused")

    access_token, new_raw_refresh, expires_in, new_row = await issue_token_pair(
        db,
        user,
        settings,
        user_agent=user_agent,
        family_id=token_row.family_id,
    )
    await db.execute(
        update(RefreshToken).where(RefreshToken.id == token_row.id).values(replaced_by=new_row.id)
    )
    await db.commit()
    await db.refresh(user)
    return user, access_token, new_raw_refresh, expires_in


async def revoke_refresh_token(db: AsyncSession, raw_refresh_token: str | None) -> None:
    if not raw_refresh_token:
        return
    token_hash = hash_refresh_token(raw_refresh_token)
    result = await db.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    token_row = result.scalar_one_or_none()
    if token_row is not None and token_row.revoked_at is None:
        token_row.revoked_at = utcnow()
        await db.commit()


async def change_user_password(
    db: AsyncSession,
    *,
    user: User,
    current_password: str,
    new_password: str,
    settings: Settings,
    user_agent: str | None = None,
) -> tuple[User, str, str, int]:
    if not verify_password(current_password, user.password_hash):
        raise AppError(401, "Current password is incorrect.", "invalid_credentials")

    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    user.updated_at = utcnow()
    await revoke_all_user_tokens(db, user.id)
    access_token, raw_refresh, expires_in, _ = await issue_token_pair(
        db, user, settings, user_agent=user_agent
    )
    await db.commit()
    await db.refresh(user)
    return user, access_token, raw_refresh, expires_in
