"""MCP tests: scoping, stdio gate, AES-GCM secrets, SSRF guard, discovery, runtime isolation."""

import ipaddress
import json
import sys
import uuid

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import MCPServer
from app.services.mcp_client import set_mcp_resolver_override, set_mcp_transport_override
from app.services.providers import set_transport_override
from tests.conftest import create_and_login_user, setup_admin


def _public_resolver(host: str, port: int):
    return [ipaddress.ip_address("93.184.216.34")]


def _private_resolver(host: str, port: int):
    return [ipaddress.ip_address("10.0.0.5")]


def _openai_sse(chunks: list[dict]) -> httpx.Response:
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
    lines.append("data: [DONE]\n\n")
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content="".join(lines).encode("utf-8"),
    )


def _mock_mcp_rpc(tools: list[dict], call_handler=None):
    async def _handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(405)
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"mcp-session-id": "sess-123"},
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "serverInfo": {"name": "mock", "version": "1.0"},
                    },
                },
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}},
            )
        if method == "tools/call" and call_handler is not None:
            return await call_handler(request, body)
        return httpx.Response(
            400, json={"jsonrpc": "2.0", "id": req_id, "error": {"message": "bad"}}
        )

    return httpx.MockTransport(_handler)


@pytest.mark.asyncio
async def test_mcp_permissions_encryption_and_bare_arrays(
    client: AsyncClient, db_session: AsyncSession
):
    set_mcp_resolver_override(_public_resolver)
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="mcp_a@example.test", username="mcp_a"
    )
    bob = await create_and_login_user(
        client, admin["access_token"], email="mcp_b@example.test", username="mcp_b"
    )
    admin_h = {"Authorization": f"Bearer {admin['access_token']}"}
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
    bob_h = {"Authorization": f"Bearer {bob['access_token']}"}

    # Standard user cannot create server-scoped MCP or stdio MCP
    assert (
        await client.post(
            "/api/v1/mcp/servers",
            headers=alice_h,
            json={
                "name": "Shared Try",
                "transport": "streamable-http",
                "scope": "server",
                "url": "https://example.com/mcp",
            },
        )
    ).status_code == 403

    assert (
        await client.post(
            "/api/v1/mcp/servers",
            headers=alice_h,
            json={
                "name": "Stdio Try",
                "transport": "stdio",
                "scope": "personal",
                "command": "echo",
                "args": ["hi"],
            },
        )
    ).status_code == 403

    # Admin creates server-scoped MCP with encrypted headers/env
    srv_resp = await client.post(
        "/api/v1/mcp/servers",
        headers=admin_h,
        json={
            "name": "Org Docs",
            "transport": "streamable-http",
            "scope": "server",
            "url": "https://example.com/mcp",
            "headers": {"Authorization": "Bearer super-secret-mcp-token"},
            "env": {"API_SECRET": "top-secret-env-value"},
        },
    )
    assert srv_resp.status_code == 201, srv_resp.text
    srv = srv_resp.json()
    srv_id = srv["id"]
    assert srv["scope"] == "server"
    assert srv["user_id"] is None
    assert srv["has_headers"] is True
    assert srv["has_env"] is True
    assert "super-secret-mcp-token" not in srv_resp.text
    assert "top-secret-env-value" not in srv_resp.text

    # Confirm ciphertext in DB, never plaintext
    db_row = (
        await db_session.execute(select(MCPServer).where(MCPServer.id == uuid.UUID(srv_id)))
    ).scalar_one()
    assert db_row.secrets_ciphertext is not None
    assert b"super-secret-mcp-token" not in db_row.secrets_ciphertext
    assert b"top-secret-env-value" not in db_row.secrets_ciphertext

    # Alice can view server-scoped MCP read-only, cannot modify/delete/refresh it
    listed = await client.get("/api/v1/mcp/servers", headers=alice_h)
    assert listed.status_code == 200
    assert isinstance(listed.json(), list)
    assert any(s["id"] == srv_id for s in listed.json())
    assert (await client.get(f"/api/v1/mcp/servers/{srv_id}", headers=alice_h)).status_code == 200
    assert (
        await client.patch(f"/api/v1/mcp/servers/{srv_id}", headers=alice_h, json={"name": "Nope"})
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/mcp/servers/{srv_id}", headers=alice_h)
    ).status_code == 403
    assert (
        await client.post(f"/api/v1/mcp/servers/{srv_id}/refresh", headers=alice_h)
    ).status_code == 403

    # Alice creates personal MCP; Bob & Admin get 404 (strict isolation)
    pers_resp = await client.post(
        "/api/v1/mcp/servers",
        headers=alice_h,
        json={
            "name": "Alice Personal",
            "transport": "streamable-http",
            "scope": "personal",
            "url": "https://example.com/alice-mcp",
        },
    )
    assert pers_resp.status_code == 201
    pers_id = pers_resp.json()["id"]
    for h in (bob_h, admin_h):
        assert (await client.get(f"/api/v1/mcp/servers/{pers_id}", headers=h)).status_code == 404
        assert (
            await client.patch(f"/api/v1/mcp/servers/{pers_id}", headers=h, json={"name": "x"})
        ).status_code == 404
        assert (await client.delete(f"/api/v1/mcp/servers/{pers_id}", headers=h)).status_code == 404


@pytest.mark.asyncio
async def test_mcp_ssrf_protection_blocks_private_and_metadata_urls(client: AsyncClient):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="ssrf@example.test", username="ssrfuser"
    )
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}

    for bad_url in (
        "http://127.0.0.1:8000/mcp",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.10/mcp",
        "http://[::1]:8080/mcp",
        "file:///etc/passwd",
    ):
        resp = await client.post(
            "/api/v1/mcp/servers",
            headers=alice_h,
            json={"name": "Bad", "transport": "streamable-http", "url": bad_url},
        )
        assert resp.status_code == 422, f"Expected SSRF block for {bad_url}, got {resp.status_code}"

    # DNS resolving to RFC1918 is also blocked
    set_mcp_resolver_override(_private_resolver)
    dns_resp = await client.post(
        "/api/v1/mcp/servers",
        headers=alice_h,
        json={"name": "Rebind", "transport": "sse", "url": "https://internal.example/mcp"},
    )
    assert dns_resp.status_code == 422


@pytest.mark.asyncio
async def test_mcp_discovery_tool_execution_and_failure_isolation(
    client: AsyncClient, db_session: AsyncSession
):
    set_mcp_resolver_override(_public_resolver)
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="mcp_run@example.test", username="mcp_run"
    )
    admin_h = {"Authorization": f"Bearer {admin['access_token']}"}
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}

    prov_resp = await client.post(
        "/api/v1/providers",
        headers=admin_h,
        json={
            "name": "Mock OpenAI",
            "type": "openai",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test-mcp-1234567890",
            "scope": "server",
        },
    )
    provider_id = prov_resp.json()["id"]

    # Create & refresh MCP server
    srv_resp = await client.post(
        "/api/v1/mcp/servers",
        headers=alice_h,
        json={
            "name": "Weather API",
            "transport": "streamable-http",
            "url": "https://example.com/weather",
            "headers": {"X-Api-Key": "secret-weather-key"},
        },
    )
    srv_id = srv_resp.json()["id"]

    seen_auth_header: list[str] = []

    async def _call_ok(request: httpx.Request, body: dict) -> httpx.Response:
        seen_auth_header.append(request.headers.get("x-api-key", ""))
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"content": [{"type": "text", "text": "Sunny 24C"}]},
            },
        )

    set_mcp_transport_override(
        _mock_mcp_rpc(
            [
                {
                    "name": "get_forecast",
                    "description": "Get weather",
                    "inputSchema": {"type": "object"},
                }
            ],
            call_handler=_call_ok,
        )
    )

    ref_resp = await client.post(f"/api/v1/mcp/servers/{srv_id}/refresh", headers=alice_h)
    assert ref_resp.status_code == 200
    assert ref_resp.json()["health_status"] == "healthy"
    assert ref_resp.json()["tool_count"] == 1

    tools_resp = await client.get(f"/api/v1/mcp/servers/{srv_id}/tools", headers=alice_h)
    assert tools_resp.status_code == 200
    tools_list = tools_resp.json()
    assert isinstance(tools_list, list) and len(tools_list) == 1
    namespaced = tools_list[0]["namespaced_name"]
    assert namespaced == "mcp__weather_api__get_forecast"

    # Enable MCP on bot (auto_all to test execution cleanly)
    bot_resp = await client.post(
        "/api/v1/bots",
        headers=alice_h,
        json={
            "name": "WeatherBot",
            "provider_id": provider_id,
            "model_id": "gpt-test",
            "enabled_tools": {
                "memory": False,
                "shell": False,
                "web_search": False,
                "mcp_server_ids": [srv_id],
            },
            "execution_policy": "auto_all",
        },
    )
    bot_id = bot_resp.json()["id"]
    conv_id = (
        await client.post("/api/v1/conversations", headers=alice_h, json={"bot_id": bot_id})
    ).json()["id"]

    turn = 0

    async def _llm_handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn
        turn += 1
        if turn == 1:
            return _openai_sse(
                [
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "call_mcp_1",
                                            "function": {
                                                "name": namespaced,
                                                "arguments": '{"city": "Havana"}',
                                            },
                                        }
                                    ]
                                },
                                "finish_reason": None,
                            }
                        ]
                    },
                    {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
                ]
            )
        return _openai_sse(
            [
                {"choices": [{"delta": {"content": "It is Sunny 24C."}, "finish_reason": None}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            ]
        )

    set_transport_override(httpx.MockTransport(_llm_handler))

    sse_resp = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers=alice_h,
        json={"content": "Weather?"},
    )
    assert sse_resp.status_code == 200
    assert "tool_call_result" in sse_resp.text
    assert "Sunny 24C" in sse_resp.text
    assert seen_auth_header == ["secret-weather-key"]

    # Now simulate MCP failure -> chat still finishes cleanly & server marked unhealthy
    async def _fail_transport(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    set_mcp_transport_override(httpx.MockTransport(_fail_transport))
    turn = 0
    sse_fail = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        headers=alice_h,
        json={"content": "Weather again?"},
    )
    assert sse_fail.status_code == 200
    assert '"status": "error"' in sse_fail.text
    assert "message_end" in sse_fail.text

    srv_after = (await client.get(f"/api/v1/mcp/servers/{srv_id}", headers=alice_h)).json()
    assert srv_after["health_status"] == "unhealthy"
    assert srv_after["last_error"] is not None
    assert "secret-weather-key" not in srv_after["last_error"]


@pytest.mark.asyncio
async def test_admin_stdio_mcp_discovery(client: AsyncClient):
    admin = await setup_admin(client)
    admin_h = {"Authorization": f"Bearer {admin['access_token']}"}
    init_res = {"protocolVersion": "2024-11-05", "capabilities": {}}
    list_res = {
        "tools": [{"name": "ping", "description": "pong", "inputSchema": {"type": "object"}}]
    }
    script = (
        "import sys, json\n"
        "for line in sys.stdin:\n"
        "  msg = json.loads(line)\n"
        "  mid = msg.get('id')\n"
        "  m = msg.get('method')\n"
        "  if m == 'initialize':\n"
        f"    print(json.dumps({{'jsonrpc':'2.0','id':mid,'result':{init_res!r}}}), flush=True)\n"
        "  elif m == 'tools/list':\n"
        f"    print(json.dumps({{'jsonrpc':'2.0','id':mid,'result':{list_res!r}}}), flush=True)\n"
    )
    create_resp = await client.post(
        "/api/v1/mcp/servers",
        headers=admin_h,
        json={
            "name": "Local Ping",
            "transport": "stdio",
            "scope": "server",
            "command": sys.executable,
            "args": ["-c", script],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    sid = create_resp.json()["id"]

    ref_resp = await client.post(f"/api/v1/mcp/servers/{sid}/refresh", headers=admin_h)
    assert ref_resp.status_code == 200
    assert ref_resp.json()["health_status"] == "healthy"
    assert ref_resp.json()["tool_count"] == 1
