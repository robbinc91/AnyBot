"""Persistent memory CRUD, scopes, search fallback, auto-injection, and isolation (AC-7.1–7.4)."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.memory import build_memory_context, create_memory, search_memories
from tests.conftest import create_and_login_user, setup_admin


@pytest.mark.asyncio
async def test_memory_crud_scopes_and_bare_array(client: AsyncClient):
    admin = await setup_admin(client)
    token = admin["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Get user's default bot
    bots = (await client.get("/api/v1/bots", headers=headers)).json()
    bot_id = bots[0]["id"]

    # Create global memory
    g_resp = await client.post(
        "/api/v1/memories",
        headers=headers,
        json={
            "content": "User prefers concise Python examples.",
            "scope": "global",
            "tags": ["Python", "style"],
        },
    )
    assert g_resp.status_code == 201, g_resp.text
    g_mem = g_resp.json()
    assert g_mem["scope"] == "global"
    assert g_mem["bot_id"] is None
    assert g_mem["source"] == "manual"
    assert g_mem["tags"] == ["python", "style"]

    # Create bot-scoped memory
    b_resp = await client.post(
        "/api/v1/memories",
        headers=headers,
        json={
            "content": "Project uses FastAPI and PostgreSQL 16.",
            "scope": "bot",
            "bot_id": bot_id,
        },
    )
    assert b_resp.status_code == 201, b_resp.text
    b_mem = b_resp.json()
    assert b_mem["scope"] == "bot"
    assert b_mem["bot_id"] == bot_id

    # Invalid scope/bot_id combos rejected
    assert (
        await client.post(
            "/api/v1/memories",
            headers=headers,
            json={"content": "bad", "scope": "bot"},
        )
    ).status_code == 422
    assert (
        await client.post(
            "/api/v1/memories",
            headers=headers,
            json={"content": "bad", "scope": "global", "bot_id": bot_id},
        )
    ).status_code == 422

    # List endpoint returns bare JSON array
    all_list = await client.get("/api/v1/memories", headers=headers)
    assert all_list.status_code == 200
    assert isinstance(all_list.json(), list)
    assert len(all_list.json()) == 2

    # Filter by scope and search query
    global_only = (await client.get("/api/v1/memories?scope=global", headers=headers)).json()
    assert len(global_only) == 1 and global_only[0]["id"] == g_mem["id"]

    bot_only = (
        await client.get(f"/api/v1/memories?scope=bot&bot_id={bot_id}", headers=headers)
    ).json()
    assert len(bot_only) == 1 and bot_only[0]["id"] == b_mem["id"]

    searched = (await client.get("/api/v1/memories?q=PostgreSQL", headers=headers)).json()
    assert len(searched) == 1 and searched[0]["id"] == b_mem["id"]

    # Patch & delete
    patched = await client.patch(
        f"/api/v1/memories/{g_mem['id']}",
        headers=headers,
        json={"content": "User prefers terse Python 3.12 examples.", "tags": ["py312"]},
    )
    assert patched.status_code == 200
    assert patched.json()["content"] == "User prefers terse Python 3.12 examples."
    assert patched.json()["tags"] == ["py312"]

    assert (
        await client.delete(f"/api/v1/memories/{g_mem['id']}", headers=headers)
    ).status_code == 204
    assert (await client.get(f"/api/v1/memories/{g_mem['id']}", headers=headers)).status_code == 404


@pytest.mark.asyncio
async def test_memory_isolation_even_for_admin(client: AsyncClient):
    admin = await setup_admin(client)
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice@example.test", username="alice"
    )
    alice_headers = {"Authorization": f"Bearer {alice['access_token']}"}

    created = (
        await client.post(
            "/api/v1/memories",
            headers=alice_headers,
            json={"content": "Alice secret preference", "scope": "global"},
        )
    ).json()
    mid = created["id"]

    # Even Admin cannot read, patch, or delete Alice's memories
    assert (await client.get(f"/api/v1/memories/{mid}", headers=admin_headers)).status_code == 404
    assert (
        await client.patch(f"/api/v1/memories/{mid}", headers=admin_headers, json={"content": "x"})
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/memories/{mid}", headers=admin_headers)
    ).status_code == 404
    assert (await client.get("/api/v1/memories", headers=admin_headers)).json() == []


@pytest.mark.asyncio
async def test_memory_cosine_scoring_and_injection_budget(
    client: AsyncClient, db_session: AsyncSession
):
    admin = await setup_admin(client)
    user_id = uuid.UUID(admin["user"]["id"])

    # Create 20 memories with different embeddings
    for i in range(20):
        emb = [1.0, 0.0, 0.0] if i == 5 else [0.0, 1.0, 0.0]
        await create_memory(
            db_session,
            user_id=user_id,
            content=f"Memory item {i}: " + ("x" * 180),
            scope="global",
            source="tool",
            embedding=emb,
        )
    await db_session.commit()

    # Cosine search ranks item 5 first
    hits = await search_memories(
        db_session,
        user_id=user_id,
        query="unrelated",
        query_embedding=[1.0, 0.0, 0.0],
        limit=5,
    )
    assert hits and "Memory item 5:" in hits[0].content

    # Default max_items=15 caps count
    ctx_items = await build_memory_context(
        db_session,
        user_id=user_id,
        bot_id=None,
        query="Memory",
        budget_chars=4000,
        max_items=15,
    )
    bullet_lines = [ln for ln in ctx_items.splitlines() if ln.startswith("- (")]
    assert len(bullet_lines) == 15
    assert len(ctx_items) <= 4000

    # Char budget strictly caps length
    ctx_small = await build_memory_context(
        db_session,
        user_id=user_id,
        bot_id=None,
        query="Memory",
        budget_chars=500,
        max_items=15,
    )
    assert len(ctx_small) <= 500
