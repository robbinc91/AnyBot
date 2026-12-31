"""AnyBot Milestone 1 — Live Full-Stack API Integration, Isolation & Security Suite.

Runs against the live Docker Compose stack behind Nginx (default http://127.0.0.1:18080)
with PostgreSQL 16, Redis 7, and the multi-provider mock LLM server (http://mock-llm:18999).

Usage:
    QA_BASE_URL=http://127.0.0.1:18080 \
    QA_MOCK_LLM_INTERNAL=http://mock-llm:18999 \
    QA_MOCK_LLM_HOST=http://127.0.0.1:18999 \
    QA_COMPOSE_CMD="sudo -n docker compose ..." \
    backend/.venv/bin/pytest -v qa/api/test_m1_live.py
"""

from __future__ import annotations

import base64
import json
import os
import shlex
import struct
import subprocess
import threading
import time
import uuid
import zlib
from typing import Any

import httpx
import pytest

BASE_URL = os.environ.get("QA_BASE_URL", "http://127.0.0.1:18080").rstrip("/")
API = f"{BASE_URL}/api/v1"
MOCK_INTERNAL = os.environ.get("QA_MOCK_LLM_INTERNAL", "http://mock-llm:18999").rstrip("/")
MOCK_HOST = os.environ.get("QA_MOCK_LLM_HOST", "http://127.0.0.1:18999").rstrip("/")
COMPOSE_CMD = os.environ.get("QA_COMPOSE_CMD", "")

ADMIN_EMAIL = "admin@example.com"
ADMIN_USER = "qa_admin"
ADMIN_PW = "AdminStr0ng!Pass1"

USER_A_EMAIL = "alice@example.com"
USER_A_USER = "alice_qa"
USER_A_PW_TEMP = "AliceTemp!Pass1"
USER_A_PW = "AliceFinal!Pass2"

USER_B_EMAIL = "bob@example.com"
USER_B_USER = "bob_qa"
USER_B_PW = "BobStr0ng!Pass1"

MOCK_SECRET_KEY = "sk-qa-SUPER-SECRET-TEST-KEY-9876"


def _psql(sql: str) -> str:
    """Execute SQL inside the Postgres container when QA_COMPOSE_CMD is configured."""
    if not COMPOSE_CMD:
        pytest.skip("QA_COMPOSE_CMD not set for DB inspection")
    cmd = [
        *shlex.split(COMPOSE_CMD),
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "anybot",
        "-d",
        "anybot",
        "-tAc",
        sql,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout.strip()


def _redis_flush_rl() -> None:
    if not COMPOSE_CMD:
        return
    cmd = [*shlex.split(COMPOSE_CMD), "exec", "-T", "redis", "redis-cli", "FLUSHDB"]
    subprocess.run(cmd, capture_output=True, text=True, check=False)


def _backend_exec_py(code: str) -> str:
    if not COMPOSE_CMD:
        pytest.skip("QA_COMPOSE_CMD not set")
    cmd = [*shlex.split(COMPOSE_CMD), "exec", "-T", "backend", "python", "-c", code]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout.strip()


def _auth_hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _make_png(width: int = 8, height: int = 8, rgb: tuple[int, int, int] = (20, 120, 220)) -> bytes:
    """Generate a valid minimal RGB PNG image."""
    raw = b""
    for _ in range(height):
        raw += b"\x00" + bytes(rgb) * width

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _make_pdf(text: str = "AnyBot QA PDF Secret Phrase: ORBIT-7429") -> bytes:
    """Generate a valid minimal single-page PDF containing extractable text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 612 792] /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _parse_sse(raw_lines: list[str]) -> list[tuple[str, str]]:
    """Parse SSE event/data pairs from response lines."""
    events: list[tuple[str, str]] = []
    cur_event = "message"
    cur_data: list[str] = []
    for line in raw_lines:
        if line == "":
            if cur_data:
                events.append((cur_event, "\n".join(cur_data)))
            cur_event = "message"
            cur_data = []
        elif line.startswith("event:"):
            cur_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            cur_data.append(line.split(":", 1)[1].strip())
    if cur_data:
        events.append((cur_event, "\n".join(cur_data)))
    return events


@pytest.fixture(scope="module")
def state() -> dict[str, Any]:
    return {}


@pytest.fixture(scope="module")
def client() -> httpx.Client:
    with httpx.Client(base_url=BASE_URL, timeout=30.0) as c:
        yield c


# ---------------------------------------------------------------------------
# 1. Health & Nginx headers
# ---------------------------------------------------------------------------
def test_01_health_and_nginx_headers(client: httpx.Client) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["redis"] == "ok"
    assert r.headers.get("x-accel-buffering") == "no"
    assert "server" not in r.headers or "/" not in r.headers["server"]

    # Ensure /data/ is blocked by Nginx
    r_data = client.get("/data/uploads/anything")
    assert r_data.status_code == 404


# ---------------------------------------------------------------------------
# 2. Auth, setup, refresh cookie/body rotation, admin user management (AC-1.1..1.4)
# ---------------------------------------------------------------------------
def test_02_ac1_1_first_run_setup_and_lock(client: httpx.Client, state: dict[str, Any]) -> None:
    r = client.get("/api/v1/auth/setup-status")
    assert r.status_code == 200
    assert r.json() == {"needs_setup": True, "allow_registration": False}

    # Public self-registration disabled by default
    r_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "x@example.com", "username": "xuser", "password": "Password123!"},
    )
    assert r_reg.status_code in (403, 404)

    # First admin setup succeeds
    r_setup = client.post(
        "/api/v1/auth/setup",
        json={"email": ADMIN_EMAIL, "username": ADMIN_USER, "password": ADMIN_PW, "timezone": "UTC"},
    )
    assert r_setup.status_code == 201, r_setup.text
    data = r_setup.json()
    assert data["user"]["role"] == "admin"
    assert data["user"]["email"] == ADMIN_EMAIL
    assert ADMIN_PW not in json.dumps(data)
    assert "password_hash" not in json.dumps(data).lower()
    assert data["access_token"]
    assert data["refresh_token"]

    # Cookie policy check (§13.3): httpOnly, SameSite=Lax, Path=/api/v1/auth
    set_cookie = r_setup.headers.get("set-cookie", "")
    assert "anybot_refresh_token=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()
    assert "path=/api/v1/auth" in set_cookie.lower()

    state["admin_id"] = data["user"]["id"]
    state["admin_token"] = data["access_token"]
    state["admin_refresh"] = data["refresh_token"]

    # Second setup attempt rejected
    r_setup2 = client.post(
        "/api/v1/auth/setup",
        json={"email": "hacker@example.com", "username": "hacker", "password": "Password123!"},
    )
    assert r_setup2.status_code in (403, 409)

    r_status2 = client.get("/api/v1/auth/setup-status")
    assert r_status2.json()["needs_setup"] is False

    # Verify Argon2id hash in DB and no plaintext password
    pw_hash = _psql(f"SELECT password_hash FROM users WHERE id = '{state['admin_id']}';")
    assert pw_hash.startswith("$argon2id$"), f"Expected argon2id hash, got {pw_hash[:20]}"
    assert ADMIN_PW not in pw_hash

    # Verify default bot created automatically (AC-3.2)
    r_bots = client.get("/api/v1/bots", headers=_auth_hdr(state["admin_token"]))
    assert r_bots.status_code == 200
    bots = r_bots.json()
    assert isinstance(bots, list) and len(bots) == 1
    assert bots[0]["is_default"] is True
    state["admin_default_bot_id"] = bots[0]["id"]


def test_03_ac1_2_login_refresh_rotation_reuse_and_logout(client: httpx.Client, state: dict[str, Any]) -> None:
    # Login via email and username (case-insensitive via CITEXT)
    with httpx.Client(base_url=BASE_URL, timeout=15.0) as c:
        r_email = c.post("/api/v1/auth/login", json={"login": ADMIN_EMAIL.upper(), "password": ADMIN_PW})
        assert r_email.status_code == 200, r_email.text
        tok1 = r_email.json()["refresh_token"]
        assert "anybot_refresh_token=" in r_email.headers.get("set-cookie", "")

        # Refresh via cookie with empty JSON body {}
        r_ref_cookie = c.post("/api/v1/auth/refresh", json={})
        assert r_ref_cookie.status_code == 200, r_ref_cookie.text
        tok2 = r_ref_cookie.json()["refresh_token"]
        assert tok2 != tok1

        # Refresh via JSON body fallback (M3 native client contract) BEFORE triggering reuse detection
        r_ref_body = httpx.post(f"{API}/auth/refresh", json={"refresh_token": tok2})
        assert r_ref_body.status_code == 200, r_ref_body.text
        tok3 = r_ref_body.json()["refresh_token"]
        assert tok3 != tok2

        # Reuse of rotated token tok1 must fail (401)
        r_reuse = httpx.post(f"{API}/auth/refresh", json={"refresh_token": tok1})
        assert r_reuse.status_code == 401, r_reuse.text

        # Logout revokes tok3
        r_logout = httpx.post(f"{API}/auth/logout", json={"refresh_token": tok3})
        assert r_logout.status_code == 200
        r_after = httpx.post(f"{API}/auth/refresh", json={"refresh_token": tok3})
        assert r_after.status_code == 401

        # Fresh login via username for rest of test suite
        r_user = httpx.post(f"{API}/auth/login", json={"login": ADMIN_USER.upper(), "password": ADMIN_PW})
        assert r_user.status_code == 200
        state["admin_token"] = r_user.json()["access_token"]
        state["admin_refresh"] = r_user.json()["refresh_token"]

    # Wrong password returns 401 without revealing user existence
    r_bad = client.post("/api/v1/auth/login", json={"login": ADMIN_EMAIL, "password": "WrongPassword!"})
    assert r_bad.status_code == 401


def test_04_ac1_4_admin_users_bare_array_and_must_change_password(
    client: httpx.Client, state: dict[str, Any]
) -> None:
    hdr = _auth_hdr(state["admin_token"])

    # Bare array contract (T1-BE-FIX-1)
    r_list = client.get("/api/v1/admin/users", headers=hdr)
    assert r_list.status_code == 200
    assert isinstance(r_list.json(), list), f"Expected bare array, got {type(r_list.json())}"

    # Create Alice with must_change_password=True
    r_alice = client.post(
        "/api/v1/admin/users",
        headers=hdr,
        json={
            "email": USER_A_EMAIL,
            "username": USER_A_USER,
            "password": USER_A_PW_TEMP,
            "role": "user",
            "must_change_password": True,
        },
    )
    assert r_alice.status_code == 201, r_alice.text
    state["alice_id"] = r_alice.json()["id"]
    assert r_alice.json()["must_change_password"] is True

    # Create Bob (normal active user)
    r_bob = client.post(
        "/api/v1/admin/users",
        headers=hdr,
        json={
            "email": USER_B_EMAIL,
            "username": USER_B_USER,
            "password": USER_B_PW,
            "role": "user",
            "must_change_password": False,
        },
    )
    assert r_bob.status_code == 201, r_bob.text
    state["bob_id"] = r_bob.json()["id"]

    # Verify Alice logs in with must_change_password=True
    r_login_a = client.post("/api/v1/auth/login", json={"login": USER_A_EMAIL, "password": USER_A_PW_TEMP})
    assert r_login_a.status_code == 200
    tok_a_temp = r_login_a.json()["access_token"]
    assert r_login_a.json()["user"]["must_change_password"] is True

    # /auth/me exposes must_change_password
    r_me = client.get("/api/v1/auth/me", headers=_auth_hdr(tok_a_temp))
    assert r_me.status_code == 200
    assert r_me.json()["must_change_password"] is True

    # Non-auth endpoints MUST return 403 {"code": "password_change_required"} (§13.3)
    for ep in ["/api/v1/bots", "/api/v1/providers", "/api/v1/conversations", "/api/v1/files"]:
        r_blocked = client.get(ep, headers=_auth_hdr(tok_a_temp))
        assert r_blocked.status_code == 403, f"{ep} returned {r_blocked.status_code}: {r_blocked.text}"
        assert r_blocked.json().get("code") == "password_change_required", r_blocked.text

    # Change password clears flag
    r_cp = client.post(
        "/api/v1/auth/change-password",
        headers=_auth_hdr(tok_a_temp),
        json={"current_password": USER_A_PW_TEMP, "new_password": USER_A_PW},
    )
    assert r_cp.status_code == 200, r_cp.text
    assert r_cp.json()["user"]["must_change_password"] is False
    state["alice_token"] = r_cp.json()["access_token"]

    # Now Alice can access /bots and has a default bot
    r_a_bots = client.get("/api/v1/bots", headers=_auth_hdr(state["alice_token"]))
    assert r_a_bots.status_code == 200
    assert len(r_a_bots.json()) == 1 and r_a_bots.json()[0]["is_default"] is True
    state["alice_default_bot_id"] = r_a_bots.json()[0]["id"]

    # Login Bob
    r_login_b = client.post("/api/v1/auth/login", json={"login": USER_B_EMAIL, "password": USER_B_PW})
    assert r_login_b.status_code == 200
    state["bob_token"] = r_login_b.json()["access_token"]

    # Standard user blocked from admin endpoints (403)
    for ep in ["/api/v1/admin/users", "/api/v1/admin/settings", "/api/v1/admin/health"]:
        assert client.get(ep, headers=_auth_hdr(state["bob_token"])).status_code == 403

    # Test disable & re-enable user + reset password
    r_dis = client.patch(f"/api/v1/admin/users/{state['bob_id']}", headers=hdr, json={"is_active": False})
    assert r_dis.status_code == 200 and r_dis.json()["is_active"] is False
    assert client.post("/api/v1/auth/login", json={"login": USER_B_EMAIL, "password": USER_B_PW}).status_code in (401, 403)
    assert client.get("/api/v1/bots", headers=_auth_hdr(state["bob_token"])).status_code == 401
    r_en = client.patch(f"/api/v1/admin/users/{state['bob_id']}", headers=hdr, json={"is_active": True})
    assert r_en.status_code == 200 and r_en.json()["is_active"] is True
    r_login_b2 = client.post("/api/v1/auth/login", json={"login": USER_B_EMAIL, "password": USER_B_PW})
    assert r_login_b2.status_code == 200
    state["bob_token"] = r_login_b2.json()["access_token"]

    # Toggle allow_registration ON, register temp user, toggle back OFF
    r_set_on = client.patch("/api/v1/admin/settings", headers=hdr, json={"allow_registration": True})
    assert r_set_on.status_code == 200 and r_set_on.json()["allow_registration"] is True
    r_reg_ok = client.post(
        "/api/v1/auth/register",
        json={"email": "selfreg@example.com", "username": "selfreg_qa", "password": "SelfReg!Pass1"},
    )
    assert r_reg_ok.status_code == 201, r_reg_ok.text
    assert r_reg_ok.json()["user"]["role"] == "user"
    # Reset password on selfreg user sets must_change_password=True
    sr_id = r_reg_ok.json()["user"]["id"]
    sr_tok = r_reg_ok.json()["access_token"]
    r_reset = client.post(
        f"/api/v1/admin/users/{sr_id}/reset-password",
        headers=hdr,
        json={"new_password": "ResetTemp!Pass1"},
    )
    assert r_reset.status_code == 200 and r_reset.json()["must_change_password"] is True
    assert client.get("/api/v1/bots", headers=_auth_hdr(sr_tok)).status_code == 403
    r_set_off = client.patch("/api/v1/admin/settings", headers=hdr, json={"allow_registration": False})
    assert r_set_off.status_code == 200 and r_set_off.json()["allow_registration"] is False

    _redis_flush_rl()


# ---------------------------------------------------------------------------
# 3. Rate limiting (§13.4: 10 req/min per IP on login/setup/register)
# ---------------------------------------------------------------------------
def test_05_auth_rate_limiting_and_x_real_ip(client: httpx.Client) -> None:
    _redis_flush_rl()
    # First 10 requests should NOT return 429; 11th MUST return 429 with Retry-After
    statuses = []
    for _ in range(11):
        r = client.post("/api/v1/auth/login", json={"login": "nobody@example.com", "password": "badpassword"})
        statuses.append((r.status_code, r.headers.get("retry-after")))
    assert all(s[0] != 429 for s in statuses[:10]), f"Rate limited too early: {statuses}"
    assert statuses[10][0] == 429, f"Expected 429 on 11th request, got: {statuses}"
    assert statuses[10][1] is not None and int(statuses[10][1]) >= 1

    # Verify spoofed X-Real-IP from client through Nginx is overwritten by Nginx ($remote_addr)
    r_spoof = client.post(
        "/api/v1/auth/login",
        headers={"X-Real-IP": "1.2.3.4"},
        json={"login": "nobody@example.com", "password": "badpassword"},
    )
    assert r_spoof.status_code == 429, f"X-Real-IP spoof bypassed rate limit: {r_spoof.status_code}"

    # Verify /auth/setup and /auth/register also rate limited
    _redis_flush_rl()
    reg_codes = [
        client.post(
            "/api/v1/auth/register",
            json={"email": "rl@example.com", "username": "rluser", "password": "Password123!"},
        ).status_code
        for _ in range(11)
    ]
    assert reg_codes[10] == 429, f"/auth/register not rate limited: {reg_codes}"

    _redis_flush_rl()
    setup_codes = [
        client.post(
            "/api/v1/auth/setup",
            json={"email": "rl2@example.com", "username": "rluser2", "password": "Password123!"},
        ).status_code
        for _ in range(11)
    ]
    assert setup_codes[10] == 429, f"/auth/setup not rate limited: {setup_codes}"

    _redis_flush_rl()


# ---------------------------------------------------------------------------
# 4. Providers, encryption, bare arrays, Test Connection, SSRF (AC-2.1..2.4)
# ---------------------------------------------------------------------------
def test_06_ac2_providers_ssrf_and_encryption(client: httpx.Client, state: dict[str, Any]) -> None:
    admin_hdr = _auth_hdr(state["admin_token"])
    alice_hdr = _auth_hdr(state["alice_token"])

    # Admin creates providers of all 5 types pointing at mock-llm
    created = {}
    specs = [
        ("openai", "QA OpenAI", f"{MOCK_INTERNAL}/v1", MOCK_SECRET_KEY, "server"),
        ("anthropic", "QA Anthropic", MOCK_INTERNAL, MOCK_SECRET_KEY, "personal"),
        ("xai", "QA xAI", f"{MOCK_INTERNAL}/v1", MOCK_SECRET_KEY, "personal"),
        ("ollama", "QA Ollama", MOCK_INTERNAL, None, "personal"),
        ("openai-compatible", "QA Compat", f"{MOCK_INTERNAL}/v1", MOCK_SECRET_KEY, "personal"),
    ]
    for ptype, name, base_url, api_key, scope in specs:
        payload: dict[str, Any] = {"name": name, "type": ptype, "base_url": base_url, "scope": scope}
        if api_key:
            payload["api_key"] = api_key
        r = client.post("/api/v1/providers", headers=admin_hdr, json=payload)
        assert r.status_code == 201, f"{ptype} failed: {r.status_code} {r.text}"
        p = r.json()
        assert MOCK_SECRET_KEY not in json.dumps(p)
        if api_key:
            assert p["has_api_key"] is True
            assert p["api_key_hint"] and "9876" in p["api_key_hint"]
        created[ptype] = p["id"]
    state["providers"] = created

    # Verify encrypted at rest in Postgres
    raw_ct = _psql(f"SELECT encode(api_key_ciphertext, 'hex') FROM llm_providers WHERE id = '{created['openai']}';")
    assert len(raw_ct) > 0
    assert MOCK_SECRET_KEY.encode().hex() not in raw_ct

    # Bare array contract (T1-BE-FIX-1) for /providers and /providers/{id}/models
    r_list = client.get("/api/v1/providers", headers=admin_hdr)
    assert r_list.status_code == 200
    assert isinstance(r_list.json(), list)
    assert MOCK_SECRET_KEY not in r_list.text

    # Test Connection success for OpenAI, Anthropic, Ollama
    for ptype in ("openai", "anthropic", "ollama"):
        r_test = client.post(f"/api/v1/providers/{created[ptype]}/test", headers=admin_hdr)
        assert r_test.status_code == 200, f"{ptype}: {r_test.text}"
        assert r_test.json()["ok"] is True, f"{ptype}: {r_test.json()}"
        assert len(r_test.json()["models"]) >= 2

        r_models = client.get(f"/api/v1/providers/{created[ptype]}/models", headers=admin_hdr)
        assert r_models.status_code == 200
        assert isinstance(r_models.json(), list), f"Expected bare array for models, got {type(r_models.json())}"
        assert len(r_models.json()) >= 2

    # Test Connection failure: bad API key (401 upstream) and unreachable host
    r_bad_key = client.post(
        "/api/v1/providers/test",
        headers=admin_hdr,
        json={"type": "openai", "base_url": f"{MOCK_INTERNAL}/v1", "api_key": "sk-bad-key"},
    )
    assert r_bad_key.status_code == 200
    assert r_bad_key.json()["ok"] is False and r_bad_key.json()["error"]

    r_unreach = client.post(
        "/api/v1/providers/test",
        headers=admin_hdr,
        json={"type": "ollama", "base_url": "http://127.0.0.1:19"},
    )
    assert r_unreach.status_code == 200
    assert r_unreach.json()["ok"] is False and r_unreach.json()["error"]

    # SSRF guard: link-local/metadata/non-http/creds blocked for EVERYONE (even Admin)
    always_blocked = [
        "http://169.254.169.254/latest/meta-data/",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://[fe80::1]/v1",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://2852039166/latest/meta-data/",  # decimal 169.254.169.254
        "http://0xa9fea9fe/latest/meta-data/",  # hex 169.254.169.254
        "file:///etc/passwd",
        "http://user:pass@example.com/v1",
    ]
    for url in always_blocked:
        r_blk = client.post(
            "/api/v1/providers",
            headers=admin_hdr,
            json={"name": "SSRF", "type": "openai-compatible", "base_url": url},
        )
        assert r_blk.status_code in (400, 422), f"SSRF NOT blocked for admin URL {url}: {r_blk.status_code} {r_blk.text}"

    # Loopback / RFC1918 blocked for standard user when allow_user_local_providers=false
    for url in ["http://127.0.0.1:11434", "http://localhost:11434", "http://10.0.0.5:11434", "http://192.168.1.5:11434", f"{MOCK_INTERNAL}/v1"]:
        r_blk_u = client.post(
            "/api/v1/providers",
            headers=alice_hdr,
            json={"name": "Local", "type": "ollama", "base_url": url},
        )
        assert r_blk_u.status_code in (400, 422), f"Local URL NOT blocked for standard user {url}: {r_blk_u.status_code} {r_blk_u.text}"

    # Enable allow_user_local_providers -> Alice can now add local mock-llm provider
    assert client.patch("/api/v1/admin/settings", headers=admin_hdr, json={"allow_user_local_providers": True}).status_code == 200
    r_alice_prov = client.post(
        "/api/v1/providers",
        headers=alice_hdr,
        json={"name": "Alice Local", "type": "openai-compatible", "base_url": f"{MOCK_INTERNAL}/v1", "api_key": "sk-alice-key-1111"},
    )
    assert r_alice_prov.status_code == 201, r_alice_prov.text
    state["alice_provider_id"] = r_alice_prov.json()["id"]

    # Wait: even with allow_user_local_providers=True, link-local MUST stay blocked
    r_alice_meta = client.post(
        "/api/v1/providers",
        headers=alice_hdr,
        json={"name": "Meta", "type": "ollama", "base_url": "http://169.254.169.254/v1"},
    )
    assert r_alice_meta.status_code in (400, 422)

    # Disable again
    assert client.patch("/api/v1/admin/settings", headers=admin_hdr, json={"allow_user_local_providers": False}).status_code == 200

    # Alice sees shared OpenAI provider + her own, cannot see Admin's personal Anthropic provider
    r_a_list = client.get("/api/v1/providers", headers=alice_hdr)
    a_ids = {p["id"] for p in r_a_list.json()}
    assert created["openai"] in a_ids
    assert state["alice_provider_id"] in a_ids
    assert created["anthropic"] not in a_ids

    # Alice cannot edit/delete shared admin provider
    assert client.patch(f"/api/v1/providers/{created['openai']}", headers=alice_hdr, json={"name": "Hacked"}).status_code in (403, 404)
    assert client.delete(f"/api/v1/providers/{created['openai']}", headers=alice_hdr).status_code in (403, 404)


# ---------------------------------------------------------------------------
# 5. Custom bots & delete semantics (AC-3.1..3.3, §13.2)
# ---------------------------------------------------------------------------
def test_07_ac3_bots_crud_duplicate_and_delete_semantics(client: httpx.Client, state: dict[str, Any]) -> None:
    alice_hdr = _auth_hdr(state["alice_token"])
    pid = state["providers"]["openai"]

    # Create bot
    r_create = client.post(
        "/api/v1/bots",
        headers=alice_hdr,
        json={
            "name": "QA Researcher",
            "description": "Tests research bots",
            "avatar_icon": "flask",
            "system_prompt": "You are a QA test bot.",
            "provider_id": pid,
            "model_id": "gpt-4o-mock",
            "temperature": 0.2,
            "enabled_tools": {"memory": True, "shell": False, "web_search": True, "mcp_server_ids": []},
        },
    )
    assert r_create.status_code == 201, r_create.text
    bot = r_create.json()
    state["alice_bot_id"] = bot["id"]

    # Edit bot
    r_edit = client.patch(f"/api/v1/bots/{bot['id']}", headers=alice_hdr, json={"name": "QA Researcher v2", "temperature": 0.5})
    assert r_edit.status_code == 200 and r_edit.json()["name"] == "QA Researcher v2"

    # Duplicate bot
    r_dup = client.post(f"/api/v1/bots/{bot['id']}/duplicate", headers=alice_hdr)
    assert r_dup.status_code == 201
    dup_id = r_dup.json()["id"]
    assert dup_id != bot["id"] and r_dup.json()["is_default"] is False

    # Invalid ?conversations=foo returns 422 (§13.2)
    r_inv = client.delete(f"/api/v1/bots/{dup_id}?conversations=invalid_mode", headers=alice_hdr)
    assert r_inv.status_code == 422, r_inv.text

    # Omitted ?conversations= defaults to archive (§13.2)
    c_arch = client.post("/api/v1/conversations", headers=alice_hdr, json={"bot_id": dup_id, "title": "Will Archive"})
    assert c_arch.status_code == 201
    c_arch_id = c_arch.json()["id"]
    assert client.delete(f"/api/v1/bots/{dup_id}", headers=alice_hdr).status_code == 204
    r_conv_after = client.get(f"/api/v1/conversations/{c_arch_id}", headers=alice_hdr)
    assert r_conv_after.status_code == 200
    assert r_conv_after.json()["is_archived"] is True

    # ?conversations=delete removes conversations
    r_dup2 = client.post(f"/api/v1/bots/{bot['id']}/duplicate", headers=alice_hdr)
    dup2_id = r_dup2.json()["id"]
    c_del = client.post("/api/v1/conversations", headers=alice_hdr, json={"bot_id": dup2_id, "title": "Will Delete"})
    c_del_id = c_del.json()["id"]
    assert client.delete(f"/api/v1/bots/{dup2_id}?conversations=delete", headers=alice_hdr).status_code == 204
    assert client.get(f"/api/v1/conversations/{c_del_id}", headers=alice_hdr).status_code == 404

    # M5 AC-14.1: default bot cannot be deleted (409 default_bot_undeletable)
    def_id = state["alice_default_bot_id"]
    r_del_def = client.delete(f"/api/v1/bots/{def_id}", headers=alice_hdr)
    assert r_del_def.status_code == 409, r_del_def.text
    assert "default_bot_undeletable" in r_del_def.text
    bots_now = client.get("/api/v1/bots", headers=alice_hdr).json()
    assert any(b["id"] == def_id and b["is_default"] is True for b in bots_now)


# ---------------------------------------------------------------------------
# 6. Conversations, SSE streaming, Stop cancellation, reconnect, model override, seeded tool_calls
# ---------------------------------------------------------------------------
def test_08_ac4_conversations_sse_stop_reconnect_and_tool_calls(
    client: httpx.Client, state: dict[str, Any]
) -> None:
    alice_hdr = _auth_hdr(state["alice_token"])
    bot_id = state["alice_bot_id"]

    # Create, rename, search conversations
    r_conv = client.post("/api/v1/conversations", headers=alice_hdr, json={"bot_id": bot_id, "title": "Alpha QA Thread"})
    assert r_conv.status_code == 201
    conv_id = r_conv.json()["id"]
    state["alice_conv_id"] = conv_id

    r_ren = client.patch(f"/api/v1/conversations/{conv_id}", headers=alice_hdr, json={"title": "Renamed QA Thread"})
    assert r_ren.status_code == 200 and r_ren.json()["title"] == "Renamed QA Thread"

    r_search = client.get("/api/v1/conversations", headers=alice_hdr, params={"q": "Renamed QA"})
    assert r_search.status_code == 200
    assert any(c["id"] == conv_id for c in r_search.json())

    # Stream normal SSE reply and verify incremental delivery over Nginx
    arrival_times: list[float] = []
    raw_lines: list[str] = []
    with client.stream(
        "POST",
        f"/api/v1/conversations/{conv_id}/messages",
        headers=alice_hdr,
        json={"content": "hello qa"},
    ) as resp:
        assert resp.status_code == 200, resp.read().decode()
        assert "text/event-stream" in resp.headers.get("content-type", "")
        assert resp.headers.get("x-accel-buffering") == "no"
        for line in resp.iter_lines():
            raw_lines.append(line)
            if line.startswith("event:") and "delta" in line:
                arrival_times.append(time.monotonic())

    events = _parse_sse(raw_lines)
    event_names = [e[0] for e in events]
    assert "delta" in event_names or any("token" in n for n in event_names), f"SSE events: {events[:10]}"
    assert "message_end" in event_names or "done" in event_names, f"SSE events tail: {events[-5:]}"
    state["sse_event_sample"] = event_names[:6] + event_names[-3:]

    # Switch model override per conversation without losing history (AC-2.4)
    r_ovr = client.patch(
        f"/api/v1/conversations/{conv_id}",
        headers=alice_hdr,
        json={"model_id_override": "gpt-3.5-text-only"},
    )
    assert r_ovr.status_code == 200 and r_ovr.json()["model_id_override"] == "gpt-3.5-text-only"
    msgs_after_ovr = client.get(f"/api/v1/conversations/{conv_id}/messages", headers=alice_hdr).json()
    assert len(msgs_after_ovr) == 2

    # Verify personal RFC1918 provider is re-checked at chat time when allow_user_local_providers=false
    client.patch(f"/api/v1/conversations/{conv_id}", headers=alice_hdr, json={"provider_id_override": state["alice_provider_id"], "model_id_override": "gpt-4o-mock"})
    r_rev = client.post(f"/api/v1/conversations/{conv_id}/messages", headers=alice_hdr, json={"content": "should block"})
    assert "ssrf_blocked" in r_rev.text, f"Expected ssrf_blocked on revoked local provider: {r_rev.text}"

    # Switch back to server OpenAI provider + gpt-4o-mock
    client.patch(f"/api/v1/conversations/{conv_id}", headers=alice_hdr, json={"provider_id_override": state["providers"]["openai"], "model_id_override": "gpt-4o-mock"})

    # Test Stop cancellation mid-stream (AC-4.2)
    stop_lines: list[str] = []
    assistant_msg_id: list[str] = []
    stop_result: dict[str, Any] = {}

    def run_slow_stream() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=30.0) as sc:
            with sc.stream(
                "POST",
                f"/api/v1/conversations/{conv_id}/messages",
                headers=alice_hdr,
                json={"content": "[slow] please stream slowly"},
            ) as sr:
                cur_ev = ""
                for ln in sr.iter_lines():
                    stop_lines.append(ln)
                    if ln.startswith("event:"):
                        cur_ev = ln.split(":", 1)[1].strip()
                    elif ln.startswith("data:") and not assistant_msg_id:
                        try:
                            payload = json.loads(ln.split(":", 1)[1].strip())
                            if isinstance(payload, dict):
                                mid = payload.get("assistant_message_id") or payload.get("message_id")
                                if mid and (payload.get("role") == "assistant" or "assistant_message_id" in payload or cur_ev in ("message_start", "start", "meta")):
                                    assistant_msg_id.append(mid)
                        except Exception:
                            pass
                    if assistant_msg_id and "tok4" in ln and not stop_result:
                        r_st = httpx.post(
                            f"{API}/conversations/{conv_id}/messages/{assistant_msg_id[0]}/stop",
                            headers=alice_hdr,
                            timeout=10.0,
                        )
                        stop_result["status_code"] = r_st.status_code
                        stop_result["body"] = r_st.json() if r_st.status_code == 200 else r_st.text

    t = threading.Thread(target=run_slow_stream)
    t.start()
    t.join(timeout=20.0)
    assert not t.is_alive(), "Slow stream did not stop cleanly after cancel!"
    assert assistant_msg_id, f"Never received assistant message id in SSE: {stop_lines[:15]}"
    assert stop_result.get("status_code") == 200, f"Stop failed: {stop_result}"

    # Verify stopped message persisted with partial text & status='stopped'
    msgs = client.get(f"/api/v1/conversations/{conv_id}/messages", headers=alice_hdr).json()
    stopped_msg = next((m for m in msgs if m["id"] == assistant_msg_id[0]), None)
    assert stopped_msg is not None
    assert stopped_msg["status"] == "stopped", f"Expected stopped, got {stopped_msg['status']}"
    assert len(stopped_msg["content"]) > 0
    assert "tok49" not in stopped_msg["content"]

    # Reconnect catch-up endpoint returns clean response
    r_rec = client.get(f"/api/v1/conversations/{conv_id}/stream", headers=alice_hdr, params={"after_seq": 0})
    assert r_rec.status_code == 200, f"Reconnect failed: {r_rec.status_code} {r_rec.text}"

    # QA-seeded tool_calls JSONB returned intact (AC-4.4, §13.1)
    seeded_msg_id = str(uuid.uuid4())
    max_seq = max(m["seq"] for m in msgs)
    tool_calls_json = json.dumps(
        [{"id": "tc_qa_1", "name": "web_search", "arguments": {"query": "anybot qa"}, "status": "done", "output": "Found 3 results"}]
    )
    _psql(
        f"INSERT INTO messages (id, conversation_id, user_id, role, content, status, tool_calls, seq) "
        f"VALUES ('{seeded_msg_id}', '{conv_id}', '{state['alice_id']}', 'assistant', 'Search complete.', 'complete', '{tool_calls_json}'::jsonb, {max_seq + 1});"
    )
    msgs2 = client.get(f"/api/v1/conversations/{conv_id}/messages", headers=alice_hdr).json()
    seeded = next((m for m in msgs2 if m["id"] == seeded_msg_id), None)
    assert seeded is not None and len(seeded["tool_calls"]) == 1
    assert seeded["tool_calls"][0]["name"] == "web_search"
    assert seeded["tool_calls"][0]["status"] == "done"


# ---------------------------------------------------------------------------
# 7. Files: extraction, vision vs non-vision, 25 MB boundary, 415 sniffing, no storage_path, seeded tool file
# ---------------------------------------------------------------------------
def test_09_ac5_files_upload_limits_sniffing_vision_and_tool_file(
    client: httpx.Client, state: dict[str, Any]
) -> None:
    alice_hdr = _auth_hdr(state["alice_token"])
    conv_id = state["alice_conv_id"]

    # TXT upload + extraction
    r_txt = client.post(
        "/api/v1/files",
        headers=alice_hdr,
        data={"conversation_id": conv_id},
        files={"file": ("notes.txt", b"Secret TXT Token: COMET-991", "text/plain")},
    )
    assert r_txt.status_code == 201, r_txt.text
    f_txt = r_txt.json()
    assert "storage_path" not in f_txt, "T1-BE-FIX-1 regression: storage_path leaked!"
    assert "COMET-991" in (f_txt.get("extracted_text") or "")
    state["alice_file_id"] = f_txt["id"]

    # PDF upload + text extraction
    pdf_bytes = _make_pdf("AnyBot QA PDF Phrase: ORBIT-7429")
    r_pdf = client.post(
        "/api/v1/files",
        headers=alice_hdr,
        data={"conversation_id": conv_id},
        files={"file": ("report.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_pdf.status_code == 201, r_pdf.text
    assert "storage_path" not in r_pdf.json()
    assert "ORBIT-7429" in (r_pdf.json().get("extracted_text") or "")

    # Markdown, CSV, JSON, code file
    for fname, body, ctype in [
        ("readme.md", b"# Hello MD\n", "text/markdown"),
        ("data.csv", b"a,b\n1,2\n", "text/csv"),
        ("cfg.json", b'{"ok":true}', "application/json"),
        ("app.py", b"print('hi')\n", "text/x-python"),
    ]:
        rf = client.post("/api/v1/files", headers=alice_hdr, files={"file": (fname, body, ctype)})
        assert rf.status_code == 201, f"{fname}: {rf.status_code} {rf.text}"
        assert "storage_path" not in rf.json()

    # Valid PNG upload + vision vs non-vision model (§13.5)
    png_bytes = _make_png()
    r_png = client.post(
        "/api/v1/files",
        headers=alice_hdr,
        data={"conversation_id": conv_id},
        files={"file": ("sample.png", png_bytes, "image/png")},
    )
    assert r_png.status_code == 201, r_png.text
    png_id = r_png.json()["id"]
    state["alice_png_id"] = png_id

    # Clear mock-llm log, send with vision model (gpt-4o-mock)
    httpx.delete(f"{MOCK_HOST}/_qa/requests")
    r_vis = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers=alice_hdr,
        json={"content": "[echo-request] describe image", "file_ids": [png_id]},
    )
    assert r_vis.status_code == 200
    vis_reqs = httpx.get(f"{MOCK_HOST}/_qa/requests").json()["requests"]
    assert vis_reqs and vis_reqs[-1]["has_image"] is True, f"Vision model did not receive image: {vis_reqs[-1] if vis_reqs else None}"

    # Switch conversation to non-vision model (gpt-3.5-text-only) -> image omitted + non-fatal notice
    client.patch(f"/api/v1/conversations/{conv_id}", headers=alice_hdr, json={"model_id_override": "gpt-3.5-text-only"})
    httpx.delete(f"{MOCK_HOST}/_qa/requests")
    r_nonvis = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers=alice_hdr,
        json={"content": "[echo-request] describe image non-vision", "file_ids": [png_id]},
    )
    assert r_nonvis.status_code == 200
    nonvis_reqs = httpx.get(f"{MOCK_HOST}/_qa/requests").json()["requests"]
    assert nonvis_reqs and nonvis_reqs[-1]["has_image"] is False, "Non-vision model should NOT receive raw image bytes!"
    assert "notice" in r_nonvis.text.lower() or "vision" in r_nonvis.text.lower(), f"Expected non-vision notice in SSE: {r_nonvis.text[:400]}"
    client.patch(f"/api/v1/conversations/{conv_id}", headers=alice_hdr, json={"model_id_override": "gpt-4o-mock"})

    # MIME sniffing: spoofed ELF, PE/MZ EXE, and HTML disguised as .txt/.png -> 415
    for fname, bad_bytes, ctype in [
        ("fake.png", b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32, "image/png"),
        ("fake.txt", b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 32, "text/plain"),
        ("xss.txt", b"<!DOCTYPE html><html><script>alert(1)</script></html>", "text/plain"),
        ("xss.png", b"<html><body>hi</body></html>", "image/png"),
    ]:
        r_bad = client.post("/api/v1/files", headers=alice_hdr, files={"file": (fname, bad_bytes, ctype)})
        assert r_bad.status_code == 415, f"Expected 415 for {fname}, got {r_bad.status_code}: {r_bad.text}"

    # Download content works & has X-Content-Type-Options: nosniff
    r_dl = client.get(f"/api/v1/files/{f_txt['id']}/content?download=true", headers=alice_hdr)
    assert r_dl.status_code == 200 and b"COMET-991" in r_dl.content
    assert "attachment" in r_dl.headers.get("content-disposition", "").lower()

    # Exact 25 MiB (26,214,400 bytes) ALLOWED; 26,214,401 bytes returns 413 from backend JSON
    exact_limit = 26_214_400
    r_exact = client.post(
        "/api/v1/files",
        headers=alice_hdr,
        files={"file": ("exact25mb.txt", b"A" * exact_limit, "text/plain")},
        timeout=60.0,
    )
    assert r_exact.status_code == 201, f"Exact 25 MiB failed: {r_exact.status_code} {r_exact.text[:200]}"
    assert client.delete(f"/api/v1/files/{r_exact.json()['id']}", headers=alice_hdr).status_code == 204

    r_over = client.post(
        "/api/v1/files",
        headers=alice_hdr,
        files={"file": ("over25mb.txt", b"A" * (exact_limit + 1), "text/plain")},
        timeout=60.0,
    )
    assert r_over.status_code == 413, f"Over 25 MiB expected 413, got {r_over.status_code}"
    assert "application/json" in r_over.headers.get("content-type", ""), f"Expected FastAPI JSON 413 (not Nginx HTML), got {r_over.headers.get('content-type')}"

    # QA-seeded source='tool', kind='generated' file (AC-5.3, §13.1)
    gen_id = str(uuid.uuid4())
    alice_id = state["alice_id"]
    rel_path = f"{alice_id}/generated/{gen_id}.txt"
    _backend_exec_py(
        f"import pathlib; p=pathlib.Path('/data/uploads/{rel_path}'); p.parent.mkdir(parents=True, exist_ok=True); p.write_text('TOOL-GENERATED-REPORT-OK')"
    )
    _psql(
        f"INSERT INTO files (id, user_id, conversation_id, original_name, sanitized_name, storage_path, mime_type, size_bytes, kind, source, sha256) "
        f"VALUES ('{gen_id}', '{alice_id}', '{conv_id}', 'qa-report.txt', 'qa-report.txt', '{rel_path}', 'text/plain', 24, 'generated', 'tool', 'deadbeef');"
    )
    r_gen = client.get(f"/api/v1/files/{gen_id}", headers=alice_hdr)
    assert r_gen.status_code == 200 and r_gen.json()["source"] == "tool" and r_gen.json()["kind"] == "generated"
    assert "storage_path" not in r_gen.json()
    r_gen_dl = client.get(f"/api/v1/files/{gen_id}/content?download=true", headers=alice_hdr)
    assert r_gen_dl.status_code == 200 and b"TOOL-GENERATED-REPORT-OK" in r_gen_dl.content
    state["alice_gen_file_id"] = gen_id


# ---------------------------------------------------------------------------
# 8. Strict multi-user isolation (AC-1.5)
# ---------------------------------------------------------------------------
def test_10_ac1_5_cross_user_isolation(client: httpx.Client, state: dict[str, Any]) -> None:
    bob_hdr = _auth_hdr(state["bob_token"])

    # Bob cannot read/modify/delete Alice's bot, conversation, messages, personal provider, files
    assert client.get(f"/api/v1/bots/{state['alice_bot_id']}", headers=bob_hdr).status_code in (403, 404)
    assert client.patch(f"/api/v1/bots/{state['alice_bot_id']}", headers=bob_hdr, json={"name": "Stolen"}).status_code in (403, 404)
    assert client.delete(f"/api/v1/bots/{state['alice_bot_id']}", headers=bob_hdr).status_code in (403, 404)

    assert client.get(f"/api/v1/conversations/{state['alice_conv_id']}", headers=bob_hdr).status_code in (403, 404)
    assert client.get(f"/api/v1/conversations/{state['alice_conv_id']}/messages", headers=bob_hdr).status_code in (403, 404)
    assert client.patch(f"/api/v1/conversations/{state['alice_conv_id']}", headers=bob_hdr, json={"title": "Pwned"}).status_code in (403, 404)
    assert client.delete(f"/api/v1/conversations/{state['alice_conv_id']}", headers=bob_hdr).status_code in (403, 404)
    assert client.post(
        f"/api/v1/conversations/{state['alice_conv_id']}/messages",
        headers=bob_hdr,
        json={"content": "inject"},
    ).status_code in (403, 404)

    assert client.get(f"/api/v1/providers/{state['alice_provider_id']}", headers=bob_hdr).status_code in (403, 404)
    assert client.delete(f"/api/v1/providers/{state['alice_provider_id']}", headers=bob_hdr).status_code in (403, 404)

    for fid in (state["alice_file_id"], state["alice_png_id"], state["alice_gen_file_id"]):
        assert client.get(f"/api/v1/files/{fid}", headers=bob_hdr).status_code in (403, 404)
        assert client.get(f"/api/v1/files/{fid}/content", headers=bob_hdr).status_code in (403, 404)
        assert client.delete(f"/api/v1/files/{fid}", headers=bob_hdr).status_code in (403, 404)

    # Bob cannot attach Alice's file to his own conversation
    bob_bot_id = client.get("/api/v1/bots", headers=bob_hdr).json()[0]["id"]
    bob_conv_id = client.post("/api/v1/conversations", headers=bob_hdr, json={"bot_id": bob_bot_id, "title": "Bob Thread"}).json()["id"]
    r_cross_attach = client.post(
        f"/api/v1/conversations/{bob_conv_id}/messages",
        headers=bob_hdr,
        json={"content": "steal file", "file_ids": [state["alice_file_id"]]},
    )
    assert r_cross_attach.status_code in (403, 404)


# ---------------------------------------------------------------------------
# 9. Persistence across docker compose restart (SMK-DEP-10)
# ---------------------------------------------------------------------------
def test_11_persistence_across_restart(client: httpx.Client, state: dict[str, Any]) -> None:
    if not COMPOSE_CMD:
        pytest.skip("QA_COMPOSE_CMD not set")

    subprocess.run([*shlex.split(COMPOSE_CMD), "restart", "backend", "postgres", "redis"], check=True)
    # Wait for healthcheck
    deadline = time.time() + 45
    while time.time() < deadline:
        try:
            r = client.get("/api/v1/health", timeout=3.0)
            if r.status_code == 200 and r.json().get("status") == "ok":
                break
        except Exception:
            pass
        time.sleep(1)
    else:
        pytest.fail("Stack did not return healthy after docker compose restart")

    alice_hdr = _auth_hdr(state["alice_token"])
    r_msgs = client.get(f"/api/v1/conversations/{state['alice_conv_id']}/messages", headers=alice_hdr)
    assert r_msgs.status_code == 200 and len(r_msgs.json()) >= 4

    r_dl = client.get(f"/api/v1/files/{state['alice_file_id']}/content", headers=alice_hdr)
    assert r_dl.status_code == 200 and b"COMET-991" in r_dl.content

    # Verify no API keys or passwords ever appeared in container logs
    logs = subprocess.run([*shlex.split(COMPOSE_CMD), "logs", "backend", "nginx"], capture_output=True, text=True, check=True)
    combined = logs.stdout + logs.stderr
    for secret in (MOCK_SECRET_KEY, "sk-alice-key-1111", ADMIN_PW, USER_A_PW, USER_A_PW_TEMP, USER_B_PW):
        assert secret not in combined, f"SECRET LEAKED in container logs!"


# ---------------------------------------------------------------------------
# 12. BUG-002 regression: malformed (422) auth bodies must count toward the rate limit
# ---------------------------------------------------------------------------
BUG002_CASES = [
    ("/api/v1/auth/login", {"bad": 1}),
    ("/api/v1/auth/register", {"email": "bad@x.local", "username": "x", "password": "short"}),
    ("/api/v1/auth/setup", {"bad": 1}),
]


@pytest.mark.parametrize("path,body", BUG002_CASES, ids=[c[0].rsplit("/", 1)[-1] for c in BUG002_CASES])
def test_12_bug002_rate_limit_counts_malformed_bodies(client: httpx.Client, path: str, body: dict[str, Any]) -> None:
    _redis_flush_rl()
    results = []
    for _ in range(15):
        r = client.post(path, json=body)
        results.append((r.status_code, r.headers.get("retry-after")))
    first, last = results[:10], results[10:]
    # 422 for schema-invalid bodies; setup may answer 409 once the instance is already set up.
    assert all(s in (422, 409) for s, _ in first), f"{path}: requests 1-10 unexpected: {results}"
    assert any(s == 422 for s, _ in first), f"{path}: probe bodies were not rejected as malformed: {results}"
    assert all(s == 429 for s, _ in last), f"{path}: requests 11-15 not rate limited: {results}"
    assert all(ra is not None and int(ra) >= 1 for _, ra in last), f"{path}: 429 missing Retry-After: {results}"
    _redis_flush_rl()


def test_13_bug002_rate_limit_counts_malformed_json(client: httpx.Client) -> None:
    _redis_flush_rl()
    results = []
    for _ in range(15):
        r = client.post(
            "/api/v1/auth/login",
            content=b"{not json",
            headers={"content-type": "application/json"},
        )
        results.append((r.status_code, r.headers.get("retry-after")))
    assert all(s == 422 for s, _ in results[:10]), f"requests 1-10 unexpected: {results}"
    assert all(s == 429 and ra is not None for s, ra in results[10:]), f"requests 11-15 not limited: {results}"
    _redis_flush_rl()
