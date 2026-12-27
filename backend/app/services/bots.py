"""Custom bot CRUD, duplication, provider validation, and deletion semantics."""

import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import Bot, Conversation, ConversationParticipant, User
from app.schemas.bots import BotCreateRequest, BotUpdateRequest, EnabledTools
from app.services.providers import get_visible_provider


async def list_bots(db: AsyncSession, *, user: User) -> list[Bot]:
    result = await db.execute(
        select(Bot)
        .where(Bot.user_id == user.id)
        .order_by(Bot.is_default.desc(), Bot.created_at.asc())
    )
    return list(result.scalars().all())


async def get_owned_bot(db: AsyncSession, *, bot_id: uuid.UUID, user: User) -> Bot:
    result = await db.execute(select(Bot).where(Bot.id == bot_id, Bot.user_id == user.id))
    bot = result.scalar_one_or_none()
    if bot is None:
        raise AppError(404, "Bot not found.", "not_found")
    return bot


async def _validate_enabled_tools(
    db: AsyncSession,
    *,
    enabled_tools: EnabledTools,
    user: User,
    self_bot_id: uuid.UUID | None = None,
) -> dict:
    """Validate delegation allowlist IDs belong to the same user and exclude self."""
    raw_ids = list(dict.fromkeys(enabled_tools.delegation_allowed_bot_ids))
    if self_bot_id is not None and self_bot_id in raw_ids:
        raise AppError(
            422,
            "A bot cannot include itself in delegation_allowed_bot_ids.",
            "invalid_delegation_allowlist",
        )
    if raw_ids:
        res = await db.execute(select(Bot.id).where(Bot.id.in_(raw_ids), Bot.user_id == user.id))
        found = set(res.scalars().all())
        if len(found) != len(raw_ids):
            raise AppError(
                404,
                "One or more bots in delegation_allowed_bot_ids were not found.",
                "not_found",
            )
    dumped = enabled_tools.model_dump(mode="json")
    dumped["delegation_allowed_bot_ids"] = [str(bid) for bid in raw_ids]
    return dumped


async def create_bot(
    db: AsyncSession,
    *,
    payload: BotCreateRequest,
    user: User,
    commit: bool = True,
) -> Bot:
    if payload.provider_id is not None:
        await get_visible_provider(db, provider_id=payload.provider_id, user=user)
    validated_tools = await _validate_enabled_tools(
        db, enabled_tools=payload.enabled_tools, user=user
    )

    now = utcnow()
    bot = Bot(
        id=uuid.uuid4(),
        user_id=user.id,
        name=payload.name.strip(),
        description=payload.description,
        avatar_icon=payload.avatar_icon,
        system_prompt=payload.system_prompt,
        provider_id=payload.provider_id,
        model_id=payload.model_id.strip() if payload.model_id else None,
        temperature=payload.temperature,
        enabled_tools=validated_tools,
        execution_policy=payload.execution_policy,
        is_default=False,
        created_at=now,
        updated_at=now,
    )
    db.add(bot)
    if commit:
        await db.commit()
        await db.refresh(bot)
    else:
        await db.flush()
    return bot


async def update_bot(
    db: AsyncSession,
    *,
    bot_id: uuid.UUID,
    payload: BotUpdateRequest,
    user: User,
) -> Bot:
    bot = await get_owned_bot(db, bot_id=bot_id, user=user)
    fields = payload.model_fields_set

    if "name" in fields and payload.name is not None:
        bot.name = payload.name.strip()
    if "description" in fields:
        bot.description = payload.description
    if "avatar_icon" in fields:
        bot.avatar_icon = payload.avatar_icon
    if "system_prompt" in fields and payload.system_prompt is not None:
        bot.system_prompt = payload.system_prompt
    if "provider_id" in fields:
        if payload.provider_id is not None:
            await get_visible_provider(db, provider_id=payload.provider_id, user=user)
        bot.provider_id = payload.provider_id
    if "model_id" in fields:
        bot.model_id = payload.model_id.strip() if payload.model_id else None
    if "temperature" in fields and payload.temperature is not None:
        bot.temperature = payload.temperature
    if "enabled_tools" in fields and payload.enabled_tools is not None:
        # Merge omitted enabled_tools keys from existing config rather than wiping (§16.4 #4).
        existing_cfg = dict(bot.enabled_tools or {})
        patch_fields = payload.enabled_tools.model_fields_set
        merged_raw = {
            "memory": existing_cfg.get("memory", False),
            "shell": existing_cfg.get("shell", False),
            "web_search": existing_cfg.get("web_search", False),
            "mcp_server_ids": list(existing_cfg.get("mcp_server_ids", [])),
            "delegation": existing_cfg.get("delegation", False),
            "delegation_allowed_bot_ids": list(existing_cfg.get("delegation_allowed_bot_ids", [])),
        }
        patch_dump = payload.enabled_tools.model_dump(mode="json")
        for key in patch_fields:
            if key in merged_raw:
                merged_raw[key] = patch_dump[key]
        merged_model = EnabledTools.model_validate(merged_raw)
        bot.enabled_tools = await _validate_enabled_tools(
            db,
            enabled_tools=merged_model,
            user=user,
            self_bot_id=bot.id,
        )
    if "execution_policy" in fields and payload.execution_policy is not None:
        bot.execution_policy = payload.execution_policy

    bot.updated_at = utcnow()
    await db.commit()
    await db.refresh(bot)
    return bot


async def duplicate_bot(
    db: AsyncSession,
    *,
    bot_id: uuid.UUID,
    user: User,
) -> Bot:
    source = await get_owned_bot(db, bot_id=bot_id, user=user)
    now = utcnow()
    copy_name = f"{source.name} (copy)"
    if len(copy_name) > 120:
        copy_name = f"{source.name[:113]} (copy)"

    clone_id = uuid.uuid4()
    cloned_tools = dict(source.enabled_tools or {})
    if isinstance(cloned_tools.get("delegation_allowed_bot_ids"), list):
        cloned_tools["delegation_allowed_bot_ids"] = [
            str(bid)
            for bid in cloned_tools["delegation_allowed_bot_ids"]
            if str(bid) != str(clone_id)
        ]

    clone = Bot(
        id=clone_id,
        user_id=user.id,
        name=copy_name,
        description=source.description,
        avatar_icon=source.avatar_icon,
        system_prompt=source.system_prompt,
        provider_id=source.provider_id,
        model_id=source.model_id,
        temperature=source.temperature,
        enabled_tools=cloned_tools,
        execution_policy=source.execution_policy,
        is_default=False,
        created_at=now,
        updated_at=now,
    )
    db.add(clone)
    await db.commit()
    await db.refresh(clone)
    return clone


async def delete_bot(
    db: AsyncSession,
    *,
    bot_id: uuid.UUID,
    user: User,
    conversations_action: str = "archive",
) -> None:
    bot = await get_owned_bot(db, bot_id=bot_id, user=user)
    if bot.is_default:
        raise AppError(409, "The default bot cannot be deleted.", "default_bot_undeletable")

    if conversations_action == "delete":
        await db.execute(
            delete(Conversation).where(
                Conversation.bot_id == bot.id,
                Conversation.user_id == user.id,
            )
        )
    else:
        await db.execute(
            update(Conversation)
            .where(Conversation.bot_id == bot.id, Conversation.user_id == user.id)
            .values(bot_id=None, is_archived=True, updated_at=utcnow())
        )

    await db.execute(
        delete(ConversationParticipant).where(ConversationParticipant.bot_id == bot.id)
    )

    # §17.3: promote lowest-position remaining participant when leader is deleted.
    coord_rooms_res = await db.execute(
        select(Conversation).where(
            Conversation.user_id == user.id,
            Conversation.kind == "room",
            Conversation.coordinator_bot_id == bot.id,
        )
    )
    for room in coord_rooms_res.scalars().all():
        rem_res = await db.execute(
            select(ConversationParticipant.bot_id)
            .join(Bot, Bot.id == ConversationParticipant.bot_id)
            .where(
                ConversationParticipant.conversation_id == room.id,
                ConversationParticipant.bot_id != bot.id,
                Bot.user_id == user.id,
            )
            .order_by(
                ConversationParticipant.position.asc(),
                ConversationParticipant.created_at.asc(),
            )
        )
        remaining = list(rem_res.scalars().all())
        room.coordinator_bot_id = remaining[0] if remaining else None
        room.updated_at = utcnow()

    await db.delete(bot)
    await db.commit()
