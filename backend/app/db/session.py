"""Async SQLAlchemy engine and session lifecycle helpers."""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_engine_url: str | None = None


def configure_db(database_url: str, *, engine: AsyncEngine | None = None) -> None:
    """Configure or override the active database engine and session factory."""
    global _engine, _session_factory, _engine_url
    if engine is not None:
        _engine = engine
        _engine_url = database_url
    else:
        connect_args = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        _engine = create_async_engine(
            database_url,
            pool_pre_ping=not database_url.startswith("sqlite"),
            connect_args=connect_args,
        )
        _engine_url = database_url
    _session_factory = async_sessionmaker(
        bind=_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    settings = get_settings()
    if _session_factory is None or _engine_url != settings.database_url:
        configure_db(settings.database_url)
    assert _session_factory is not None  # noqa: S101
    return _session_factory


def get_engine() -> AsyncEngine:
    settings = get_settings()
    if _engine is None or _engine_url != settings.database_url:
        configure_db(settings.database_url)
    assert _engine is not None  # noqa: S101
    return _engine


async def dispose_engine() -> None:
    global _engine, _session_factory, _engine_url
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
    _engine_url = None


async def get_db() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        yield session
