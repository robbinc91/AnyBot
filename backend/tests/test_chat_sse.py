"""Tests for SSE chat streaming, cancellation, disconnect resilience, and atomic refresh."""

import asyncio
import json
import uuid

import httpx
from sqlalchemy import select

from app.core.rate_limit import get_redis_client
from app.db.models import Message
from app.services.chat import cancel_redis_key, wait_for_all_streams
from app.services.providers import set_transport_override
from tests.conftest import create_and_login_user, setup_admin


def _parse_sse(raw: str) -> list[dict]:
    events: list[dict] = []
    current: dict = {}
    for line in raw.splitlines():
        if line.startswith(":"):
            continue
        if line.startswith("id:"):
            current["id"] = line[3:].strip()
        elif line.startswith("event:"):
            current["event"] = line[6:].strip()
        elif line.startswith("data:"):
            current["data"] = json.loads(line[5:].strip())
        elif line == "" and current:
            events.append(current)
            current = {}
    if current:
        events.append(current)
    return events


def _streaming_openai_transport(
    tokens: list[str], delay: float = 0.0, seen: list[dict] | None = None
):
    class DelayedSSEStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for tok in tokens:
                if delay:
                    await asyncio.sleep(delay)
                chunk = json.dumps({"choices": [{"delta": {"content": tok}}]})
                yield f"data: {chunk}\n\n".encode()
            usage = json.dumps(
                {
                    "choices": [{"delta": {}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": 5,
                        "completion_tokens": len(tokens),
                        "total_tokens": 5 + len(tokens),
                    },
                }
            )
            yield f"data: {usage}\n\n".encode()
            yield b"data: [DONE]\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            if seen is not None:
                seen.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=DelayedSSEStream(),
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def _setup_chat(client):
    admin = await setup_admin(client)
    hdr = {"Authorization": f"Bearer {admin['access_token']}"}
    prov = (
        await client.post(
            "/api/v1/providers",
            headers=hdr,
            json={"name": "OpenAI", "type": "openai", "api_key": "sk-chat-secret-1234"},
        )
    ).json()
    bot = (await client.get("/api/v1/bots", headers=hdr)).json()[0]
    await client.patch(
        f"/api/v1/bots/{bot['id']}",
        headers=hdr,
        json={
            "provider_id": prov["id"],
            "model_id": "gpt-4o",
            "system_prompt": "Always be helpful.",
            "temperature": 0.3,
        },
    )
    conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": bot["id"]})
    ).json()
    return admin, hdr, prov, bot, conv


async def test_sse_stream_headers_events_autotitle_and_multiturn(client):
    _admin, hdr, prov, _bot, conv = await _setup_chat(client)
    seen_payloads: list[dict] = []
    set_transport_override(
        _streaming_openai_transport(["Hello", " ", "AnyBot!"], seen=seen_payloads)
    )

    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=hdr,
        json={"content": "Greet me briefly please"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"

    events = _parse_sse(resp.text)
    assert events[0]["event"] == "message_start"
    assert events[0]["data"]["provider_id"] == prov["id"]
    assert events[0]["data"]["model_id"] == "gpt-4o"
    token_events = [e for e in events if e["event"] == "token"]
    assert "".join(e["data"]["delta"] for e in token_events) == "Hello AnyBot!"
    assert events[-1]["event"] == "message_end"
    assert events[-1]["data"]["finish_reason"] == "stop"
    assert events[-1]["data"]["usage"]["total_tokens"] == 8

    # Auto-titled from first message & system prompt + temperature forwarded.
    conv_after = (await client.get(f"/api/v1/conversations/{conv['id']}", headers=hdr)).json()
    assert conv_after["title"] == "Greet me briefly please"
    assert seen_payloads[0]["messages"][0]["role"] == "system"
    assert seen_payloads[0]["messages"][0]["content"].startswith("Always be helpful.")
    assert "[Default Bot Workspace Oversight]" in seen_payloads[0]["messages"][0]["content"]
    assert seen_payloads[0]["temperature"] == 0.3

    # Multi-turn sends prior history in order.
    await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=hdr,
        json={"content": "Follow up"},
    )
    roles = [m["role"] for m in seen_payloads[1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]

    msgs = (await client.get(f"/api/v1/conversations/{conv['id']}/messages", headers=hdr)).json()
    assert [m["seq"] for m in msgs] == [1, 2, 3, 4]
    assert msgs[1]["content"] == "Hello AnyBot!"
    assert msgs[1]["status"] == "complete"


async def test_no_provider_configured_emits_error_and_persists_status(client):
    admin = await setup_admin(client)
    hdr = {"Authorization": f"Bearer {admin['access_token']}"}
    bot = (await client.get("/api/v1/bots", headers=hdr)).json()[0]
    conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": bot["id"]})
    ).json()

    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=hdr,
        json={"content": "Hello?"},
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert [e["event"] for e in events] == ["message_start", "error", "message_end"]
    assert events[1]["data"]["code"] == "no_provider_configured"
    assert events[2]["data"]["finish_reason"] == "error"

    msgs = (await client.get(f"/api/v1/conversations/{conv['id']}/messages", headers=hdr)).json()
    assert msgs[1]["status"] == "error"


async def test_stop_generation_cancels_stream_and_persists_partial(client, db_session, fake_redis):
    admin, hdr, _prov, _bot, conv = await _setup_chat(client)
    bob = await create_and_login_user(
        client, admin["access_token"], email="bob@example.test", username="bob"
    )
    bob_hdr = {"Authorization": f"Bearer {bob['access_token']}"}

    three_sent = asyncio.Event()
    release_rest = asyncio.Event()
    upstream_closed = False

    class GatedSSEStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for i in range(40):
                chunk = json.dumps({"choices": [{"delta": {"content": f"tok{i} "}}]})
                yield f"data: {chunk}\n\n".encode()
                if i == 2:
                    three_sent.set()
                    # Block mid-stream until stop arrives (safety timeout 5s).
                    try:
                        await asyncio.wait_for(release_rest.wait(), timeout=5.0)
                    except TimeoutError:
                        return
                elif i > 2:
                    await asyncio.sleep(0.05)
            yield b"data: [DONE]\n\n"

        async def aclose(self):
            nonlocal upstream_closed
            upstream_closed = True

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=GatedSSEStream(),
            )
        return httpx.Response(404)

    set_transport_override(httpx.MockTransport(handler))

    post_task = asyncio.create_task(
        client.post(
            f"/api/v1/conversations/{conv['id']}/messages",
            headers=hdr,
            json={"content": "Write a long story"},
        )
    )
    await asyncio.wait_for(three_sent.wait(), timeout=3.0)

    # Fetch the in-flight assistant message id directly from DB.
    active_row = (
        await db_session.execute(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(conv["id"]), Message.role == "assistant")
            .order_by(Message.seq.desc())
            .limit(1)
        )
    ).scalar_one()
    assistant_id = str(active_row.id)

    # Cross-user stop attempt must return 404.
    assert (
        await client.post(
            f"/api/v1/conversations/{conv['id']}/messages/{assistant_id}/stop",
            headers=bob_hdr,
        )
    ).status_code == 404

    stop_resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages/{assistant_id}/stop",
        headers=hdr,
    )
    assert stop_resp.status_code == 200
    assert stop_resp.json()["ok"] is True

    # Release the mock upstream and wait for the SSE response to conclude cleanly.
    resp = await asyncio.wait_for(post_task, timeout=3.0)
    release_rest.set()
    await wait_for_all_streams()

    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    got_tokens = [e["data"]["delta"] for e in events if e["event"] == "token"]
    assert 3 <= len(got_tokens) < 40
    assert events[-1]["event"] == "message_end"
    assert events[-1]["data"]["finish_reason"] == "stopped"
    assert upstream_closed is True

    # Redis cancel key set with TTL <= 300.
    redis = await get_redis_client()
    assert await redis.get(cancel_redis_key(uuid.UUID(assistant_id))) == "1"
    ttl = await redis.ttl(cancel_redis_key(uuid.UUID(assistant_id)))
    assert 0 < ttl <= 300

    # DB holds partial content with status='stopped'.
    db_session.expire_all()
    row = (
        await db_session.execute(select(Message).where(Message.id == uuid.UUID(assistant_id)))
    ).scalar_one()
    assert row.status == "stopped"
    assert row.content == "".join(got_tokens)

    # Repeating stop on an already-stopped message is idempotent.
    idem = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages/{assistant_id}/stop",
        headers=hdr,
    )
    assert idem.status_code == 200
    assert idem.json()["status"] == "stopped"


async def test_client_disconnect_finishes_in_background_and_reconnect_replays(client):
    _admin, hdr, _prov, _bot, conv = await _setup_chat(client)
    two_sent = asyncio.Event()
    allow_finish = asyncio.Event()

    class GatedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for i, tok in enumerate(["A", "B", "C", "D", "E", "F"]):
                chunk = json.dumps({"choices": [{"delta": {"content": tok}}]})
                yield f"data: {chunk}\n\n".encode()
                if i == 1:
                    two_sent.set()
                    await asyncio.wait_for(allow_finish.wait(), timeout=5.0)
            yield (
                b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],'
                b'"usage":{"prompt_tokens":2,"completion_tokens":6,"total_tokens":8}}\n\n'
            )
            yield b"data: [DONE]\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200, headers={"content-type": "text/event-stream"}, stream=GatedStream()
            )
        return httpx.Response(404)

    set_transport_override(httpx.MockTransport(handler))

    # Start streaming generation and immediately cancel the caller task to simulate disconnect.
    sender_task = asyncio.create_task(
        client.post(
            f"/api/v1/conversations/{conv['id']}/messages",
            headers=hdr,
            json={"content": "Stream through disconnect"},
        )
    )
    await asyncio.wait_for(two_sent.wait(), timeout=3.0)
    sender_task.cancel()
    try:
        await sender_task
    except asyncio.CancelledError:
        pass

    # Re-attach WHILE the stream is still live (blocked after "B").
    reattach_task = asyncio.create_task(
        client.get(f"/api/v1/conversations/{conv['id']}/stream", headers=hdr)
    )
    await asyncio.sleep(0.05)
    allow_finish.set()
    reattach = await asyncio.wait_for(reattach_task, timeout=3.0)
    await wait_for_all_streams()

    assert reattach.status_code == 200
    re_events = _parse_sse(reattach.text)
    re_text = "".join(e["data"]["delta"] for e in re_events if e["event"] == "token")
    assert re_text == "ABCDEF"
    assert re_events[-1]["event"] == "message_end"
    assert re_events[-1]["data"]["finish_reason"] == "stop"

    msgs = (await client.get(f"/api/v1/conversations/{conv['id']}/messages", headers=hdr)).json()
    assert msgs[1]["status"] == "complete"
    assert msgs[1]["content"] == "ABCDEF"

    # Re-attach after completion replays cleanly.
    post_done = await client.get(f"/api/v1/conversations/{conv['id']}/stream", headers=hdr)
    done_events = _parse_sse(post_done.text)
    assert "".join(e["data"]["delta"] for e in done_events if e["event"] == "token") == "ABCDEF"
    assert done_events[-1]["event"] == "message_end"


async def test_concurrent_refresh_rotation_is_atomic(app_instance):
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app_instance, client=("127.0.0.1", 50020))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        data = await setup_admin(c)
        r1 = data["refresh_token"]
        results = await asyncio.gather(
            c.post("/api/v1/auth/refresh", json={"refresh_token": r1}),
            c.post("/api/v1/auth/refresh", json={"refresh_token": r1}),
        )
    statuses = sorted(r.status_code for r in results)
    assert statuses == [200, 401]
