"""Tests for LLM provider CRUD, encryption at rest, masking, SSRF policy, and tenant isolation."""

import logging
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.core.crypto import DecryptionError, decrypt_secret, encrypt_secret, mask_api_key
from app.core.ssrf import SSRFBlockedError, validate_provider_base_url
from app.db.models import LLMProvider
from app.services.providers import set_transport_override
from tests.conftest import TEST_MASTER_KEY_BYTES, create_and_login_user, setup_admin


def _mock_openai_transport(expected_key: str | None = None, *, status_code: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        if expected_key is not None:
            assert request.headers.get("Authorization") == f"Bearer {expected_key}"
        if status_code >= 400:
            return httpx.Response(status_code, text=f"upstream error with {expected_key or ''}")
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(
                200,
                json={"models": [{"name": "llama3.2-vision:latest"}, {"name": "qwen2.5:7b"}]},
            )
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "gpt-4o", "name": "GPT-4o"}, {"id": "gpt-3.5-turbo"}]},
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_crypto_roundtrip_unique_nonces_aad_and_masking():
    row_a = uuid.uuid4()
    row_b = uuid.uuid4()
    secret = "sk-test-openai-ABCD1234"

    ct1, nonce1 = encrypt_secret(
        secret, table="llm_providers", row_id=row_a, key=TEST_MASTER_KEY_BYTES
    )
    ct2, nonce2 = encrypt_secret(
        secret, table="llm_providers", row_id=row_a, key=TEST_MASTER_KEY_BYTES
    )
    assert nonce1 != nonce2
    assert len(nonce1) == 12
    assert ct1 != ct2
    assert secret.encode("utf-8") not in ct1

    assert (
        decrypt_secret(ct1, nonce1, table="llm_providers", row_id=row_a, key=TEST_MASTER_KEY_BYTES)
        == secret
    )

    # Swapping ciphertext to another row fails AAD check.
    with pytest.raises(DecryptionError):
        decrypt_secret(ct1, nonce1, table="llm_providers", row_id=row_b, key=TEST_MASTER_KEY_BYTES)

    # API key masking rules.
    assert mask_api_key("sk-test-openai-ABCD1234") == "sk-...1234"
    assert mask_api_key("xai-1234567890") == "xai-...7890"
    assert mask_api_key("abc") == "****"
    assert mask_api_key("1234567") == "****"
    assert mask_api_key(None) is None
    assert mask_api_key("") is None


async def test_provider_crud_encryption_masking_and_test_endpoint(client, db_session, caplog):
    caplog.set_level(logging.DEBUG)
    admin = await setup_admin(client)
    hdr = {"Authorization": f"Bearer {admin['access_token']}"}

    # Missing base_url for ollama / openai-compatible -> 422.
    for ptype in ("ollama", "openai-compatible"):
        r = await client.post("/api/v1/providers", headers=hdr, json={"name": ptype, "type": ptype})
        assert r.status_code == 422

    # Invalid provider type -> 422.
    bad_type = await client.post(
        "/api/v1/providers", headers=hdr, json={"name": "Bad", "type": "unknown-llm"}
    )
    assert bad_type.status_code == 422

    # Create all 5 provider types.
    secret = "sk-test-openai-ABCD1234"
    created_openai = await client.post(
        "/api/v1/providers",
        headers=hdr,
        json={"name": "OpenAI", "type": "openai", "api_key": secret},
    )
    assert created_openai.status_code == 201
    o_json = created_openai.json()
    assert o_json["api_key_hint"] == "sk-...1234"
    assert o_json["has_api_key"] is True
    assert secret not in created_openai.text
    assert "api_key_ciphertext" not in o_json
    assert "api_key_nonce" not in o_json

    for payload in [
        {"name": "Anthropic", "type": "anthropic", "api_key": "sk-ant-12345678"},
        {"name": "xAI", "type": "xai", "api_key": "xai-12345678"},
        {"name": "Local Ollama", "type": "ollama", "base_url": "http://127.0.0.1:11434"},
        {
            "name": "vLLM",
            "type": "openai-compatible",
            "base_url": "http://192.168.1.20:8000/v1",
            "api_key": "abc",
        },
    ]:
        r = await client.post("/api/v1/providers", headers=hdr, json=payload)
        assert r.status_code == 201, r.text
        if payload.get("api_key") == "abc":
            assert r.json()["api_key_hint"] == "****"
        if payload["type"] == "ollama":
            assert r.json()["api_key_hint"] is None
            assert r.json()["has_api_key"] is False

    # Verify DB ciphertext does not contain plaintext.
    prov_id = uuid.UUID(o_json["id"])
    row = (
        await db_session.execute(select(LLMProvider).where(LLMProvider.id == prov_id))
    ).scalar_one()
    orig_ct = row.api_key_ciphertext
    assert orig_ct is not None and secret.encode() not in orig_ct

    # PATCH omitting api_key preserves stored key.
    set_transport_override(_mock_openai_transport(expected_key=secret))
    patched_name = await client.patch(
        f"/api/v1/providers/{prov_id}", headers=hdr, json={"name": "OpenAI Prod"}
    )
    assert patched_name.status_code == 200
    await db_session.refresh(row)
    assert row.api_key_ciphertext == orig_ct

    test_ok = await client.post(f"/api/v1/providers/{prov_id}/test", headers=hdr)
    assert test_ok.status_code == 200
    assert test_ok.json()["ok"] is True
    assert test_ok.json()["latency_ms"] >= 0
    assert test_ok.json()["models"][0] == {
        "id": "gpt-4o",
        "name": "GPT-4o",
        "supports_vision": True,
    }

    # GET /models returns bare array (served from cache without extra HTTP call).
    models_resp = await client.get(f"/api/v1/providers/{prov_id}/models", headers=hdr)
    assert models_resp.status_code == 200
    models_payload = models_resp.json()
    assert isinstance(models_payload, list)
    assert len(models_payload) == 2
    assert models_payload[0] == {
        "id": "gpt-4o",
        "name": "GPT-4o",
        "supports_vision": True,
    }

    # Test 401 unauthorized scrubs API key from error text.
    set_transport_override(_mock_openai_transport(expected_key=secret, status_code=401))
    test_401 = await client.post(f"/api/v1/providers/{prov_id}/test", headers=hdr)
    assert test_401.status_code == 200
    assert test_401.json()["ok"] is False
    assert test_401.json()["error_code"] == "provider_unauthorized"
    assert secret not in (test_401.json()["error"] or "")

    # Unsaved provider test does not persist.
    set_transport_override(_mock_openai_transport(expected_key="sk-unsaved-9999"))
    unsaved = await client.post(
        "/api/v1/providers/test",
        headers=hdr,
        json={"type": "openai", "api_key": "sk-unsaved-9999"},
    )
    assert unsaved.status_code == 200
    assert unsaved.json()["ok"] is True
    list_all = await client.get("/api/v1/providers", headers=hdr)
    assert isinstance(list_all.json(), list)
    assert len(list_all.json()) == 5

    # PATCH with new api_key updates ciphertext and hint.
    new_secret = "sk-rotated-OPENAI9999"
    rotated = await client.patch(
        f"/api/v1/providers/{prov_id}", headers=hdr, json={"api_key": new_secret}
    )
    assert rotated.status_code == 200
    assert rotated.json()["api_key_hint"] == "sk-...9999"
    await db_session.refresh(row)
    assert row.api_key_ciphertext != orig_ct

    # DELETE provider -> 204 then 404.
    deleted = await client.delete(f"/api/v1/providers/{prov_id}", headers=hdr)
    assert deleted.status_code == 204
    assert (await client.get(f"/api/v1/providers/{prov_id}", headers=hdr)).status_code == 404

    # Logs must never contain raw API keys.
    assert secret not in caplog.text
    assert new_secret not in caplog.text
    assert "sk-unsaved-9999" not in caplog.text


async def test_provider_multi_user_isolation(client):
    admin = await setup_admin(client)
    admin_hdr = {"Authorization": f"Bearer {admin['access_token']}"}
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice@example.test", username="alice"
    )
    bob = await create_and_login_user(
        client, admin["access_token"], email="bob@example.test", username="bob"
    )
    alice_hdr = {"Authorization": f"Bearer {alice['access_token']}"}
    bob_hdr = {"Authorization": f"Bearer {bob['access_token']}"}

    # Admin creates server-wide provider.
    srv = await client.post(
        "/api/v1/providers",
        headers=admin_hdr,
        json={
            "name": "Shared OpenAI",
            "type": "openai",
            "scope": "server",
            "api_key": "sk-shared-123456",
        },
    )
    assert srv.status_code == 201
    srv_id = srv.json()["id"]

    # Standard user cannot create, modify, or delete server-wide providers -> 403.
    assert (
        await client.post(
            "/api/v1/providers",
            headers=alice_hdr,
            json={"name": "Rogue", "type": "openai", "scope": "server"},
        )
    ).status_code == 403
    assert (
        await client.patch(f"/api/v1/providers/{srv_id}", headers=alice_hdr, json={"name": "Hack"})
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/providers/{srv_id}", headers=alice_hdr)
    ).status_code == 403

    # Standard user can read and test server-wide provider.
    set_transport_override(_mock_openai_transport(expected_key="sk-shared-123456"))
    assert (await client.get(f"/api/v1/providers/{srv_id}", headers=alice_hdr)).status_code == 200
    test_srv = await client.post(f"/api/v1/providers/{srv_id}/test", headers=alice_hdr)
    assert test_srv.json()["ok"] is True

    # Bob creates a personal provider.
    bob_prov = await client.post(
        "/api/v1/providers",
        headers=bob_hdr,
        json={"name": "Bob Key", "type": "openai", "api_key": "sk-bob-secret-5555"},
    )
    assert bob_prov.status_code == 201
    bob_id = bob_prov.json()["id"]

    # Alice sees only server-wide provider, never Bob's.
    alice_list = await client.get("/api/v1/providers", headers=alice_hdr)
    assert isinstance(alice_list.json(), list)
    assert [p["id"] for p in alice_list.json()] == [srv_id]

    # Both Alice AND Admin receive 404 when attempting to access/mutate Bob's personal provider.
    for other_hdr in (alice_hdr, admin_hdr):
        assert (
            await client.get(f"/api/v1/providers/{bob_id}", headers=other_hdr)
        ).status_code == 404
        assert (
            await client.patch(
                f"/api/v1/providers/{bob_id}", headers=other_hdr, json={"name": "Stolen"}
            )
        ).status_code == 404
        assert (
            await client.delete(f"/api/v1/providers/{bob_id}", headers=other_hdr)
        ).status_code == 404
        assert (
            await client.post(f"/api/v1/providers/{bob_id}/test", headers=other_hdr)
        ).status_code == 404
        assert (
            await client.get(f"/api/v1/providers/{bob_id}/models", headers=other_hdr)
        ).status_code == 404


async def test_ssrf_policy_admin_vs_user_and_toggle(client):
    admin = await setup_admin(client)
    admin_hdr = {"Authorization": f"Bearer {admin['access_token']}"}
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice@example.test", username="alice"
    )
    alice_hdr = {"Authorization": f"Bearer {alice['access_token']}"}

    # Link-local / metadata / non-HTTP URLs blocked for EVERYONE including Admin.
    for bad_url in (
        "http://169.254.169.254/latest/meta-data",
        "http://169.254.170.2/v2/credentials",
        "http://[fe80::1]:8000",
        "http://[::ffff:169.254.169.254]/",
        "http://metadata.google.internal/computeMetadata/v1",
        "file:///etc/passwd",
        "http://user:pass@api.openai.com/v1",
    ):
        for hdr in (admin_hdr, alice_hdr):
            r = await client.post(
                "/api/v1/providers",
                headers=hdr,
                json={"name": "Bad", "type": "openai-compatible", "base_url": bad_url},
            )
            assert r.status_code == 400, f"{bad_url} was not blocked (status={r.status_code})"
            assert r.json()["code"] == "ssrf_blocked"

            t = await client.post(
                "/api/v1/providers/test",
                headers=hdr,
                json={"type": "openai-compatible", "base_url": bad_url},
            )
            assert t.status_code == 400

    # Loopback / RFC1918 allowed for Admin, blocked for standard user by default.
    for local_url in (
        "http://127.0.0.1:11434",
        "http://localhost:11434",
        "http://10.0.0.5:11434",
        "http://172.17.0.1:11434",
        "http://192.168.1.50:11434",
    ):
        admin_ok = await client.post(
            "/api/v1/providers",
            headers=admin_hdr,
            json={"name": "Local", "type": "ollama", "base_url": local_url},
        )
        assert admin_ok.status_code == 201, admin_ok.text

        user_blocked = await client.post(
            "/api/v1/providers",
            headers=alice_hdr,
            json={"name": "Local", "type": "ollama", "base_url": local_url},
        )
        assert user_blocked.status_code == 400
        assert user_blocked.json()["code"] == "ssrf_blocked"

    # Admin enables allow_user_local_providers -> standard user can now configure local Ollama.
    toggle = await client.patch(
        "/api/v1/admin/settings",
        headers=admin_hdr,
        json={"allow_user_local_providers": True},
    )
    assert toggle.status_code == 200
    assert toggle.json()["allow_user_local_providers"] is True

    user_now_ok = await client.post(
        "/api/v1/providers",
        headers=alice_hdr,
        json={"name": "Alice Ollama", "type": "ollama", "base_url": "http://127.0.0.1:11434"},
    )
    assert user_now_ok.status_code == 201

    # DNS resolution SSRF check (hostname resolving to metadata/private IP).
    import ipaddress

    with pytest.raises(SSRFBlockedError):
        await validate_provider_base_url(
            "http://evil.example.com",
            allow_private=True,
            resolver=lambda _h, _p: [ipaddress.ip_address("169.254.169.254")],
        )
    with pytest.raises(SSRFBlockedError):
        await validate_provider_base_url(
            "http://internal.example.com",
            allow_private=False,
            resolver=lambda _h, _p: [ipaddress.ip_address("10.1.2.3")],
        )
