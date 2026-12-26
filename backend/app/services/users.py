"""User lifecycle helpers: creation with default bot, seeding, token revocation."""

import logging
import uuid

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import hash_password
from app.db.base import utcnow
from app.db.models import Bot, RefreshToken, User

logger = logging.getLogger(__name__)


async def create_user_with_default_bot(
    db: AsyncSession,
    *,
    email: str,
    username: str,
    password: str,
    role: str = "user",
    timezone: str = "UTC",
    must_change_password: bool = False,
) -> User:
    """Create a user and their default general-purpose bot (AC-3.2)."""
    now = utcnow()
    user = User(
        id=uuid.uuid4(),
        email=email.strip().lower(),
        username=username.strip(),
        password_hash=hash_password(password),
        role=role,
        is_active=True,
        must_change_password=must_change_password,
        timezone=timezone.strip() or "UTC",
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    await db.flush()

    default_bot = Bot(
        id=uuid.uuid4(),
        user_id=user.id,
        name="AnyBot",
        description="Your default general-purpose assistant.",
        avatar_icon="sparkles",
        system_prompt="You are AnyBot, a helpful, concise, and accurate assistant.",
        temperature=0.7,
        enabled_tools={
            "memory": False,
            "shell": False,
            "web_search": False,
            "mcp_server_ids": [],
        },
        execution_policy="safe_reads_auto",
        is_default=True,
        created_at=now,
        updated_at=now,
    )
    db.add(default_bot)
    await db.flush()
    return user


async def find_user_by_identifier(
    db: AsyncSession,
    *,
    email: str,
    username: str,
) -> User | None:
    result = await db.execute(
        select(User).where(
            or_(
                func.lower(User.email) == email.strip().lower(),
                func.lower(User.username) == username.strip().lower(),
            )
        )
    )
    return result.scalar_one_or_none()


async def find_user_by_login(db: AsyncSession, login: str) -> User | None:
    normalized = login.strip().lower()
    if not normalized:
        return None
    result = await db.execute(
        select(User).where(
            or_(
                func.lower(User.email) == normalized,
                func.lower(User.username) == normalized,
            )
        )
    )
    return result.scalar_one_or_none()


async def count_users(db: AsyncSession) -> int:
    result = await db.execute(select(func.count()).select_from(User))
    return int(result.scalar_one())


async def revoke_all_user_tokens(db: AsyncSession, user_id: uuid.UUID) -> None:
    now = utcnow()
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def seed_initial_admin(db: AsyncSession, settings: Settings) -> bool:
    """Seed the first Admin from env vars if set and zero users exist (AC-1.1)."""
    if not settings.has_admin_seed:
        return False
    if len(settings.admin_password) < 8:
        logger.warning("Skipping ADMIN_* seed: ADMIN_PASSWORD must be at least 8 characters.")
        return False
    if await count_users(db) > 0:
        return False
    await create_user_with_default_bot(
        db,
        email=settings.admin_email,
        username=settings.admin_username,
        password=settings.admin_password,
        role="admin",
    )
    await db.commit()
    logger.info("Seeded initial admin user from environment variables.")
    return True
