"""Current-user profile endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.errors import AppError
from app.core.security import hash_password, verify_password
from app.db.base import utcnow
from app.db.models import User
from app.db.session import get_db
from app.schemas.auth import UpdateMeRequest, UserOut
from app.services.users import revoke_all_user_tokens

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
async def get_me(
    current_user: User = Depends(get_current_user),  # noqa: B008
) -> UserOut:
    return UserOut.model_validate(current_user)


@router.patch("/me", response_model=UserOut)
async def update_me(
    payload: UpdateMeRequest,
    current_user: User = Depends(get_current_user),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> UserOut:
    if payload.timezone is not None:
        current_user.timezone = payload.timezone.strip() or "UTC"

    if payload.new_password is not None:
        if not payload.current_password:
            raise AppError(
                422,
                "current_password is required when changing password.",
                "validation_error",
            )
        if not verify_password(payload.current_password, current_user.password_hash):
            raise AppError(401, "Current password is incorrect.", "invalid_credentials")
        current_user.password_hash = hash_password(payload.new_password)
        current_user.must_change_password = False
        await revoke_all_user_tokens(db, current_user.id)

    current_user.updated_at = utcnow()
    await db.commit()
    await db.refresh(current_user)
    return UserOut.model_validate(current_user)
