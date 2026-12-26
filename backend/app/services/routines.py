"""Scheduled routines CRUD, schedule calculation, overlap-safe runner & leader scheduler."""

import asyncio
import hashlib
import logging
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter
from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import Bot, Conversation, Routine, RoutineRun, User
from app.db.session import get_engine, get_session_factory
from app.schemas.routines import (
    RoutineCreateRequest,
    RoutineOut,
    RoutineRunOut,
    RoutineUpdateRequest,
)

logger = logging.getLogger(__name__)

# Stable Postgres advisory lock ID for single-leader scheduler election.
SCHEDULER_LEADER_LOCK_ID = 7_421_001_001
MIN_INTERVAL_SECONDS = 10
MAX_OUTPUT_SUMMARY_CHARS = 500

_INTERVAL_RE = re.compile(r"^\s*(\d+)\s*([smhd]?)\s*$", re.IGNORECASE)
_UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}

# In-process overlap tracking (works on SQLite and complements Postgres advisory locks).
_running_routines: set[uuid.UUID] = set()
_active_routine_tasks: set[asyncio.Task[Any]] = set()
_scheduler_task: asyncio.Task[None] | None = None


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _routine_advisory_lock_id(routine_id: uuid.UUID) -> int:
    digest = hashlib.blake2b(routine_id.bytes, digest_size=8).digest()
    # Keep positive signed 63-bit integer for Postgres bigint advisory locks.
    return int.from_bytes(digest, "big") & 0x7FFF_FFFF_FFFF_FFFF


def validate_timezone(tz_name: str) -> ZoneInfo:
    cleaned = (tz_name or "UTC").strip()
    try:
        return ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise AppError(422, f"Invalid IANA timezone: '{cleaned}'.", "invalid_timezone") from exc


def parse_schedule_expr(
    schedule_type: str,
    schedule_expr: str,
    timezone_name: str,
) -> tuple[str | None, int | None, datetime | None]:
    """Validate and normalize schedule_expr -> (cron_expr, interval_seconds, run_at_utc)."""
    tz = validate_timezone(timezone_name)
    expr = (schedule_expr or "").strip()
    if not expr:
        raise AppError(422, "schedule_expr must not be empty.", "validation_error")

    if schedule_type == "cron":
        fields = expr.split()
        if len(fields) != 5:
            raise AppError(
                422,
                "Cron expressions must have exactly 5 fields (minute hour dom month dow).",
                "invalid_schedule",
            )
        if not croniter.is_valid(expr):
            raise AppError(422, f"Invalid cron expression: '{expr}'.", "invalid_schedule")
        return expr, None, None

    if schedule_type == "interval":
        match = _INTERVAL_RE.match(expr)
        if not match:
            raise AppError(
                422,
                "Interval must be positive seconds or a duration like '30s', '15m', '2h', '1d'.",
                "invalid_schedule",
            )
        amount = int(match.group(1))
        unit = match.group(2).lower()
        seconds = amount * _UNIT_SECONDS[unit]
        if seconds < MIN_INTERVAL_SECONDS:
            raise AppError(
                422,
                f"Interval must be at least {MIN_INTERVAL_SECONDS} seconds.",
                "invalid_schedule",
            )
        return None, seconds, None

    if schedule_type == "once":
        iso_candidate = expr[:-1] + "+00:00" if expr.endswith("Z") else expr
        try:
            dt = datetime.fromisoformat(iso_candidate)
        except ValueError as exc:
            raise AppError(
                422,
                "One-off schedule must be a valid ISO-8601 datetime.",
                "invalid_schedule",
            ) from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return None, None, dt.astimezone(UTC)

    raise AppError(422, f"Unsupported schedule_type: '{schedule_type}'.", "invalid_schedule")


def compute_next_run_at(
    *,
    schedule_type: str,
    cron_expr: str | None,
    interval_seconds: int | None,
    run_at: datetime | None,
    timezone_name: str,
    after: datetime | None = None,
    initial: bool = False,
) -> datetime | None:
    """Compute next UTC execution time strictly in the future (prevents catch-up storms)."""
    base_utc = _ensure_utc(after) or utcnow()

    if schedule_type == "cron":
        if not cron_expr:
            return None
        tz = validate_timezone(timezone_name)
        local_base = base_utc.astimezone(tz)
        itr = croniter(cron_expr, local_base)
        next_local = itr.get_next(datetime)
        if next_local.tzinfo is None:
            next_local = next_local.replace(tzinfo=tz)
        return next_local.astimezone(UTC)

    if schedule_type == "interval":
        if not interval_seconds or interval_seconds <= 0:
            return None
        return base_utc + timedelta(seconds=interval_seconds)

    if schedule_type == "once":
        if not initial:
            return None
        return _ensure_utc(run_at)

    return None


def _format_schedule_expr(routine: Routine) -> str:
    if routine.schedule_type == "cron":
        return routine.cron_expr or ""
    if routine.schedule_type == "interval":
        return str(routine.interval_seconds or 0)
    if routine.schedule_type == "once":
        run_at = _ensure_utc(routine.run_at)
        return run_at.isoformat() if run_at else ""
    return ""


def to_routine_out(routine: Routine, *, last_status: str | None = None) -> RoutineOut:
    return RoutineOut(
        id=routine.id,
        user_id=routine.user_id,
        bot_id=routine.bot_id,
        name=routine.name,
        prompt=routine.prompt,
        schedule_type=routine.schedule_type,  # type: ignore[arg-type]
        schedule_expr=_format_schedule_expr(routine),
        timezone=routine.timezone,
        delivery_mode=routine.delivery,  # type: ignore[arg-type]
        conversation_id=routine.target_conversation_id,
        is_paused=routine.is_paused,
        next_run_at=_ensure_utc(routine.next_run_at),
        last_run_at=_ensure_utc(routine.last_run_at),
        last_status=last_status,
        created_at=_ensure_utc(routine.created_at) or utcnow(),
        updated_at=_ensure_utc(routine.updated_at) or utcnow(),
    )


def to_routine_run_out(run: RoutineRun) -> RoutineRunOut:
    return RoutineRunOut(
        id=run.id,
        routine_id=run.routine_id,
        conversation_id=run.conversation_id,
        message_id=run.message_id,
        status=run.status,
        started_at=_ensure_utc(run.started_at) or utcnow(),
        finished_at=_ensure_utc(run.finished_at),
        duration_ms=run.duration_ms,
        output_summary=run.output_summary,
        error_message=run.error,
    )


async def _latest_statuses_for_routines(
    db: AsyncSession, routine_ids: list[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not routine_ids:
        return {}
    res = await db.execute(
        select(RoutineRun.routine_id, RoutineRun.status)
        .where(RoutineRun.routine_id.in_(routine_ids))
        .order_by(RoutineRun.routine_id, desc(RoutineRun.started_at))
    )
    latest: dict[uuid.UUID, str] = {}
    for rid, st in res.all():
        if rid not in latest:
            latest[rid] = st
    return latest


async def get_owned_routine(db: AsyncSession, *, routine_id: uuid.UUID, user: User) -> Routine:
    """Fetch a routine owned by user. Strict 404 isolation even for Admins."""
    res = await db.execute(
        select(Routine).where(Routine.id == routine_id, Routine.user_id == user.id)
    )
    routine = res.scalar_one_or_none()
    if routine is None:
        raise AppError(404, "Routine not found.", "not_found")
    return routine


async def _validate_owned_bot(db: AsyncSession, *, bot_id: uuid.UUID, user_id: uuid.UUID) -> Bot:
    res = await db.execute(select(Bot).where(Bot.id == bot_id, Bot.user_id == user_id))
    bot = res.scalar_one_or_none()
    if bot is None:
        raise AppError(404, "Bot not found.", "not_found")
    return bot


async def _validate_owned_conversation(
    db: AsyncSession, *, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> Conversation:
    res = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
    )
    conv = res.scalar_one_or_none()
    if conv is None:
        raise AppError(404, "Conversation not found.", "not_found")
    return conv


async def list_routines(
    db: AsyncSession,
    *,
    user: User,
    bot_id: uuid.UUID | None = None,
    status_filter: str | None = None,
) -> list[RoutineOut]:
    stmt = select(Routine).where(Routine.user_id == user.id)
    if bot_id is not None:
        stmt = stmt.where(Routine.bot_id == bot_id)
    if status_filter == "paused":
        stmt = stmt.where(Routine.is_paused.is_(True))
    elif status_filter == "active":
        stmt = stmt.where(Routine.is_paused.is_(False))
    stmt = stmt.order_by(desc(Routine.updated_at))
    routines = list((await db.execute(stmt)).scalars().all())
    statuses = await _latest_statuses_for_routines(db, [r.id for r in routines])
    return [to_routine_out(r, last_status=statuses.get(r.id)) for r in routines]


async def get_routine_out(db: AsyncSession, *, routine_id: uuid.UUID, user: User) -> RoutineOut:
    routine = await get_owned_routine(db, routine_id=routine_id, user=user)
    statuses = await _latest_statuses_for_routines(db, [routine.id])
    return to_routine_out(routine, last_status=statuses.get(routine.id))


async def create_routine(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    payload: RoutineCreateRequest,
) -> Routine:
    await _validate_owned_bot(db, bot_id=payload.bot_id, user_id=user_id)
    if payload.delivery_mode == "existing":
        if payload.conversation_id is None:
            raise AppError(
                422,
                "conversation_id is required when delivery_mode is 'existing'.",
                "validation_error",
            )
        await _validate_owned_conversation(
            db, conversation_id=payload.conversation_id, user_id=user_id
        )
    elif payload.conversation_id is not None:
        await _validate_owned_conversation(
            db, conversation_id=payload.conversation_id, user_id=user_id
        )

    tz_name = payload.timezone.strip()
    cron_expr, interval_seconds, run_at = parse_schedule_expr(
        payload.schedule_type, payload.schedule_expr, tz_name
    )
    now = utcnow()
    next_run = compute_next_run_at(
        schedule_type=payload.schedule_type,
        cron_expr=cron_expr,
        interval_seconds=interval_seconds,
        run_at=run_at,
        timezone_name=tz_name,
        after=now,
        initial=True,
    )
    routine = Routine(
        id=uuid.uuid4(),
        user_id=user_id,
        bot_id=payload.bot_id,
        name=payload.name.strip(),
        prompt=payload.prompt.strip(),
        schedule_type=payload.schedule_type,
        cron_expr=cron_expr,
        interval_seconds=interval_seconds,
        run_at=run_at,
        timezone=tz_name,
        delivery=payload.delivery_mode,
        target_conversation_id=payload.conversation_id,
        is_paused=False,
        next_run_at=next_run,
        last_run_at=None,
        created_at=now,
        updated_at=now,
    )
    db.add(routine)
    await db.commit()
    await db.refresh(routine)
    return routine


async def update_routine(
    db: AsyncSession,
    *,
    routine_id: uuid.UUID,
    user: User,
    payload: RoutineUpdateRequest,
) -> Routine:
    routine = await get_owned_routine(db, routine_id=routine_id, user=user)
    fields = payload.model_fields_set

    if "bot_id" in fields and payload.bot_id is not None:
        await _validate_owned_bot(db, bot_id=payload.bot_id, user_id=user.id)
        routine.bot_id = payload.bot_id
    if "name" in fields and payload.name is not None:
        routine.name = payload.name.strip()
    if "prompt" in fields and payload.prompt is not None:
        routine.prompt = payload.prompt.strip()
    if "delivery_mode" in fields and payload.delivery_mode is not None:
        routine.delivery = payload.delivery_mode
    if "conversation_id" in fields:
        if payload.conversation_id is not None:
            await _validate_owned_conversation(
                db, conversation_id=payload.conversation_id, user_id=user.id
            )
        routine.target_conversation_id = payload.conversation_id
    if routine.delivery == "existing" and routine.target_conversation_id is None:
        raise AppError(
            422,
            "conversation_id is required when delivery_mode is 'existing'.",
            "validation_error",
        )

    schedule_changed = False
    new_type = routine.schedule_type
    new_expr = _format_schedule_expr(routine)
    new_tz = routine.timezone

    if "schedule_type" in fields and payload.schedule_type is not None:
        new_type = payload.schedule_type
        schedule_changed = True
    if "schedule_expr" in fields and payload.schedule_expr is not None:
        new_expr = payload.schedule_expr
        schedule_changed = True
    if "timezone" in fields and payload.timezone is not None:
        new_tz = payload.timezone.strip()
        schedule_changed = True

    if schedule_changed:
        cron_expr, interval_seconds, run_at = parse_schedule_expr(new_type, new_expr, new_tz)
        routine.schedule_type = new_type
        routine.cron_expr = cron_expr
        routine.interval_seconds = interval_seconds
        routine.run_at = run_at
        routine.timezone = new_tz
        routine.next_run_at = compute_next_run_at(
            schedule_type=new_type,
            cron_expr=cron_expr,
            interval_seconds=interval_seconds,
            run_at=run_at,
            timezone_name=new_tz,
            after=utcnow(),
            initial=True,
        )

    if "is_paused" in fields and payload.is_paused is not None:
        was_paused = routine.is_paused
        routine.is_paused = bool(payload.is_paused)
        if was_paused and not routine.is_paused:
            now = utcnow()
            nxt = _ensure_utc(routine.next_run_at)
            if (nxt is None or nxt <= now) and routine.schedule_type != "once":
                routine.next_run_at = compute_next_run_at(
                    schedule_type=routine.schedule_type,
                    cron_expr=routine.cron_expr,
                    interval_seconds=routine.interval_seconds,
                    run_at=routine.run_at,
                    timezone_name=routine.timezone,
                    after=now,
                    initial=False,
                )

    routine.updated_at = utcnow()
    await db.commit()
    await db.refresh(routine)
    return routine


async def delete_routine(db: AsyncSession, *, routine_id: uuid.UUID, user: User) -> None:
    routine = await get_owned_routine(db, routine_id=routine_id, user=user)
    await db.delete(routine)
    await db.commit()


async def pause_routine(db: AsyncSession, *, routine_id: uuid.UUID, user: User) -> Routine:
    routine = await get_owned_routine(db, routine_id=routine_id, user=user)
    routine.is_paused = True
    routine.updated_at = utcnow()
    await db.commit()
    await db.refresh(routine)
    return routine


async def resume_routine(db: AsyncSession, *, routine_id: uuid.UUID, user: User) -> Routine:
    routine = await get_owned_routine(db, routine_id=routine_id, user=user)
    routine.is_paused = False
    now = utcnow()
    nxt = _ensure_utc(routine.next_run_at)
    if (nxt is None or nxt <= now) and routine.schedule_type != "once":
        routine.next_run_at = compute_next_run_at(
            schedule_type=routine.schedule_type,
            cron_expr=routine.cron_expr,
            interval_seconds=routine.interval_seconds,
            run_at=routine.run_at,
            timezone_name=routine.timezone,
            after=now,
            initial=False,
        )
    routine.updated_at = now
    await db.commit()
    await db.refresh(routine)
    return routine


async def list_routine_runs(
    db: AsyncSession,
    *,
    routine_id: uuid.UUID,
    user: User,
    limit: int = 50,
) -> list[RoutineRunOut]:
    await get_owned_routine(db, routine_id=routine_id, user=user)
    res = await db.execute(
        select(RoutineRun)
        .where(RoutineRun.routine_id == routine_id, RoutineRun.user_id == user.id)
        .order_by(desc(RoutineRun.started_at))
        .limit(limit)
    )
    return [to_routine_run_out(r) for r in res.scalars().all()]


async def _open_autocommit_connection(engine: Any) -> Any:
    """Open a Postgres connection in AUTOCOMMIT mode so advisory locks hold no open transaction."""
    raw_conn = await engine.connect()
    try:
        return await raw_conn.execution_options(isolation_level="AUTOCOMMIT")
    except Exception:
        await raw_conn.close()
        raise


async def _try_acquire_routine_lock(routine_id: uuid.UUID) -> tuple[bool, Any]:
    """Acquire per-routine overlap lock (Postgres advisory lock + in-process guard)."""
    if routine_id in _running_routines:
        return False, None
    _running_routines.add(routine_id)

    engine = get_engine()
    if engine.dialect.name == "postgresql":
        lock_id = _routine_advisory_lock_id(routine_id)
        conn = await _open_autocommit_connection(engine)
        try:
            got = (
                await conn.execute(
                    text("SELECT pg_try_advisory_lock(:lid)"),
                    {"lid": lock_id},
                )
            ).scalar()
            if not got:
                await conn.close()
                _running_routines.discard(routine_id)
                return False, None
            return True, (conn, lock_id)
        except Exception:
            await conn.close()
            _running_routines.discard(routine_id)
            raise
    return True, None


async def _release_routine_lock(routine_id: uuid.UUID, pg_handle: Any) -> None:
    try:
        if pg_handle is not None:
            conn, lock_id = pg_handle
            try:
                await conn.execute(
                    text("SELECT pg_advisory_unlock(:lid)"),
                    {"lid": lock_id},
                )
            finally:
                await conn.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Advisory unlock error for routine %s: %s", routine_id, type(exc).__name__)
    finally:
        _running_routines.discard(routine_id)


async def _resolve_target_conversation(db: AsyncSession, routine: Routine) -> Conversation:
    if routine.delivery == "existing" and routine.target_conversation_id is not None:
        res = await db.execute(
            select(Conversation).where(
                Conversation.id == routine.target_conversation_id,
                Conversation.user_id == routine.user_id,
            )
        )
        conv = res.scalar_one_or_none()
        if conv is not None and not conv.is_archived:
            return conv

    now = utcnow()
    conv = Conversation(
        id=uuid.uuid4(),
        user_id=routine.user_id,
        bot_id=routine.bot_id,
        title=f"Routine: {routine.name}"[:120],
        kind="routine",
        is_archived=False,
        last_message_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(conv)
    await db.flush()
    return conv


async def _record_skipped_run(
    db: AsyncSession,
    *,
    routine: Routine,
    trigger: str,
    reason: str,
) -> RoutineRun:
    now = utcnow()
    run = RoutineRun(
        id=uuid.uuid4(),
        routine_id=routine.id,
        user_id=routine.user_id,
        trigger=trigger,
        status="skipped",
        started_at=now,
        finished_at=now,
        duration_ms=0,
        error=reason,
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)
    return run


async def _execute_claimed_run(
    *,
    run_id: uuid.UUID,
    routine_id: uuid.UUID,
    settings: Settings,
    pg_handle: Any,
) -> None:
    """Execute a pre-created running RoutineRun inside headless agent runtime."""
    from app.services.chat import run_headless_chat_turn

    t0 = time.monotonic()
    factory = get_session_factory()
    try:
        async with factory() as db:
            run = (
                await db.execute(select(RoutineRun).where(RoutineRun.id == run_id))
            ).scalar_one_or_none()
            routine = (
                await db.execute(select(Routine).where(Routine.id == routine_id))
            ).scalar_one_or_none()
            if run is None or routine is None:
                return

            owner = (
                await db.execute(select(User).where(User.id == routine.user_id))
            ).scalar_one_or_none()
            if owner is None or not owner.is_active:
                now = utcnow()
                run.status = "skipped"
                run.finished_at = now
                run.duration_ms = 0
                run.error = "Routine owner is inactive."
                await db.commit()
                return

            bot = (
                await db.execute(
                    select(Bot).where(Bot.id == routine.bot_id, Bot.user_id == owner.id)
                )
            ).scalar_one_or_none()
            if bot is None:
                now = utcnow()
                run.status = "failed"
                run.finished_at = now
                run.duration_ms = int((time.monotonic() - t0) * 1000)
                run.error = "Target bot no longer exists."
                routine.last_run_at = now
                await db.commit()
                return

            conv = await _resolve_target_conversation(db, routine)
            run.conversation_id = conv.id
            await db.commit()
            await db.refresh(conv)

            assistant_msg, err = await run_headless_chat_turn(
                db,
                user=owner,
                bot=bot,
                conversation=conv,
                prompt=routine.prompt,
                settings=settings,
            )
            finished = utcnow()
            duration_ms = int((time.monotonic() - t0) * 1000)
            run.finished_at = finished
            run.duration_ms = duration_ms
            if assistant_msg is not None:
                run.message_id = assistant_msg.id
                summary = (assistant_msg.content or "").strip()
                run.output_summary = summary[:MAX_OUTPUT_SUMMARY_CHARS] if summary else None
            if err or (assistant_msg is not None and assistant_msg.status == "error"):
                run.status = "failed"
                run.error = err or (assistant_msg.error if assistant_msg else "Execution failed.")
            else:
                run.status = "success"
                run.error = None
            routine.last_run_at = finished
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Routine %s run %s failed: %s", routine_id, run_id, type(exc).__name__)
        try:
            async with factory() as err_db:
                run = (
                    await err_db.execute(select(RoutineRun).where(RoutineRun.id == run_id))
                ).scalar_one_or_none()
                routine = (
                    await err_db.execute(select(Routine).where(Routine.id == routine_id))
                ).scalar_one_or_none()
                now = utcnow()
                if run is not None:
                    run.status = "failed"
                    run.finished_at = now
                    run.duration_ms = int((time.monotonic() - t0) * 1000)
                    run.error = f"Routine execution failed: {type(exc).__name__}."
                if routine is not None:
                    routine.last_run_at = now
                await err_db.commit()
        except Exception as persist_exc:  # noqa: BLE001
            logger.debug("Could not persist routine failure: %s", type(persist_exc).__name__)
    finally:
        await _release_routine_lock(routine_id, pg_handle)


async def trigger_manual_run(
    db: AsyncSession,
    *,
    routine_id: uuid.UUID,
    user: User,
    settings: Settings,
) -> RoutineRunOut:
    """Manually trigger a routine (works even when paused, keeping is_paused unchanged)."""
    routine = await get_owned_routine(db, routine_id=routine_id, user=user)
    if not user.is_active:
        skipped = await _record_skipped_run(
            db, routine=routine, trigger="manual", reason="Owner account is inactive."
        )
        return to_routine_run_out(skipped)

    locked, pg_handle = await _try_acquire_routine_lock(routine.id)
    if not locked:
        skipped = await _record_skipped_run(
            db, routine=routine, trigger="manual", reason="Previous run still in progress."
        )
        return to_routine_run_out(skipped)

    now = utcnow()
    run = RoutineRun(
        id=uuid.uuid4(),
        routine_id=routine.id,
        user_id=user.id,
        trigger="manual",
        status="running",
        started_at=now,
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    task = asyncio.create_task(
        _execute_claimed_run(
            run_id=run.id,
            routine_id=routine.id,
            settings=settings,
            pg_handle=pg_handle,
        )
    )
    _active_routine_tasks.add(task)
    task.add_done_callback(_active_routine_tasks.discard)
    return to_routine_run_out(run)


async def wait_for_all_routine_runs() -> None:
    """Wait for all active background routine executions (used on shutdown and in tests)."""
    tasks = list(_active_routine_tasks)
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def run_scheduler_tick(settings: Settings, *, now: datetime | None = None) -> int:
    """Find due routines, advance next_run_at (no catch-up storm), and execute each once.

    Returns the number of due routines claimed (executed or skipped).
    """
    tick_now = _ensure_utc(now) or utcnow()
    factory = get_session_factory()
    claimed_jobs: list[tuple[uuid.UUID, uuid.UUID, Any]] = []

    async with factory() as db:
        is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"
        stmt = select(Routine).where(
            Routine.is_paused.is_(False),
            Routine.next_run_at.is_not(None),
            Routine.next_run_at <= tick_now,
        )
        if is_pg:
            stmt = stmt.with_for_update(skip_locked=True)

        due_routines = list((await db.execute(stmt)).scalars().all())
        for routine in due_routines:
            # Advance next_run_at strictly into the future FIRST so a missed schedule runs once.
            routine.next_run_at = compute_next_run_at(
                schedule_type=routine.schedule_type,
                cron_expr=routine.cron_expr,
                interval_seconds=routine.interval_seconds,
                run_at=routine.run_at,
                timezone_name=routine.timezone,
                after=tick_now,
                initial=False,
            )
            routine.updated_at = tick_now

            owner = (
                await db.execute(select(User).where(User.id == routine.user_id))
            ).scalar_one_or_none()
            if owner is None or not owner.is_active:
                skipped = RoutineRun(
                    id=uuid.uuid4(),
                    routine_id=routine.id,
                    user_id=routine.user_id,
                    trigger="schedule",
                    status="skipped",
                    started_at=tick_now,
                    finished_at=tick_now,
                    duration_ms=0,
                    error="Routine owner is inactive.",
                )
                db.add(skipped)
                continue

            locked, pg_handle = await _try_acquire_routine_lock(routine.id)
            if not locked:
                skipped = RoutineRun(
                    id=uuid.uuid4(),
                    routine_id=routine.id,
                    user_id=routine.user_id,
                    trigger="schedule",
                    status="skipped",
                    started_at=tick_now,
                    finished_at=tick_now,
                    duration_ms=0,
                    error="Previous run still in progress.",
                )
                db.add(skipped)
                continue

            run = RoutineRun(
                id=uuid.uuid4(),
                routine_id=routine.id,
                user_id=routine.user_id,
                trigger="schedule",
                status="running",
                started_at=tick_now,
            )
            db.add(run)
            claimed_jobs.append((run.id, routine.id, pg_handle))

        await db.commit()

    for run_id, routine_id, pg_handle in claimed_jobs:
        task = asyncio.create_task(
            _execute_claimed_run(
                run_id=run_id,
                routine_id=routine_id,
                settings=settings,
                pg_handle=pg_handle,
            )
        )
        _active_routine_tasks.add(task)
        task.add_done_callback(_active_routine_tasks.discard)

    return len(claimed_jobs)


async def _scheduler_loop(settings: Settings) -> None:
    """Single-leader background scheduler loop using Postgres session advisory lock."""
    interval = max(1.0, float(settings.scheduler_poll_seconds))
    engine = get_engine()
    is_pg = engine.dialect.name == "postgresql"
    leader_conn = None
    holds_leader_lock = False

    try:
        while True:
            try:
                is_leader = True
                if is_pg:
                    if leader_conn is None or leader_conn.closed:
                        leader_conn = await _open_autocommit_connection(engine)
                        holds_leader_lock = False
                    if not holds_leader_lock:
                        got = (
                            await leader_conn.execute(
                                text("SELECT pg_try_advisory_lock(:lid)"),
                                {"lid": SCHEDULER_LEADER_LOCK_ID},
                            )
                        ).scalar()
                        holds_leader_lock = bool(got)
                    is_leader = holds_leader_lock
                if is_leader:
                    await run_scheduler_tick(settings)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("Scheduler tick error: %s", type(exc).__name__)
                holds_leader_lock = False
                if leader_conn is not None:
                    try:
                        await leader_conn.close()
                    except Exception as close_exc:  # noqa: BLE001
                        logger.debug("Leader connection close error: %s", type(close_exc).__name__)
                    leader_conn = None
            await asyncio.sleep(interval)
    finally:
        if leader_conn is not None:
            if holds_leader_lock:
                try:
                    await leader_conn.execute(
                        text("SELECT pg_advisory_unlock(:lid)"),
                        {"lid": SCHEDULER_LEADER_LOCK_ID},
                    )
                except Exception as unlock_exc:  # noqa: BLE001
                    logger.debug("Leader unlock error: %s", type(unlock_exc).__name__)
            try:
                await leader_conn.close()
            except Exception as close_exc:  # noqa: BLE001
                logger.debug("Leader connection close error: %s", type(close_exc).__name__)


def start_scheduler(settings: Settings) -> None:
    global _scheduler_task
    if not settings.scheduler_enabled:
        return
    if _scheduler_task is not None and not _scheduler_task.done():
        return
    _scheduler_task = asyncio.create_task(_scheduler_loop(settings))


async def stop_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task is not None:
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except asyncio.CancelledError:
            pass
        _scheduler_task = None
    await wait_for_all_routine_runs()
