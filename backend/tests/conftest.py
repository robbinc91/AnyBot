"""Shared pytest fixtures: isolated async SQLite DB, fake Redis, test settings."""

import base64
import ipaddress
from pathlib import Path

import fakeredis.aioredis
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core import rate_limit as rate_limit_module
from app.core import ssrf as ssrf_module
from app.core.config import Settings, get_settings
from app.core.rate_limit import reset_fallback_limiter, set_redis_client
from app.db import session as db_session_module
from app.db.base import Base
from app.db.session import configure_db, dispose_engine
from app.main import create_app
from app.services.chat import wait_for_all_streams
from app.services.delegation import wait_for_all_delegation_tasks
from app.services.mcp_client import (
    set_mcp_resolver_override,
    set_mcp_stdio_attach_override,
    set_mcp_transport_override,
)
from app.services.providers import clear_models_cache, set_transport_override
from app.services.rooms import wait_for_all_room_runs
from app.services.routines import wait_for_all_routine_runs
from app.services.sandbox import set_docker_transport_override

TEST_JWT_SECRET = "test-jwt-secret-key-at-least-32-bytes-long!"
TEST_MASTER_KEY_BYTES = b"\x01" * 32
TEST_MASTER_KEY_B64 = base64.b64encode(TEST_MASTER_KEY_BYTES).decode("ascii")

_MOCK_PUBLIC_HOSTS = {
    "api.openai.com": [ipaddress.ip_address("93.184.216.34")],
    "api.anthropic.com": [ipaddress.ip_address("93.184.216.34")],
    "api.x.ai": [ipaddress.ip_address("93.184.216.34")],
    "example.com": [ipaddress.ip_address("93.184.216.34")],
}


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "test_anybot.db"
    return Settings(
        database_url=f"sqlite+aiosqlite:///{db_file}",
        redis_url="redis://127.0.0.1:1/0",
        jwt_secret=TEST_JWT_SECRET,
        master_encryption_key=TEST_MASTER_KEY_B64,
        access_token_ttl_minutes=15,
        refresh_token_ttl_days=30,
        auth_rate_limit_attempts=10,
        auth_rate_limit_window_seconds=60,
        trusted_proxy_ips="127.0.0.1,::1,10.0.0.0/8",
        public_url="http://localhost:8080",
        cors_origins="http://localhost:5173",
        provider_models_cache_ttl_seconds=60,
        uploads_dir=str(tmp_path / "uploads"),
        workspaces_dir=str(tmp_path / "workspaces"),
        sandbox_mode="mock",
        scheduler_enabled=False,
    )


@pytest.fixture(autouse=True)
def mock_public_cloud_dns(monkeypatch: pytest.MonkeyPatch):
    """Ensure mock cloud LLM hostnames resolve to a public IP in offline/sandboxed DNS."""
    orig_resolve = ssrf_module._default_sync_resolve

    def _resolve(host: str, port: int):
        if host in _MOCK_PUBLIC_HOSTS:
            return _MOCK_PUBLIC_HOSTS[host]
        return orig_resolve(host, port)

    monkeypatch.setattr(ssrf_module, "_default_sync_resolve", _resolve)


@pytest.fixture
async def fake_redis():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    set_redis_client(client)
    reset_fallback_limiter()
    yield client
    await client.aclose()
    set_redis_client(None)
    reset_fallback_limiter()


@pytest.fixture
async def app_instance(test_settings: Settings, fake_redis, monkeypatch: pytest.MonkeyPatch):
    engine = create_async_engine(
        test_settings.database_url,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    configure_db(test_settings.database_url, engine=engine)
    clear_models_cache()
    set_transport_override(None)

    monkeypatch.setattr(db_session_module, "get_settings", lambda: test_settings)
    monkeypatch.setattr(rate_limit_module, "get_settings", lambda: test_settings)

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings

    yield app

    app.dependency_overrides.clear()
    clear_models_cache()
    set_transport_override(None)
    set_mcp_transport_override(None)
    set_mcp_resolver_override(None)
    set_mcp_stdio_attach_override(None)
    set_docker_transport_override(None)
    await wait_for_all_routine_runs()
    await wait_for_all_room_runs()
    await wait_for_all_streams()
    await wait_for_all_delegation_tasks()
    await dispose_engine()


@pytest.fixture
async def db_session(app_instance) -> AsyncSession:
    from app.db.session import get_session_factory

    factory = get_session_factory()
    async with factory() as session:
        yield session


@pytest.fixture
async def client(app_instance):
    transport = ASGITransport(app=app_instance, client=("127.0.0.1", 50000))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def setup_admin(
    client: AsyncClient,
    *,
    email: str = "admin@example.test",
    username: str = "admin",
    password: str = "StrongPass123!",
) -> dict:
    resp = await client.post(
        "/api/v1/auth/setup",
        json={"email": email, "username": username, "password": password},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def create_and_login_user(
    client: AsyncClient,
    admin_token: str,
    *,
    email: str,
    username: str,
    password: str = "UserPass123!",
    role: str = "user",
) -> dict:
    create_resp = await client.post(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"email": email, "username": username, "password": password, "role": role},
    )
    assert create_resp.status_code == 201, create_resp.text
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"login": email, "password": password},
    )
    assert login_resp.status_code == 200, login_resp.text
    return login_resp.json()
