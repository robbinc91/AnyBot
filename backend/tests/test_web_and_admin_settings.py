"""Admin M2 settings encryption, web_search backends, and pinned-IP SSRF guard (AC-9.1–9.3)."""

import ipaddress

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.ssrf import SSRFBlockedError, validate_and_resolve_public_url
from app.db.models import AppSetting
from app.services.web_tools import (
    html_to_markdown,
    run_web_fetch,
    run_web_search,
    set_ssrf_resolver_override,
    set_web_transport_override,
)
from tests.conftest import setup_admin


@pytest.mark.asyncio
async def test_admin_settings_m2_and_encrypted_search_key(
    client: AsyncClient, db_session: AsyncSession
):
    admin = await setup_admin(client)
    headers = {"Authorization": f"Bearer {admin['access_token']}"}

    patch_resp = await client.patch(
        "/api/v1/admin/settings",
        headers=headers,
        json={
            "web_search_backend": "brave",
            "web_search_base_url": "",
            "web_search_api_key": "BSA-super-secret-key-9876",
            "sandbox_cpu_limit": 2.0,
            "sandbox_memory_mb": 1024,
            "sandbox_timeout_seconds": 90,
            "memory_injection_budget": 3000,
        },
    )
    assert patch_resp.status_code == 200, patch_resp.text
    data = patch_resp.json()
    assert data["web_search_backend"] == "brave"
    assert data["web_search_api_key_configured"] is True
    assert data["web_search_api_key_hint"] == "BSA-...9876"
    assert "BSA-super-secret-key-9876" not in patch_resp.text
    assert data["sandbox_cpu_limit"] == 2.0
    assert data["sandbox_memory_mb"] == 1024
    assert data["sandbox_timeout_seconds"] == 90
    assert data["memory_injection_budget"] == 3000

    # Confirm ciphertext stored in DB, never plaintext
    row = (
        await db_session.execute(
            select(AppSetting).where(AppSetting.key == "web_search_api_key_encrypted")
        )
    ).scalar_one()
    assert isinstance(row.value, dict)
    assert "ciphertext" in row.value and "nonce" in row.value
    assert "BSA-super-secret-key-9876" not in str(row.value)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/secret",
        "http://[::1]/secret",
        "http://localhost/admin",
        "http://sub.localhost/admin",
        "http://10.0.0.5/internal",
        "http://172.16.0.10/internal",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://[fe80::1]/link",
        "http://[fc00::1]/ula",
        "http://[fd12:3456::1]/ula",
        "http://[::ffff:127.0.0.1]/mapped",
        "http://[::ffff:169.254.169.254]/mapped",
        "http://[::ffff:10.0.0.1]/mapped",
        "http://metadata.google.internal/computeMetadata/v1/",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "https://user:pass@example.com/secret",
    ],
)
@pytest.mark.asyncio
async def test_ssrf_blocks_all_forbidden_urls(url: str):
    with pytest.raises(SSRFBlockedError):
        await validate_and_resolve_public_url(url)


@pytest.mark.asyncio
async def test_web_fetch_pins_ip_blocks_redirects_and_converts_html():
    try:
        # Resolve example.com to public IP 93.184.216.34; evil.test redirects to 169.254.169.254
        def fake_resolver(host: str, _port: int):
            if host == "example.com":
                return [ipaddress.ip_address("93.184.216.34")]
            if host == "redir.example":
                return [ipaddress.ip_address("93.184.216.35")]
            if host == "loop.example":
                return [ipaddress.ip_address("93.184.216.36")]
            return [ipaddress.ip_address("127.0.0.1")]

        seen_reqs: list[httpx.Request] = []

        def mock_http(req: httpx.Request) -> httpx.Response:
            seen_reqs.append(req)
            if req.url.host == "93.184.216.34":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html; charset=utf-8"},
                    text=(
                        "<html><head><title>Example Page</title></head>"
                        "<body><nav>menu</nav><script>alert(1)</script>"
                        "<h1>Hello</h1><p>Read <a href='/docs'>the docs</a>.</p></body></html>"
                    ),
                )
            if req.url.host == "93.184.216.35":
                return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/"})
            if req.url.host == "93.184.216.36":
                return httpx.Response(302, headers={"location": "https://loop.example/again"})
            return httpx.Response(404)

        set_ssrf_resolver_override(fake_resolver)
        set_web_transport_override(httpx.MockTransport(mock_http))
        settings = get_settings()

        res = await run_web_fetch(settings, url="https://example.com/article")
        assert res["title"] == "Example Page"
        assert res["url"] == "https://example.com/article"
        assert "# Hello" in res["content"]
        assert "[the docs](https://example.com/docs)" in res["content"]
        assert "alert(1)" not in res["content"]
        assert "menu" not in res["content"]
        # Verify request connected directly to pinned IP with original Host header
        assert seen_reqs[0].url.host == "93.184.216.34"
        assert seen_reqs[0].headers["host"] == "example.com"

        # Redirect to metadata IP is blocked
        blocked = await run_web_fetch(settings, url="http://redir.example/go")
        assert blocked.get("blocked") is True

        # Too many redirects blocked
        looped = await run_web_fetch(settings, url="https://loop.example/start")
        assert looped.get("blocked") is True
        assert "redirects" in looped["error"].lower()
    finally:
        set_ssrf_resolver_override(None)
        set_web_transport_override(None)


@pytest.mark.asyncio
async def test_web_search_all_backends(client: AsyncClient, db_session: AsyncSession, app_instance):
    admin = await setup_admin(client)
    headers = {"Authorization": f"Bearer {admin['access_token']}"}
    settings = app_instance.dependency_overrides[get_settings]()

    cases = [
        (
            "searxng",
            None,
            {"results": [{"title": "S1", "url": "https://s1.test", "content": "snip1"}]},
        ),
        (
            "brave",
            "BSA-12345678",
            {
                "web": {
                    "results": [{"title": "B1", "url": "https://b1.test", "description": "snipB"}]
                }
            },
        ),
        (
            "tavily",
            "tvly-12345678",
            {"results": [{"title": "T1", "url": "https://t1.test", "content": "snipT"}]},
        ),
        (
            "serper",
            "serp-12345678",
            {"organic": [{"title": "G1", "link": "https://g1.test", "snippet": "snipG"}]},
        ),
    ]
    try:
        for backend, api_key, payload in cases:
            await client.patch(
                "/api/v1/admin/settings",
                headers=headers,
                json={"web_search_backend": backend, "web_search_api_key": api_key or ""},
            )
            set_web_transport_override(
                httpx.MockTransport(lambda _req, p=payload: httpx.Response(200, json=p))
            )
            res = await run_web_search(db_session, settings, query="anybot", max_results=3)
            assert res["backend"] == backend
            assert len(res["results"]) == 1, res
            assert res["results"][0]["url"].startswith("https://")
    finally:
        set_web_transport_override(None)


def test_html_to_markdown_helper():
    title, md = html_to_markdown(
        "<html><title>T</title><body><h2>Sub</h2><ul><li>One</li><li>Two</li></ul></body></html>"
    )
    assert title == "T"
    assert "## Sub" in md
    assert "- One" in md and "- Two" in md


@pytest.mark.asyncio
async def test_web_search_backend_none_disables_search(
    client: AsyncClient, db_session: AsyncSession
):
    admin = await setup_admin(client)
    headers = {"Authorization": f"Bearer {admin['access_token']}"}
    resp = await client.patch(
        "/api/v1/admin/settings",
        headers=headers,
        json={"web_search_backend": "none"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["web_search_backend"] == "none"

    # Must not attempt any outbound HTTP request when disabled
    called = False

    def _fail(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        raise AssertionError("Should not call search backend when disabled")

    set_web_transport_override(httpx.MockTransport(_fail))
    try:
        result = await run_web_search(db_session, get_settings(), query="anybot")
        assert result["backend"] == "none"
        assert result["disabled"] is True
        assert result["results"] == []
        assert not called
    finally:
        set_web_transport_override(None)
