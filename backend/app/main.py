"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1 import api_router
from app.core.config import get_settings, validate_security_settings
from app.core.errors import register_exception_handlers
from app.core.rate_limit import AuthRateLimitMiddleware, close_redis_client
from app.db.session import dispose_engine, get_session_factory
from app.services.chat import wait_for_all_streams
from app.services.delegation import wait_for_all_delegation_tasks
from app.services.rooms import wait_for_all_room_runs
from app.services.routines import start_scheduler, stop_scheduler
from app.services.users import seed_initial_admin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    validate_security_settings(settings)

    if settings.has_admin_seed:
        factory = get_session_factory()
        async with factory() as session:
            try:
                await seed_initial_admin(session, settings)
            except Exception as exc:  # noqa: BLE001
                logger.error("Failed to seed initial admin: %s", type(exc).__name__)
                raise

    start_scheduler(settings)
    try:
        yield
    finally:
        await stop_scheduler()
        await wait_for_all_room_runs()
        await wait_for_all_streams()
        await wait_for_all_delegation_tasks()
    await close_redis_client()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url="/api/v1/redoc",
        lifespan=lifespan,
    )

    register_exception_handlers(app)
    app.add_middleware(AuthRateLimitMiddleware)

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
