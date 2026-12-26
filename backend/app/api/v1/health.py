"""Liveness/readiness endpoint: checks PostgreSQL and Redis."""

import asyncio
import logging
from typing import Literal

import asyncpg
import redis.asyncio as aioredis
from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.core.config import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])

CheckResult = Literal["ok", "error"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    db: CheckResult
    redis: CheckResult
    version: str


def _asyncpg_dsn(database_url: str) -> str:
    """Convert a SQLAlchemy URL (postgresql+asyncpg://) into a plain asyncpg DSN."""
    return database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def check_db() -> CheckResult:
    settings = get_settings()
    conn: asyncpg.Connection | None = None
    try:
        async with asyncio.timeout(settings.health_check_timeout_seconds):
            conn = await asyncpg.connect(_asyncpg_dsn(settings.database_url))
            await conn.execute("SELECT 1")
        return "ok"
    except Exception as exc:  # noqa: BLE001 - any failure means the dependency is unavailable
        logger.warning("Database health check failed: %s", type(exc).__name__)
        return "error"
    finally:
        if conn is not None:
            try:
                await conn.close(timeout=1)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Ignoring error while closing DB connection: %s", type(exc).__name__)


async def check_redis() -> CheckResult:
    settings = get_settings()
    client = aioredis.from_url(
        settings.redis_url,
        socket_connect_timeout=settings.health_check_timeout_seconds,
        socket_timeout=settings.health_check_timeout_seconds,
    )
    try:
        async with asyncio.timeout(settings.health_check_timeout_seconds):
            await client.ping()
        return "ok"
    except Exception as exc:  # noqa: BLE001
        logger.warning("Redis health check failed: %s", type(exc).__name__)
        return "error"
    finally:
        try:
            await client.aclose()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Ignoring error while closing Redis client: %s", type(exc).__name__)


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness/readiness: checks DB and Redis",
    responses={503: {"model": HealthResponse, "description": "A dependency is unavailable"}},
)
async def health(response: Response) -> HealthResponse:
    settings = get_settings()
    db, redis_status = await asyncio.gather(check_db(), check_redis())
    healthy = db == "ok" and redis_status == "ok"
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if healthy else "degraded",
        db=db,
        redis=redis_status,
        version=settings.app_version,
    )
