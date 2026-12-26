"""Shared FastAPI dependencies for authentication, authorization, and tenant isolation."""

import uuid

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import decode_access_token
from app.db.models import User
from app.db.session import get_db

_bearer = HTTPBearer(auto_error=False)


async def get_current_user_allow_pw_change(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> User:
    """Validate Bearer JWT and return the active user (allows must_change_password=True)."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AppError(401, "Authentication required.", "unauthorized")

    try:
        claims = decode_access_token(credentials.credentials, settings)
    except ValueError as exc:
        raise AppError(401, "Invalid or expired access token.", "invalid_token") from exc

    result = await db.execute(select(User).where(User.id == claims.user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise AppError(401, "Invalid or expired access token.", "invalid_token")
    if not user.is_active:
        raise AppError(401, "Account is disabled.", "account_disabled")
    return user


async def get_current_user(
    user: User = Depends(get_current_user_allow_pw_change),  # noqa: B008
) -> User:
    """Require an authenticated active user who has no pending forced password change."""
    if user.must_change_password:
        raise AppError(
            403,
            "Password change required before accessing this resource.",
            "password_change_required",
        )
    return user


async def require_admin(
    user: User = Depends(get_current_user),  # noqa: B008
) -> User:
    """Require an authenticated active Admin user."""
    if user.role != "admin":
        raise AppError(403, "Admin privileges required.", "admin_required")
    return user


def assert_owns_resource(owner_user_id: uuid.UUID, current_user: User) -> None:
    """Enforce strict tenant isolation: cross-user access returns 404."""
    if owner_user_id != current_user.id:
        raise AppError(404, "Resource not found.", "not_found")
