"""Tests for custom bots, conversations, search, model overrides, and tenant isolation."""

import uuid

from sqlalchemy import select

from app.db.models import Bot, Conversation, Message
from tests.conftest import create_and_login_user, setup_admin


async def test_bots_crud_duplicate_validation_and_bare_array(client, db_session):
    admin = await setup_admin(client)
    hdr = {"Authorization": f"Bearer {admin['access_token']}"}

    # GET /bots returns bare JSON array containing default bot.
    initial_resp = await client.get("/api/v1/bots", headers=hdr)
    assert initial_resp.status_code == 200
    initial_bots = initial_resp.json()
    assert isinstance(initial_bots, list)
    assert len(initial_bots) == 1
    assert initial_bots[0]["is_default"] is True
    default_bot_id = initial_bots[0]["id"]

    # Create provider for bot reference.
    prov = await client.post(
        "/api/v1/providers",
        headers=hdr,
        json={"name": "OpenAI", "type": "openai", "api_key": "sk-test-12345678"},
    )
    assert prov.status_code == 201
    prov_id = prov.json()["id"]

    # Create custom bot with all fields.
    create_resp = await client.post(
        "/api/v1/bots",
        headers=hdr,
        json={
            "name": "Coder",
            "description": "Helps write code",
            "avatar_icon": "code",
            "system_prompt": "You are an expert programmer.",
            "provider_id": prov_id,
            "model_id": "gpt-4o",
            "temperature": 0.2,
            "enabled_tools": {
                "memory": True,
                "shell": True,
                "web_search": False,
                "mcp_server_ids": ["srv-1"],
            },
            "execution_policy": "approve_every",
        },
    )
    assert create_resp.status_code == 201
    bot = create_resp.json()
    assert bot["name"] == "Coder"
    assert bot["avatar_icon"] == "code"
    assert bot["provider_id"] == prov_id
    assert bot["temperature"] == 0.2
    assert bot["enabled_tools"]["shell"] is True
    assert bot["execution_policy"] == "approve_every"
    assert bot["is_default"] is False
    bot_id = bot["id"]

    # Validation errors -> 422.
    assert (
        await client.post("/api/v1/bots", headers=hdr, json={"temperature": 0.5})
    ).status_code == 422
    assert (
        await client.post("/api/v1/bots", headers=hdr, json={"name": "Bad", "temperature": 5.0})
    ).status_code == 422
    assert (
        await client.post("/api/v1/bots", headers=hdr, json={"name": "Bad", "temperature": -0.5})
    ).status_code == 422

    # Non-existent provider_id -> 404.
    assert (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={"name": "BadProv", "provider_id": str(uuid.uuid4())},
        )
    ).status_code == 404

    # PATCH updates only specified field.
    patched = await client.patch(f"/api/v1/bots/{bot_id}", headers=hdr, json={"temperature": 0.9})
    assert patched.status_code == 200
    assert patched.json()["temperature"] == 0.9
    assert patched.json()["name"] == "Coder"

    # Duplicate bot & duplicate default bot.
    dup = await client.post(f"/api/v1/bots/{bot_id}/duplicate", headers=hdr)
    assert dup.status_code == 201
    assert dup.json()["name"] == "Coder (copy)"
    assert dup.json()["id"] != bot_id
    assert dup.json()["is_default"] is False

    dup_default = await client.post(f"/api/v1/bots/{default_bot_id}/duplicate", headers=hdr)
    assert dup_default.status_code == 201
    assert dup_default.json()["is_default"] is False

    # Edit duplicate leaves original untouched.
    await client.patch(f"/api/v1/bots/{dup.json()['id']}", headers=hdr, json={"name": "Edited"})
    orig = await client.get(f"/api/v1/bots/{bot_id}", headers=hdr)
    assert orig.json()["name"] == "Coder"

    # Deleting default bot is blocked in Milestone 5 (AC-14.1, §17.1).
    del_def = await client.delete(f"/api/v1/bots/{default_bot_id}", headers=hdr)
    assert del_def.status_code == 409
    assert del_def.json()["code"] == "default_bot_undeletable"
    remaining = (
        (await db_session.execute(select(Bot).where(Bot.is_default.is_(True)))).scalars().all()
    )
    assert len(remaining) == 1


async def test_bot_delete_archive_default_and_delete_mode(client, db_session):
    admin = await setup_admin(client)
    hdr = {"Authorization": f"Bearer {admin['access_token']}"}

    b1 = (await client.post("/api/v1/bots", headers=hdr, json={"name": "ArchBot"})).json()
    b2 = (await client.post("/api/v1/bots", headers=hdr, json={"name": "DelBot"})).json()

    c1 = (await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": b1["id"]})).json()
    c2 = (await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": b2["id"]})).json()

    # Invalid conversations query param -> 422.
    bad_del = await client.delete(f"/api/v1/bots/{b1['id']}?conversations=invalid", headers=hdr)
    assert bad_del.status_code == 422

    # Omitting conversations defaults to archive (§13).
    del_arch = await client.delete(f"/api/v1/bots/{b1['id']}", headers=hdr)
    assert del_arch.status_code == 204

    conv1_db = (
        await db_session.execute(select(Conversation).where(Conversation.id == uuid.UUID(c1["id"])))
    ).scalar_one()
    assert conv1_db.bot_id is None
    assert conv1_db.is_archived is True

    # Default conversation list hides archived; archived=true reveals it.
    active_list = (await client.get("/api/v1/conversations", headers=hdr)).json()
    assert isinstance(active_list, list)
    assert all(c["id"] != c1["id"] for c in active_list)
    arch_list = (await client.get("/api/v1/conversations?archived=true", headers=hdr)).json()
    assert [c["id"] for c in arch_list] == [c1["id"]]

    # Archived conversation remains readable; sending a message returns 409 (read-only).
    assert (await client.get(f"/api/v1/conversations/{c1['id']}", headers=hdr)).status_code == 200
    send_arch = await client.post(
        f"/api/v1/conversations/{c1['id']}/messages",
        headers=hdr,
        json={"content": "hello"},
    )
    assert send_arch.status_code == 409
    assert send_arch.json()["code"] == "conversation_archived"

    # Deleting with ?conversations=delete removes conversations.
    del_wipe = await client.delete(f"/api/v1/bots/{b2['id']}?conversations=delete", headers=hdr)
    assert del_wipe.status_code == 204
    assert (await client.get(f"/api/v1/conversations/{c2['id']}", headers=hdr)).status_code == 404


async def test_conversations_crud_search_overrides_and_isolation(client, db_session):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice@example.test", username="alice"
    )
    bob = await create_and_login_user(
        client, admin["access_token"], email="bob@example.test", username="bob"
    )
    alice_hdr = {"Authorization": f"Bearer {alice['access_token']}"}
    bob_hdr = {"Authorization": f"Bearer {bob['access_token']}"}

    alice_bot = (await client.get("/api/v1/bots", headers=alice_hdr)).json()[0]
    bob_bot = (await client.get("/api/v1/bots", headers=bob_hdr)).json()[0]

    # Bob's personal provider cannot be used by Alice on bot or conversation override.
    bob_prov = (
        await client.post(
            "/api/v1/providers",
            headers=bob_hdr,
            json={"name": "BobKey", "type": "openai", "api_key": "sk-bob-secret-9999"},
        )
    ).json()
    assert (
        await client.patch(
            f"/api/v1/bots/{alice_bot['id']}",
            headers=alice_hdr,
            json={"provider_id": bob_prov["id"]},
        )
    ).status_code == 404

    # Create Alice conversations.
    c1 = (
        await client.post(
            "/api/v1/conversations",
            headers=alice_hdr,
            json={"bot_id": alice_bot["id"]},
        )
    ).json()
    assert c1["title"] == "New conversation"

    c2 = (
        await client.post(
            "/api/v1/conversations",
            headers=alice_hdr,
            json={"bot_id": alice_bot["id"], "title": "100% literal_match test"},
        )
    ).json()

    # Seed message content in c1 and tool_calls JSONB row (API-CHAT-20).
    user_id_alice = uuid.UUID(alice["user"]["id"])
    m1 = Message(
        id=uuid.uuid4(),
        conversation_id=uuid.UUID(c1["id"]),
        user_id=user_id_alice,
        role="user",
        content="secret needle phrase quantum-fox",
        status="complete",
        tool_calls=[],
        seq=1,
    )
    m2 = Message(
        id=uuid.uuid4(),
        conversation_id=uuid.UUID(c1["id"]),
        user_id=user_id_alice,
        role="assistant",
        content="done",
        status="complete",
        tool_calls=[
            {
                "id": "tc-1",
                "name": "web_search",
                "arguments": {"query": "anybot"},
                "status": "done",
                "output": "ok",
                "error": None,
                "started_at": "2026-12-25T00:00:00Z",
                "finished_at": "2026-12-25T00:00:01Z",
            }
        ],
        seq=2,
    )
    db_session.add_all([m1, m2])
    await db_session.commit()

    # Search by title & message content + literal wildcard safety.
    assert [
        c["id"]
        for c in (await client.get("/api/v1/conversations?q=QUANTUM-FOX", headers=alice_hdr)).json()
    ] == [c1["id"]]
    assert [
        c["id"]
        for c in (await client.get("/api/v1/conversations?q=100%25", headers=alice_hdr)).json()
    ] == [c2["id"]]
    assert (await client.get("/api/v1/conversations?q=%25_'", headers=alice_hdr)).json() == []

    # Bot filter returns bare array.
    filtered = (
        await client.get(f"/api/v1/conversations?bot_id={alice_bot['id']}", headers=alice_hdr)
    ).json()
    assert isinstance(filtered, list)
    assert len(filtered) == 2

    # GET /messages returns bare array with seq ordering, after_seq, tool_calls, and files[].
    msgs = (
        await client.get(f"/api/v1/conversations/{c1['id']}/messages", headers=alice_hdr)
    ).json()
    assert isinstance(msgs, list)
    assert [m["seq"] for m in msgs] == [1, 2]
    assert msgs[1]["tool_calls"][0]["name"] == "web_search"
    assert msgs[0]["files"] == []
    after_msgs = (
        await client.get(
            f"/api/v1/conversations/{c1['id']}/messages?after_seq=1", headers=alice_hdr
        )
    ).json()
    assert [m["seq"] for m in after_msgs] == [2]

    # Model override validation + clear.
    alice_prov = (
        await client.post(
            "/api/v1/providers",
            headers=alice_hdr,
            json={"name": "AliceKey", "type": "openai", "api_key": "sk-alice-123456"},
        )
    ).json()
    assert (
        await client.patch(
            f"/api/v1/conversations/{c1['id']}",
            headers=alice_hdr,
            json={"provider_id_override": bob_prov["id"], "model_id_override": "gpt-4o"},
        )
    ).status_code == 404
    ov = await client.patch(
        f"/api/v1/conversations/{c1['id']}",
        headers=alice_hdr,
        json={"provider_id_override": alice_prov["id"], "model_id_override": "gpt-4o"},
    )
    assert ov.status_code == 200
    assert ov.json()["provider_id_override"] == alice_prov["id"]
    cleared = await client.patch(
        f"/api/v1/conversations/{c1['id']}",
        headers=alice_hdr,
        json={"provider_id_override": None, "model_id_override": None},
    )
    assert cleared.json()["provider_id_override"] is None
    assert cleared.json()["model_id_override"] is None

    # Cross-user isolation: Bob gets 404 on Alice's bots, conversations, messages, search.
    assert (await client.get(f"/api/v1/bots/{alice_bot['id']}", headers=bob_hdr)).status_code == 404
    assert (
        await client.patch(f"/api/v1/bots/{alice_bot['id']}", headers=bob_hdr, json={"name": "X"})
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/bots/{alice_bot['id']}", headers=bob_hdr)
    ).status_code == 404
    assert (
        await client.post(f"/api/v1/bots/{alice_bot['id']}/duplicate", headers=bob_hdr)
    ).status_code == 404
    assert (
        await client.post(
            "/api/v1/conversations", headers=bob_hdr, json={"bot_id": alice_bot["id"]}
        )
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/conversations/{c1['id']}", headers=bob_hdr)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/conversations/{c1['id']}/messages", headers=bob_hdr)
    ).status_code == 404
    assert (await client.get("/api/v1/conversations?q=quantum-fox", headers=bob_hdr)).json() == []
    assert [b["id"] for b in (await client.get("/api/v1/bots", headers=bob_hdr)).json()] == [
        bob_bot["id"]
    ]

    # Delete conversation cascades messages.
    del_c = await client.delete(f"/api/v1/conversations/{c1['id']}", headers=alice_hdr)
    assert del_c.status_code == 204
    assert (
        await client.get(f"/api/v1/conversations/{c1['id']}", headers=alice_hdr)
    ).status_code == 404
