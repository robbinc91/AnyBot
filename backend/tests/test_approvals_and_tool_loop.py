"""Approvals, agent tool loop SSE events, cancellation, and LLM adapter tool formatting."""

import asyncio
import json
import uuid
from datetime import timedelta

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.base import utcnow
from app.db.models import Message, ToolApproval
from app.services.approvals import create_approval, requires_approval
from app.services.chat import wait_for_all_streams
from app.services.llm.anthropic_adapter import _convert_messages, _convert_tool_choice
from app.services.llm.ollama_adapter import _format_ollama_message
from app.services.llm.openai_adapter import _format_openai_message
from app.services.llm.types import ChatMessage
from app.services.providers import set_transport_override
from tests.conftest import create_and_login_user, setup_admin


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip() or block.strip().startswith(":"):
            continue
        ev_type = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_type = line[6:].strip()
            elif line.startswith("data:"):
                data_raw += line[5:].strip()
        if ev_type:
            events.append((ev_type, json.loads(data_raw) if data_raw else {}))
    return events


def test_execution_policy_matrix():
    # safe_reads_auto (§14 ruling #2)
    assert requires_approval("safe_reads_auto", "file_read") is False
    assert requires_approval("safe_reads_auto", "file_list") is False
    assert requires_approval("safe_reads_auto", "memory_save") is False
    assert requires_approval("safe_reads_auto", "memory_search") is False
    assert requires_approval("safe_reads_auto", "web_search") is False
    assert requires_approval("safe_reads_auto", "web_fetch") is False
    assert requires_approval("safe_reads_auto", "routine_list") is False
    assert requires_approval("safe_reads_auto", "shell_exec") is True
    assert requires_approval("safe_reads_auto", "file_write") is True
    assert requires_approval("safe_reads_auto", "mcp__fs__read") is True

    # approve_every
    assert requires_approval("approve_every", "file_read") is True
    assert requires_approval("approve_every", "file_list") is True
    assert requires_approval("approve_every", "file_write") is True
    assert requires_approval("approve_every", "shell_exec") is True
    assert requires_approval("approve_every", "mcp__github__search") is True
    assert requires_approval("approve_every", "memory_save") is False

    # auto_all
    assert requires_approval("auto_all", "shell_exec") is False
    assert requires_approval("auto_all", "file_write") is False
    assert requires_approval("auto_all", "mcp__github__search") is False


def test_llm_adapter_tool_call_formatting():
    # OpenAI normalizes simplified tool_calls into function wrapper
    oa = _format_openai_message(
        ChatMessage(
            role="assistant",
            content="Thinking",
            tool_calls=[{"id": "c1", "name": "memory_save", "arguments": {"content": "hi"}}],
        )
    )
    assert oa["tool_calls"][0]["type"] == "function"
    assert oa["tool_calls"][0]["function"]["name"] == "memory_save"
    assert json.loads(oa["tool_calls"][0]["function"]["arguments"]) == {"content": "hi"}

    # Anthropic coalesces consecutive tool messages into one user message with tool_result blocks
    sys_txt, anth_msgs = _convert_messages(
        [
            ChatMessage(role="system", content="sys"),
            ChatMessage(role="user", content="go"),
            ChatMessage(
                role="assistant",
                content="",
                tool_calls=[
                    {"id": "t1", "type": "function", "function": {"name": "a", "arguments": "{}"}},
                    {"id": "t2", "name": "b", "arguments": {"k": 1}},
                ],
            ),
            ChatMessage(role="tool", tool_call_id="t1", content="res1"),
            ChatMessage(role="tool", tool_call_id="t2", content="res2"),
        ]
    )
    assert sys_txt == "sys"
    assert anth_msgs[-1]["role"] == "user"
    assert len(anth_msgs[-1]["content"]) == 2
    assert [b["tool_use_id"] for b in anth_msgs[-1]["content"]] == ["t1", "t2"]
    assert _convert_tool_choice("auto") == {"type": "auto"}
    assert _convert_tool_choice("required") == {"type": "any"}
    assert _convert_tool_choice({"type": "function", "function": {"name": "foo"}}) == {
        "type": "tool",
        "name": "foo",
    }

    # Ollama formats assistant tool_calls cleanly
    oll = _format_ollama_message(
        ChatMessage(
            role="assistant",
            content="",
            tool_calls=[{"id": "o1", "name": "web_search", "arguments": {"query": "anybot"}}],
        )
    )
    assert oll["tool_calls"] == [
        {"function": {"name": "web_search", "arguments": {"query": "anybot"}}}
    ]


@pytest.mark.asyncio
async def test_agent_tool_loop_memory_save_and_auto_inject(client: AsyncClient):
    admin = await setup_admin(client)
    headers = {"Authorization": f"Bearer {admin['access_token']}"}

    # Create provider + enable memory on default bot
    prov = (
        await client.post(
            "/api/v1/providers",
            headers=headers,
            json={
                "name": "MockOA",
                "type": "openai",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-test-12345678",
                "scope": "server",
            },
        )
    ).json()
    bot = (await client.get("/api/v1/bots", headers=headers)).json()[0]
    await client.patch(
        f"/api/v1/bots/{bot['id']}",
        headers=headers,
        json={
            "provider_id": prov["id"],
            "model_id": "gpt-4o-mini",
            "enabled_tools": {
                "memory": True,
                "shell": False,
                "web_search": False,
                "mcp_server_ids": [],
            },
        },
    )
    conv = (
        await client.post("/api/v1/conversations", headers=headers, json={"bot_id": bot["id"]})
    ).json()

    seen_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen_requests.append(body)
        if len(seen_requests) == 1:
            # Turn 1: model emits streamed tool_call for memory_save
            sse = (
                "data: "
                + json.dumps(
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "call_mem_1",
                                            "function": {
                                                "name": "memory_save",
                                                "arguments": '{"content": "Likes dark mode", ',
                                            },
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                )
                + "\n\n"
                "data: "
                + json.dumps(
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "function": {"arguments": '"scope": "global"}'},
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                )
                + "\n\n"
                'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n\n'
                "data: [DONE]\n\n"
            )
        else:
            # Turn 2: model returns final text
            sse = (
                'data: {"choices":[{"delta":{"content":"Saved your preference!"}}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)

    set_transport_override(httpx.MockTransport(handler))
    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=headers,
        json={"content": "Remember that I like dark mode"},
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    ev_names = [e[0] for e in events]
    assert "message_start" in ev_names
    assert "tool_call_start" in ev_names
    assert "tool_call_result" in ev_names
    assert "token" in ev_names
    assert "message_end" in ev_names

    # Verify memory was saved via tool
    mems = (await client.get("/api/v1/memories", headers=headers)).json()
    assert len(mems) == 1
    assert mems[0]["source"] == "tool"
    assert mems[0]["content"] == "Likes dark mode"

    # Verify turn 2 included tool role message and tools definitions
    assert any(
        m["role"] == "tool" and m["tool_call_id"] == "call_mem_1"
        for m in seen_requests[1]["messages"]
    )
    assert any(t["function"]["name"] == "memory_save" for t in seen_requests[0]["tools"])

    # Verify next turn auto-injects the saved memory into system prompt
    resp2 = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=headers,
        json={"content": "What theme do I like?"},
    )
    assert resp2.status_code == 200
    sys_msgs = [m["content"] for m in seen_requests[-1]["messages"] if m["role"] == "system"]
    assert any("Likes dark mode" in s for s in sys_msgs)


@pytest.mark.asyncio
async def test_approvals_api_isolation_expiry_and_deny_resume(
    client: AsyncClient, db_session: AsyncSession
):
    admin = await setup_admin(client)
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice2@example.test", username="alice2"
    )
    alice_headers = {"Authorization": f"Bearer {alice['access_token']}"}

    # Test approval REST API lifecycle & isolation
    bot = (await client.get("/api/v1/bots", headers=alice_headers)).json()[0]
    conv = (
        await client.post(
            "/api/v1/conversations", headers=alice_headers, json={"bot_id": bot["id"]}
        )
    ).json()
    msg = Message(
        id=uuid.uuid4(),
        conversation_id=uuid.UUID(conv["id"]),
        user_id=uuid.UUID(alice["user"]["id"]),
        role="assistant",
        content="",
        status="awaiting_approval",
        tool_calls=[],
        seq=1,
    )
    db_session.add(msg)
    await db_session.flush()
    appr = await create_approval(
        db_session,
        user_id=uuid.UUID(alice["user"]["id"]),
        conversation_id=uuid.UUID(conv["id"]),
        message_id=msg.id,
        tool_call_id="tc_1",
        tool_name="shell_exec",
        arguments={"command": "echo hi"},
        timeout_seconds=300,
    )
    # Expired approval
    exp_appr = ToolApproval(
        id=uuid.uuid4(),
        user_id=uuid.UUID(alice["user"]["id"]),
        conversation_id=uuid.UUID(conv["id"]),
        message_id=msg.id,
        tool_call_id="tc_exp",
        tool_name="shell_exec",
        arguments={"command": "echo late"},
        status="pending",
        expires_at=utcnow() - timedelta(seconds=10),
        created_at=utcnow() - timedelta(seconds=20),
    )
    db_session.add(exp_appr)
    await db_session.commit()

    # Bare JSON array + opportunistically marks expired rows
    pending_list = (
        await client.get("/api/v1/approvals?status=pending", headers=alice_headers)
    ).json()
    assert isinstance(pending_list, list)
    assert [a["id"] for a in pending_list] == [str(appr.id)]

    # Cross-user isolation: Admin cannot approve/deny Alice's approval
    assert (
        await client.post(f"/api/v1/approvals/{appr.id}/approve", headers=admin_headers)
    ).status_code == 404
    assert (
        await client.post(f"/api/v1/approvals/{appr.id}/deny", headers=admin_headers)
    ).status_code == 404

    # Alice approves -> 200; double-resolve -> 409
    approved_res = await client.post(f"/api/v1/approvals/{appr.id}/approve", headers=alice_headers)
    assert approved_res.status_code == 200
    assert approved_res.json()["status"] == "approved"
    assert approved_res.json()["resolved_at"] is not None
    assert (
        await client.post(f"/api/v1/approvals/{appr.id}/deny", headers=alice_headers)
    ).status_code == 409


@pytest.mark.asyncio
async def test_tool_loop_approval_pause_and_deny_sse(client: AsyncClient):
    admin = await setup_admin(client)
    headers = {"Authorization": f"Bearer {admin['access_token']}"}
    prov = (
        await client.post(
            "/api/v1/providers",
            headers=headers,
            json={
                "name": "MockOA2",
                "type": "openai",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-test-87654321",
                "scope": "server",
            },
        )
    ).json()
    bot = (await client.get("/api/v1/bots", headers=headers)).json()[0]
    await client.patch(
        f"/api/v1/bots/{bot['id']}",
        headers=headers,
        json={
            "provider_id": prov["id"],
            "model_id": "gpt-4o-mini",
            "execution_policy": "safe_reads_auto",
            "enabled_tools": {
                "memory": False,
                "shell": True,
                "web_search": False,
                "mcp_server_ids": [],
            },
        },
    )
    conv = (
        await client.post("/api/v1/conversations", headers=headers, json={"bot_id": bot["id"]})
    ).json()

    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            sse = (
                "data: "
                + json.dumps(
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "call_sh_1",
                                            "function": {
                                                "name": "shell_exec",
                                                "arguments": '{"command": "echo hello"}',
                                            },
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                )
                + "\n\n"
                'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n\n'
                "data: [DONE]\n\n"
            )
        else:
            sse = (
                'data: {"choices":[{"delta":{"content":"Okay, I did not run it."}}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)

    set_transport_override(httpx.MockTransport(handler))

    async def deny_when_ready():
        for _ in range(50):
            r = await client.get("/api/v1/approvals?status=pending", headers=headers)
            items = r.json()
            if items:
                aid = items[0]["id"]
                await client.post(f"/api/v1/approvals/{aid}/deny", headers=headers)
                return
            await asyncio.sleep(0.05)

    deny_task = asyncio.create_task(deny_when_ready())
    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=headers,
        json={"content": "Run echo hello"},
    )
    await deny_task
    await wait_for_all_streams()

    events = _parse_sse(resp.text)
    ev_names = [e[0] for e in events]
    assert "tool_approval_required" in ev_names
    assert "tool_call_result" in ev_names
    result_ev = next(data for name, data in events if name == "tool_call_result")
    assert result_ev["status"] == "denied"
    assert result_ev["output"]["reason"] == "denied_by_user"


@pytest.mark.asyncio
async def test_headless_routine_fast_denies_approval_tool(
    db_session: AsyncSession, client: AsyncSession
):
    from app.services.chat import ActiveStream, _run_streaming_task
    from app.services.llm.types import ChatRequest, Done, TextDelta, ToolCallComplete
    from app.services.tools import get_enabled_tools_for_bot

    admin = await setup_admin(client)
    uid = uuid.UUID(admin["user"]["id"])
    bot = (
        await client.get(
            "/api/v1/bots", headers={"Authorization": f"Bearer {admin['access_token']}"}
        )
    ).json()[0]
    conv_id = uuid.UUID(
        (
            await client.post(
                "/api/v1/conversations",
                headers={"Authorization": f"Bearer {admin['access_token']}"},
                json={"bot_id": bot["id"]},
            )
        ).json()["id"]
    )
    msg = Message(
        id=uuid.uuid4(),
        conversation_id=conv_id,
        user_id=uid,
        role="assistant",
        content="",
        status="streaming",
        tool_calls=[],
        seq=1,
    )
    db_session.add(msg)
    await db_session.commit()

    class FakeAdapter:
        def __init__(self):
            self.n = 0

        async def stream_chat(self, _req):
            self.n += 1
            if self.n == 1:
                yield ToolCallComplete(id="h1", name="shell_exec", arguments={"command": "echo hi"})
                yield Done(finish_reason="tool_calls")
            else:
                yield TextDelta(text="Denied in headless mode.")
                yield Done(finish_reason="stop")

    stream = ActiveStream(
        conversation_id=conv_id,
        message_id=msg.id,
        user_message_id=uuid.uuid4(),
        user_id=uid,
        provider_id=None,
        model_id="fake",
        created_at=utcnow(),
    )
    _, _, _, q = stream.subscribe()
    await _run_streaming_task(
        stream=stream,
        adapter=FakeAdapter(),
        chat_request=ChatRequest(model="fake", messages=[ChatMessage(role="user", content="run")]),
        settings=get_settings(),
        bot_id=uuid.UUID(bot["id"]),
        enabled_tool_specs=get_enabled_tools_for_bot({"shell": True}),
        execution_policy="safe_reads_auto",
        headless_routine=True,
    )
    collected = []
    while not q.empty():
        item = q.get_nowait()
        if item:
            collected.append(item)
    names = [x[1] for x in collected]
    assert "tool_approval_required" not in names
    res_ev = next(x[2] for x in collected if x[1] == "tool_call_result")
    assert res_ev["status"] == "denied"
    assert res_ev["output"]["reason"] == "approval_required_in_headless_routine"
    # Confirm zero pending approvals were created
    count = len((await db_session.execute(select(ToolApproval))).scalars().all())
    assert count == 0
