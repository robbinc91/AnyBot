from app.api.v1 import health as health_module


def _stub(result: str):
    async def _check():
        return result

    return _check


async def test_health_ok(client, monkeypatch):
    monkeypatch.setattr(health_module, "check_db", _stub("ok"))
    monkeypatch.setattr(health_module, "check_redis", _stub("ok"))

    resp = await client.get("/api/v1/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["redis"] == "ok"
    assert isinstance(body["version"], str) and body["version"]


async def test_health_degraded_when_dependency_down(client, monkeypatch):
    monkeypatch.setattr(health_module, "check_db", _stub("ok"))
    monkeypatch.setattr(health_module, "check_redis", _stub("error"))

    resp = await client.get("/api/v1/health")

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["db"] == "ok"
    assert body["redis"] == "error"


async def test_health_reports_unreachable_dependencies(client, monkeypatch):
    # Point at closed local ports so the real checks run and fail fast.
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", "postgresql+asyncpg://u:p@127.0.0.1:1/none")
    monkeypatch.setattr(settings, "redis_url", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(settings, "health_check_timeout_seconds", 1.0)

    resp = await client.get("/api/v1/health")

    assert resp.status_code == 503
    assert resp.json()["db"] == "error"
    assert resp.json()["redis"] == "error"


async def test_openapi_served_under_api_v1(client):
    resp = await client.get("/api/v1/openapi.json")

    assert resp.status_code == 200
    assert "/api/v1/health" in resp.json()["paths"]
