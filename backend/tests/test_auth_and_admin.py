"""Tests for Auth, Admin, JWTs, Refresh Rotation, Default Bot, and Rate Limiting."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.config import Settings, validate_security_settings
from app.core.rate_limit import reset_fallback_limiter, set_redis_client
from app.core.security import hash_refresh_token
from app.db.models import Bot, RefreshToken, User
from app.services.users import seed_initial_admin
from tests.conftest import TEST_JWT_SECRET, create_and_login_user, setup_admin


async def test_setup_status_and_initial_setup(client, db_session):
    status_before = await client.get("/api/v1/auth/setup-status")
    assert status_before.status_code == 200
    assert status_before.json() == {"needs_setup": True, "allow_registration": False}

    # Short password rejected with 422 without leaking password value.
    bad = await client.post(
        "/api/v1/auth/setup",
        json={"email": "admin@example.test", "username": "admin", "password": "pw123"},
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "validation_error"
    assert "pw123" not in bad.text

    data = await setup_admin(client)
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == 900
    assert data["user"]["role"] == "admin"
    assert "password_hash" not in data["user"]
    assert "password" not in data["user"]

    # Default bot auto-created (AC-3.2).
    bots = (await db_session.execute(select(Bot))).scalars().all()
    assert len(bots) == 1
    assert bots[0].is_default is True
    assert str(bots[0].user_id) == data["user"]["id"]

    status_after = await client.get("/api/v1/auth/setup-status")
    assert status_after.json() == {"needs_setup": False, "allow_registration": False}

    # Second setup fails with 409.
    dup = await client.post(
        "/api/v1/auth/setup",
        json={
            "email": "second@example.test",
            "username": "second",
            "password": "AnotherPassword1!",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == "already_initialized"


async def test_concurrent_setup_creates_only_one_admin(app_instance, db_session):
    transport = ASGITransport(app=app_instance, client=("127.0.0.1", 50001))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        results = await asyncio.gather(
            *[
                c.post(
                    "/api/v1/auth/setup",
                    json={
                        "email": f"admin{i}@example.test",
                        "username": f"admin{i}",
                        "password": "StrongPassword1!",
                    },
                )
                for i in range(5)
            ]
        )

    statuses = sorted(r.status_code for r in results)
    assert statuses == [201, 409, 409, 409, 409]
    count = (await db_session.execute(select(func.count()).select_from(User))).scalar_one()
    assert count == 1


async def test_env_admin_seeding_idempotent(test_settings: Settings, db_session):
    seeded_settings = test_settings.model_copy(
        update={
            "admin_email": "seed@example.test",
            "admin_username": "seedadmin",
            "admin_password": "SeedPassword123!",
        }
    )
    created = await seed_initial_admin(db_session, seeded_settings)
    assert created is True

    user = (await db_session.execute(select(User))).scalar_one()
    assert user.role == "admin"
    assert user.email == "seed@example.test"
    assert user.password_hash.startswith("$argon2id$")

    bots = (await db_session.execute(select(Bot).where(Bot.user_id == user.id))).scalars().all()
    assert len(bots) == 1 and bots[0].is_default is True

    # Re-running seed when users already exist does nothing.
    different_settings = seeded_settings.model_copy(
        update={
            "admin_email": "other@example.test",
            "admin_username": "otheradmin",
            "admin_password": "OtherPassword123!",
        }
    )
    assert await seed_initial_admin(db_session, different_settings) is False
    count = (await db_session.execute(select(func.count()).select_from(User))).scalar_one()
    assert count == 1


async def test_login_jwt_argon2id_and_no_secret_leak(client, db_session, caplog):
    caplog.set_level(logging.DEBUG)
    await setup_admin(client)

    # Case-insensitive email login works.
    r1 = await client.post(
        "/api/v1/auth/login",
        json={"login": "Admin@Example.Test", "password": "StrongPass123!"},
    )
    assert r1.status_code == 200
    cookie_header = r1.headers.get("set-cookie", "")
    assert "HttpOnly" in cookie_header
    assert "SameSite=lax" in cookie_header or "SameSite=Lax" in cookie_header
    assert "Path=/api/v1/auth" in cookie_header

    # Username login works.
    r2 = await client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": "StrongPass123!"},
    )
    assert r2.status_code == 200

    # Wrong password and unknown user return identical generic 401.
    wrong_pw = await client.post(
        "/api/v1/auth/login",
        json={"login": "admin@example.test", "password": "WrongPassword!"},
    )
    unknown = await client.post(
        "/api/v1/auth/login",
        json={"login": "nobody@example.test", "password": "WrongPassword!"},
    )
    assert wrong_pw.status_code == 401
    assert unknown.status_code == 401
    assert wrong_pw.json() == unknown.json()

    # Check Argon2id hash prefix & last_login_at populated.
    user = (await db_session.execute(select(User))).scalar_one()
    assert user.password_hash.startswith("$argon2id$")
    assert user.last_login_at is not None

    # Verify JWT claims & signature.
    access = r1.json()["access_token"]
    claims = jwt.decode(access, TEST_JWT_SECRET, algorithms=["HS256"])
    assert claims["sub"] == str(user.id)
    assert claims["role"] == "admin"
    assert claims["exp"] - claims["iat"] == 900
    assert "jti" in claims

    # Reject tampered / wrong-secret / expired / alg=none tokens.
    expired = jwt.encode(
        {
            "sub": str(user.id),
            "role": "admin",
            "iat": int((datetime.now(UTC) - timedelta(hours=2)).timestamp()),
            "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
            "jti": uuid.uuid4().hex,
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
    wrong_sig = jwt.encode(
        {
            "sub": str(user.id),
            "role": "admin",
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=15)).timestamp()),
            "jti": uuid.uuid4().hex,
        },
        "other-secret-that-is-definitely-not-valid!",
        algorithm="HS256",
    )
    alg_none = jwt.encode(
        {"sub": str(user.id), "role": "admin", "iat": 1, "exp": 9999999999, "jti": "x"},
        "",
        algorithm="none",
    )
    for bad_token in (expired, wrong_sig, alg_none, "not-a-jwt"):
        resp = await client.get(
            "/api/v1/users/me", headers={"Authorization": f"Bearer {bad_token}"}
        )
        assert resp.status_code == 401

    # No plaintext password or tokens in captured logs.
    log_text = caplog.text
    assert "StrongPass123!" not in log_text
    assert "WrongPassword!" not in log_text
    assert access not in log_text
    assert r1.json()["refresh_token"] not in log_text


async def test_refresh_rotation_reuse_detection_cookie_and_body(client, db_session):
    setup_data = await setup_admin(client)
    r1 = setup_data["refresh_token"]

    # Confirm DB stores only SHA-256 hash, never raw token.
    row1 = (
        await db_session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(r1))
        )
    ).scalar_one()
    assert row1.token_hash != r1

    # 1. Cookie-based refresh (PWA flow, empty request body).
    ref1 = await client.post("/api/v1/auth/refresh")
    assert ref1.status_code == 200
    r2 = ref1.json()["refresh_token"]
    assert r2 != r1

    # 2. JSON body refresh fallback (native client flow).
    ref2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": r2})
    assert ref2.status_code == 200
    r3 = ref2.json()["refresh_token"]
    assert r3 != r2

    # 3. Reuse of already-rotated R1 triggers family revocation -> R3 also rejected!
    reused = await client.post("/api/v1/auth/refresh", json={"refresh_token": r1})
    assert reused.status_code == 401
    assert reused.json()["code"] == "refresh_token_reused"

    after_reuse = await client.post("/api/v1/auth/refresh", json={"refresh_token": r3})
    assert after_reuse.status_code == 401

    # 4. Logout revokes token & clears cookie.
    login = await client.post(
        "/api/v1/auth/login",
        json={"login": "admin@example.test", "password": "StrongPass123!"},
    )
    r4 = login.json()["refresh_token"]
    logout = await client.post("/api/v1/auth/logout", json={"refresh_token": r4})
    assert logout.status_code == 200
    assert logout.json() == {"ok": True}
    after_logout = await client.post("/api/v1/auth/refresh", json={"refresh_token": r4})
    assert after_logout.status_code == 401


async def test_registration_toggle_and_default_bot(client, db_session):
    admin = await setup_admin(client)
    admin_hdr = {"Authorization": f"Bearer {admin['access_token']}"}

    # Disabled by default.
    blocked = await client.post(
        "/api/v1/auth/register",
        json={"email": "new@example.test", "username": "newuser", "password": "UserPass123!"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "registration_disabled"

    # Admin enables registration.
    patch = await client.patch(
        "/api/v1/admin/settings",
        headers=admin_hdr,
        json={"allow_registration": True},
    )
    assert patch.status_code == 200
    assert patch.json()["allow_registration"] is True

    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "new@example.test", "username": "newuser", "password": "UserPass123!"},
    )
    assert reg.status_code == 201
    assert reg.json()["user"]["role"] == "user"

    user_id = uuid.UUID(reg.json()["user"]["id"])
    bots = (await db_session.execute(select(Bot).where(Bot.user_id == user_id))).scalars().all()
    assert len(bots) == 1 and bots[0].is_default is True


async def test_admin_crud_disable_reset_and_must_change_password(client, db_session):
    admin = await setup_admin(client)
    admin_hdr = {"Authorization": f"Bearer {admin['access_token']}"}

    user_data = await create_and_login_user(
        client,
        admin["access_token"],
        email="alice@example.test",
        username="alice",
        password="AlicePassword1!",
    )
    alice_id = user_data["user"]["id"]
    alice_hdr = {"Authorization": f"Bearer {user_data['access_token']}"}

    # Default bot created for admin-created user.
    bots = (
        (await db_session.execute(select(Bot).where(Bot.user_id == uuid.UUID(alice_id))))
        .scalars()
        .all()
    )
    assert len(bots) == 1 and bots[0].is_default is True

    # Duplicate email/username -> 409.
    dup = await client.post(
        "/api/v1/admin/users",
        headers=admin_hdr,
        json={"email": "ALICE@example.test", "username": "alice2", "password": "Password123!"},
    )
    assert dup.status_code == 409

    # Standard user cannot access any admin endpoint -> 403.
    for method, path, body in [
        ("GET", "/api/v1/admin/users", None),
        (
            "POST",
            "/api/v1/admin/users",
            {"email": "x@e.test", "username": "xx", "password": "Password123!"},
        ),  # noqa: E501
        ("PATCH", f"/api/v1/admin/users/{alice_id}", {"is_active": False}),
        (
            "POST",
            f"/api/v1/admin/users/{alice_id}/reset-password",
            {"new_password": "Password123!"},
        ),  # noqa: E501
        ("GET", "/api/v1/admin/settings", None),
        ("PATCH", "/api/v1/admin/settings", {"allow_registration": True}),
        ("GET", "/api/v1/admin/health", None),
    ]:
        resp = await client.request(method, path, headers=alice_hdr, json=body)
        assert resp.status_code == 403, f"{method} {path} returned {resp.status_code}"

    # Unauthenticated -> 401.
    assert (await client.get("/api/v1/admin/users")).status_code == 401

    # Admin cannot disable or demote self -> 400.
    assert (
        await client.patch(
            f"/api/v1/admin/users/{admin['user']['id']}",
            headers=admin_hdr,
            json={"is_active": False},
        )
    ).status_code == 400
    assert (
        await client.patch(
            f"/api/v1/admin/users/{admin['user']['id']}",
            headers=admin_hdr,
            json={"role": "user"},
        )
    ).status_code == 400

    # Admin resets Alice's password -> revokes tokens & sets must_change_password=True.
    reset = await client.post(
        f"/api/v1/admin/users/{alice_id}/reset-password",
        headers=admin_hdr,
        json={"new_password": "TempPassword123!"},
    )
    assert reset.status_code == 200
    assert reset.json()["must_change_password"] is True

    # Old refresh token rejected.
    assert (
        await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": user_data["refresh_token"]},
        )
    ).status_code == 401

    # Login with temp password succeeds, exposes must_change_password on /auth/me.
    temp_login = await client.post(
        "/api/v1/auth/login",
        json={"login": "alice@example.test", "password": "TempPassword123!"},
    )
    assert temp_login.status_code == 200
    temp_hdr = {"Authorization": f"Bearer {temp_login.json()['access_token']}"}

    auth_me = await client.get("/api/v1/auth/me", headers=temp_hdr)
    assert auth_me.status_code == 200
    assert auth_me.json()["must_change_password"] is True

    # Non-auth endpoints blocked with 403 {"code": "password_change_required"}.
    for path in ("/api/v1/users/me", "/api/v1/providers"):
        blocked = await client.get(path, headers=temp_hdr)
        assert blocked.status_code == 403
        assert blocked.json()["code"] == "password_change_required"

    # Change password clears flag and unlocks endpoints.
    changed = await client.post(
        "/api/v1/auth/change-password",
        headers=temp_hdr,
        json={"current_password": "TempPassword123!", "new_password": "FinalPassword123!"},
    )
    assert changed.status_code == 200
    assert changed.json()["user"]["must_change_password"] is False
    new_hdr = {"Authorization": f"Bearer {changed.json()['access_token']}"}
    assert (await client.get("/api/v1/users/me", headers=new_hdr)).status_code == 200

    # Update timezone & own password via PATCH /users/me.
    patch_me = await client.patch(
        "/api/v1/users/me",
        headers=new_hdr,
        json={"timezone": "America/Havana"},
    )
    assert patch_me.status_code == 200
    assert patch_me.json()["timezone"] == "America/Havana"

    # Disable Alice -> rejects login, active access token, and refresh token.
    disable = await client.patch(
        f"/api/v1/admin/users/{alice_id}",
        headers=admin_hdr,
        json={"is_active": False},
    )
    assert disable.status_code == 200
    assert disable.json()["is_active"] is False
    assert (await client.get("/api/v1/users/me", headers=new_hdr)).status_code == 401
    assert (
        await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": changed.json()["refresh_token"]},
        )
    ).status_code == 401
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"login": "alice@example.test", "password": "FinalPassword123!"},
        )
    ).status_code == 403

    # Re-enable Alice -> can log in again.
    reenable = await client.patch(
        f"/api/v1/admin/users/{alice_id}",
        headers=admin_hdr,
        json={"is_active": True},
    )
    assert reenable.status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"login": "alice@example.test", "password": "FinalPassword123!"},
        )
    ).status_code == 200

    # Admin list & health endpoints.
    users_list = await client.get("/api/v1/admin/users", headers=admin_hdr)
    assert users_list.status_code == 200
    users_payload = users_list.json()
    assert isinstance(users_payload, list)
    assert len(users_payload) == 2
    for u in users_payload:
        assert "password_hash" not in u

    admin_health = await client.get("/api/v1/admin/health", headers=admin_hdr)
    assert admin_health.status_code == 200
    assert admin_health.json()["users_count"] == 2
    assert admin_health.json()["bots_count"] == 2


async def test_rate_limiting_trusted_proxy_and_redis_fallback(app_instance):
    # Direct peer is a trusted proxy (127.0.0.1); X-Real-IP is honored.
    trusted_transport = ASGITransport(app=app_instance, client=("127.0.0.1", 50010))
    async with AsyncClient(transport=trusted_transport, base_url="http://test") as c:
        for i in range(10):
            r = await c.post(
                "/api/v1/auth/login",
                headers={"X-Real-IP": "203.0.113.10"},
                json={"login": "noone@example.test", "password": "WrongPassword1!"},
            )
            assert r.status_code == 401, f"Attempt {i + 1} failed: {r.status_code}"

        # 11th request from same IP -> 429 with Retry-After.
        blocked = await c.post(
            "/api/v1/auth/login",
            headers={"X-Real-IP": "203.0.113.10"},
            json={"login": "noone@example.test", "password": "WrongPassword1!"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["code"] == "rate_limited"
        assert int(blocked.headers["Retry-After"]) >= 1

        # Different client IP via X-Real-IP is NOT blocked.
        other_ip = await c.post(
            "/api/v1/auth/login",
            headers={"X-Real-IP": "203.0.113.99"},
            json={"login": "noone@example.test", "password": "WrongPassword1!"},
        )
        assert other_ip.status_code == 401

    # Untrusted peer cannot spoof X-Real-IP.
    untrusted_transport = ASGITransport(app=app_instance, client=("198.51.100.5", 50011))
    async with AsyncClient(transport=untrusted_transport, base_url="http://test") as c:
        for i in range(10):
            r = await c.post(
                "/api/v1/auth/register",
                headers={"X-Real-IP": f"198.51.100.{50 + i}"},
                json={"email": "x@e.test", "username": "xx", "password": "Password123!"},
            )
            assert r.status_code == 403
        spoofed = await c.post(
            "/api/v1/auth/register",
            headers={"X-Real-IP": "198.51.100.250"},
            json={"email": "x@e.test", "username": "xx", "password": "Password123!"},
        )
        assert spoofed.status_code == 429

    # Redis outage -> falls back to in-process limiter (never fails open).
    class BrokenRedis:
        def pipeline(self, transaction=True):
            raise ConnectionError("redis down")

    set_redis_client(BrokenRedis())
    reset_fallback_limiter()
    async with AsyncClient(transport=trusted_transport, base_url="http://test") as c:
        for _ in range(10):
            r = await c.post(
                "/api/v1/auth/setup",
                headers={"X-Real-IP": "203.0.113.77"},
                json={
                    "email": "admin@example.test",
                    "username": "admin",
                    "password": "StrongPassword1!",
                },
            )
            assert r.status_code in (201, 409)
        blocked_fb = await c.post(
            "/api/v1/auth/setup",
            headers={"X-Real-IP": "203.0.113.77"},
            json={
                "email": "admin@example.test",
                "username": "admin",
                "password": "StrongPassword1!",
            },
        )
        assert blocked_fb.status_code == 429


def test_validate_security_settings_fails_fast(test_settings: Settings):
    validate_security_settings(test_settings)

    for bad_jwt in ("", "change-me", "too-short"):
        try:
            validate_security_settings(test_settings.model_copy(update={"jwt_secret": bad_jwt}))
            raise AssertionError("Expected RuntimeError for invalid JWT_SECRET")
        except RuntimeError:
            pass

    for bad_key in ("", "change-me-base64-32-bytes", "not-base64!!!", "c2hvcnQ="):
        try:
            validate_security_settings(
                test_settings.model_copy(update={"master_encryption_key": bad_key})
            )
            raise AssertionError("Expected RuntimeError for invalid MASTER_ENCRYPTION_KEY")
        except RuntimeError:
            pass


async def test_auth_rate_limit_counts_validation_and_malformed_json_errors(app_instance):
    """BUG-002 regression: 422 Pydantic & invalid-JSON requests must count toward rate limit."""
    trusted_transport = ASGITransport(app=app_instance, client=("127.0.0.1", 50020))
    cases = [
        ("/api/v1/auth/login", "203.0.113.101", {"bad": 1}),
        (
            "/api/v1/auth/register",
            "203.0.113.102",
            {"email": "bad@x.local", "username": "u", "password": "pw"},
        ),
        ("/api/v1/auth/setup", "203.0.113.103", {"bad": 1}),
    ]
    async with AsyncClient(transport=trusted_transport, base_url="http://test") as c:
        for path, ip, body in cases:
            for _ in range(10):
                r = await c.post(path, headers={"X-Real-IP": ip}, json=body)
                assert r.status_code == 422, f"{path}: expected 422, got {r.status_code}"
            for _ in range(5):
                blocked = await c.post(path, headers={"X-Real-IP": ip}, json=body)
                assert blocked.status_code == 429, (
                    f"{path}: expected 429, got {blocked.status_code}"
                )
                assert blocked.json()["code"] == "rate_limited"
                assert int(blocked.headers["Retry-After"]) >= 1

        # Raw malformed JSON (fails before Pydantic validation) is also counted.
        bad_json_ip = "203.0.113.104"
        for _ in range(10):
            r = await c.post(
                "/api/v1/auth/login",
                headers={"X-Real-IP": bad_json_ip, "Content-Type": "application/json"},
                content=b"{not-valid-json",
            )
            assert r.status_code == 422
        blocked_json = await c.post(
            "/api/v1/auth/login",
            headers={"X-Real-IP": bad_json_ip, "Content-Type": "application/json"},
            content=b"{not-valid-json",
        )
        assert blocked_json.status_code == 429
        assert int(blocked_json.headers["Retry-After"]) >= 1
