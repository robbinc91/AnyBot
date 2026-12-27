"""Milestone 5 backend tests: default bot, management tools, teams, workflows, leader routing."""

import asyncio
import json
import uuid
from typing import Any

import httpx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Message, ToolApproval
from app.services.chat import wait_for_all_streams
from app.services.management_tools import (
    _handle_add_group_member,
    _handle_create_bot,
    _handle_create_group,
    _handle_create_workflow,
    _handle_delete_workflow,
    _handle_inspect_group,
    _handle_list_groups,
    _handle_list_workflows,
    _handle_remove_group_member,
    _handle_set_group_leader,
    _handle_update_group,
    _handle_update_workflow,
)
from app.services.providers import set_transport_override
from app.services.rooms import wait_for_all_room_runs
from app.services.tools import ToolContext
from tests.conftest import setup_admin


def _openai_text_sse(text: str) -> bytes:
    chunks = [
        {
            "id": "cmpl-m5",
            "choices": [
                {"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}
            ],
        },
        {
            "id": "cmpl-m5",
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        },
    ]
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def _openai_tool_call_sse(call_id: str, name: str, args: dict[str, Any]) -> bytes:
    chunks = [
        {
            "id": "cmpl-m5-tc",
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": call_id,
                                "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args)},
                            }
                        ],
                    },
                    "finish_reason": None,
                }
            ],
        },
        {
            "id": "cmpl-m5-tc",
            "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
        },
    ]
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def _make_mock_llm(handler) -> httpx.MockTransport:
    async def _dispatch(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        res = handler(body)
        if asyncio.iscoroutine(res):
            res = await res
        if isinstance(res, httpx.Response):
            return res
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=res)

    return httpx.MockTransport(_dispatch)


def _parse_sse(body: str) -> list[tuple[int | None, str, dict[str, Any]]]:
    events: list[tuple[int | None, str, dict[str, Any]]] = []
    cur_id: int | None = None
    cur_ev: str | None = None
    data_lines: list[str] = []
    for raw in body.splitlines():
        if raw == "":
            if cur_ev is not None:
                events.append((cur_id, cur_ev, json.loads("\n".join(data_lines) or "{}")))
            cur_id = None
            cur_ev = None
            data_lines = []
        elif raw.startswith("id:"):
            try:
                cur_id = int(raw[3:].strip())
            except ValueError:
                cur_id = None
        elif raw.startswith("event:"):
            cur_ev = raw[6:].strip()
        elif raw.startswith("data:"):
            data_lines.append(raw[5:].strip())
    return events


async def _setup_user_with_provider(client: AsyncClient) -> tuple[dict[str, str], str, str, dict]:
    admin = await setup_admin(client)
    hdr = {"Authorization": f"Bearer {admin['access_token']}"}
    prov = (
        await client.post(
            "/api/v1/providers",
            headers=hdr,
            json={
                "name": "Shared OpenAI",
                "type": "openai",
                "api_key": "sk-super-secret-key-999",
                "is_shared": True,
                "default_model": "gpt-4o-mini",
            },
        )
    ).json()
    bots = (await client.get("/api/v1/bots", headers=hdr)).json()
    default_bot = next(b for b in bots if b["is_default"])
    default_bot = (
        await client.patch(
            f"/api/v1/bots/{default_bot['id']}",
            headers=hdr,
            json={"provider_id": prov["id"], "model_id": "gpt-4o-mini"},
        )
    ).json()
    return hdr, admin["access_token"], prov["id"], default_bot


async def _create_second_user(client: AsyncClient, admin_token: str, uname: str) -> dict[str, str]:
    await client.post(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "email": f"{uname}@example.com",
            "username": uname,
            "password": "Password123!",
            "role": "user",
        },
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"login": uname, "password": "Password123!"},
    )
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def test_default_bot_protection_and_is_default_ignored(client: AsyncClient):
    """AC-14.1, §17.6 #1: default bot undeletable, duplicate is non-default, is_default ignored."""
    hdr, _, prov_id, default_bot = await _setup_user_with_provider(client)

    # Cannot delete default bot.
    del_res = await client.delete(f"/api/v1/bots/{default_bot['id']}", headers=hdr)
    assert del_res.status_code == 409
    assert del_res.json()["code"] == "default_bot_undeletable"

    # Duplicating default bot yields ordinary bot.
    dup = await client.post(f"/api/v1/bots/{default_bot['id']}/duplicate", headers=hdr)
    assert dup.status_code == 201
    assert dup.json()["is_default"] is False

    # Sending is_default=True in create or update is silently ignored (§17.6 #1).
    created = await client.post(
        "/api/v1/bots",
        headers=hdr,
        json={
            "name": "TryDefault",
            "provider_id": prov_id,
            "model_id": "gpt-4o-mini",
            "is_default": True,
        },
    )
    assert created.status_code == 201
    assert created.json()["is_default"] is False

    patched = await client.patch(
        f"/api/v1/bots/{created.json()['id']}",
        headers=hdr,
        json={"name": "StillNormal", "is_default": True},
    )
    assert patched.status_code == 200
    assert patched.json()["is_default"] is False


async def test_workflow_rest_crud_tenant_isolation_and_no_audit(client: AsyncClient):
    """§17.4, §17.6 #9, #15, #19: REST workflows, PWA room payload, tenant 404, audit limit."""
    hdr, admin_tok, prov_id, default_bot = await _setup_user_with_provider(client)
    other_hdr = await _create_second_user(client, admin_tok, "mallory")

    b1 = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={"name": "Researcher", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()
    b2 = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={"name": "Writer", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()
    outsider = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={"name": "Outsider", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()

    # PWA room create payload: routing_mode='leader', leader_bot_id, workflow_max_turns.
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={
                "title": "Editorial Team",
                "bot_ids": [b1["id"], b2["id"]],
                "routing_mode": "leader",
                "leader_bot_id": b2["id"],
                "workflow_max_turns": 15,
            },
        )
    ).json()
    assert room["routing_mode"] == "leader"
    assert room["leader_bot_id"] == b2["id"]
    assert room["coordinator_bot_id"] == b2["id"]
    assert room["workflow_max_turns"] == 15
    assert room["default_workflow_id"] is None

    # PWA room update payload without coordinator_bot_id.
    upd_room = (
        await client.patch(
            f"/api/v1/rooms/{room['id']}",
            headers=hdr,
            json={"routing_mode": "leader", "leader_bot_id": b1["id"], "workflow_max_turns": 12},
        )
    ).json()
    assert upd_room["leader_bot_id"] == b1["id"]
    assert upd_room["coordinator_bot_id"] == b1["id"]
    assert upd_room["workflow_max_turns"] == 12

    # Invalid step bot_id (non-member) -> 422.
    bad_wf = await client.post(
        f"/api/v1/rooms/{room['id']}/workflows",
        headers=hdr,
        json={
            "name": "Bad WF",
            "steps": [{"title": "Step 1", "bot_ids": [outsider["id"]], "mode": "sequential"}],
        },
    )
    assert bad_wf.status_code == 422

    # Create workflow with client-generated step UUID and default empty strings (§17.6 #19).
    client_step_id = str(uuid.uuid4())
    wf1 = (
        await client.post(
            f"/api/v1/rooms/{room['id']}/workflows",
            headers=hdr,
            json={
                "name": "Standard Flow",
                "is_default": True,
                "steps": [
                    {"id": client_step_id, "title": "Research", "bot_ids": [b1["id"]]},
                    {"title": "Draft", "bot_ids": [b2["id"]], "mode": "sequential"},
                ],
            },
        )
    ).json()
    assert wf1["description"] == ""
    assert wf1["rules"] == ""
    assert wf1["is_default"] is True
    assert wf1["steps"][0]["id"] == client_step_id
    assert wf1["steps"][0]["instructions"] == ""

    # Second workflow with is_default=True clears wf1's default.
    wf2 = (
        await client.post(
            f"/api/v1/rooms/{room['id']}/workflows",
            headers=hdr,
            json={
                "name": "Fast Flow",
                "is_default": True,
                "steps": [{"title": "All", "bot_ids": [b1["id"], b2["id"]], "mode": "parallel"}],
            },
        )
    ).json()
    assert wf2["is_default"] is True
    wf1_after = (await client.get(f"/api/v1/workflows/{wf1['id']}", headers=hdr)).json()
    assert wf1_after["is_default"] is False
    room_after = (await client.get(f"/api/v1/rooms/{room['id']}", headers=hdr)).json()
    assert room_after["default_workflow_id"] == wf2["id"]

    # Tenant isolation: other user gets 404.
    assert (
        await client.get(f"/api/v1/rooms/{room['id']}/workflows", headers=other_hdr)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/workflows/{wf1['id']}", headers=other_hdr)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/workflows/{wf1['id']}", headers=other_hdr, json={"name": "Hack"}
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/workflows/{wf1['id']}", headers=other_hdr)
    ).status_code == 404

    # PATCH and DELETE workflow.
    patched_wf = await client.patch(
        f"/api/v1/workflows/{wf1['id']}",
        headers=hdr,
        json={"name": "Renamed Flow", "is_default": True},
    )
    assert patched_wf.status_code == 200
    assert patched_wf.json()["name"] == "Renamed Flow"
    assert patched_wf.json()["is_default"] is True

    del_wf = await client.delete(f"/api/v1/workflows/{wf2['id']}", headers=hdr)
    assert del_wf.status_code == 204

    # §17.6 #15: User-driven REST workflow changes write NO management_audit rows.
    audit_rows = (await client.get("/api/v1/management-audit", headers=hdr)).json()
    assert audit_rows == []

    # §17.6 #9: management-audit limit accepts 1..200, rejects 0 or 201 with 422.
    assert (await client.get("/api/v1/management-audit?limit=1", headers=hdr)).status_code == 200
    assert (await client.get("/api/v1/management-audit?limit=200", headers=hdr)).status_code == 200
    assert (await client.get("/api/v1/management-audit?limit=0", headers=hdr)).status_code == 422
    assert (await client.get("/api/v1/management-audit?limit=201", headers=hdr)).status_code == 422


async def test_privilege_enforcement_and_oversight_read_tools(
    client: AsyncClient, db_session: AsyncSession
):
    """AC-14.2, AC-14.5, §17.6 #16: privilege enforcement, inspect_bot truncation, no secrets."""
    hdr, admin_tok, prov_id, default_bot = await _setup_user_with_provider(client)
    other_hdr = await _create_second_user(client, admin_tok, "other_user")

    other_bot = (
        await client.post(
            "/api/v1/bots",
            headers=other_hdr,
            json={"name": "SecretOtherBot"},
        )
    ).json()

    worker = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={"name": "Worker", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()

    # Seed 25 messages (> 20) with 1,500 chars (> 1,000) in a Worker conversation (§17.6 #16).
    w_conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": worker["id"]})
    ).json()
    uid = uuid.UUID(default_bot["user_id"])
    for i in range(25):
        db_session.add(
            Message(
                id=uuid.uuid4(),
                conversation_id=uuid.UUID(w_conv["id"]),
                user_id=uid,
                role="user" if i % 2 == 0 else "assistant",
                content=f"msg-{i:02d}-" + ("x" * 1500),
                status="complete",
                tool_calls=[],
                seq=i + 1,
            )
        )
    await db_session.commit()

    # 1. Non-default bot does NOT receive management tools in 1:1 chat.
    seen_tools_non_default: list[str] = []

    def non_default_llm(body: dict[str, Any]) -> bytes:
        for t in body.get("tools") or []:
            seen_tools_non_default.append(t["function"]["name"])
        if any(m["role"] == "tool" for m in body["messages"]):
            return _openai_text_sse("Tool was blocked.")
        return _openai_tool_call_sse(
            "bad_1", "create_bot", {"name": "Rogue", "system_prompt": "hi"}
        )

    set_transport_override(_make_mock_llm(non_default_llm))
    r_non = await client.post(
        f"/api/v1/conversations/{w_conv['id']}/messages",
        headers=hdr,
        json={"content": "Create a bot"},
    )
    assert r_non.status_code == 200
    assert "create_bot" not in seen_tools_non_default
    evs_non = _parse_sse(r_non.text)
    tc_end = [d for _, e, d in evs_non if e == "tool_call_result"][0]
    assert tc_end["status"] == "error"

    # 2. Server-side re-check blocks headless routines, delegations, members & non-default.
    for flags in (
        {"bot_id": uuid.UUID(worker["id"])},
        {"bot_id": uuid.UUID(default_bot["id"]), "headless_routine": True},
        {"bot_id": uuid.UUID(default_bot["id"]), "headless_delegation": True},
        {"bot_id": uuid.UUID(default_bot["id"]), "extra": {"is_workflow_member": True}},
    ):
        ctx = ToolContext(
            db=db_session,
            settings=get_settings(),
            user_id=uid,
            bot_id=flags["bot_id"],
            conversation_id=uuid.UUID(w_conv["id"]),
            message_id=uuid.uuid4(),
            headless_routine=flags.get("headless_routine", False),
            headless_delegation=flags.get("headless_delegation", False),
            extra=flags.get("extra", {}),
        )
        out = await _handle_create_bot(ctx, {"name": "Blocked", "system_prompt": "no"})
        assert out.status == "error"
        assert out.output["code"] == "forbidden"

    # 3. Default bot read tools: no approval, 20 x 1000 truncation, no secrets, tenant isolation.
    def_conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()
    call_idx = 0

    def default_read_llm(body: dict[str, Any]) -> bytes:
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return _openai_tool_call_sse("r1", "inspect_bot", {"bot": "Worker"})
        if call_idx == 2:
            return _openai_tool_call_sse("r2", "inspect_bot", {"bot": other_bot["id"]})
        return _openai_text_sse("Inspected.")

    set_transport_override(_make_mock_llm(default_read_llm))
    r_def = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Inspect Worker"},
    )
    assert r_def.status_code == 200
    evs_def = _parse_sse(r_def.text)
    assert not any(e == "tool_approval_required" for _, e, _ in evs_def)
    tc_ends = [d for _, e, d in evs_def if e == "tool_call_result"]
    assert len(tc_ends) == 2

    worker_out = tc_ends[0]["output"]
    assert len(worker_out["recent_messages"]) == 20
    assert all(len(m["content"]) <= 1000 for m in worker_out["recent_messages"])
    assert "sk-super-secret-key-999" not in json.dumps(worker_out)

    # Tenant isolation: other user's bot returns not_found.
    assert tc_ends[1]["status"] == "error"
    assert tc_ends[1]["output"]["code"] == "not_found"


async def test_management_write_approvals_prevalidation_mcp_diff_and_audit(
    client: AsyncClient, db_session: AsyncSession
):
    """AC-14.3, AC-14.4, AC-14.6, AC-14.7, §17.2, §17.6 #2, #3, #7, #8."""
    hdr, _, prov_id, default_bot = await _setup_user_with_provider(client)
    def_conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()

    # 1. Pre-validation (§17.6 #2): invalid target fails immediately without approval card.
    step = 0

    def invalid_target_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "inv_1", "update_bot", {"bot": default_bot["id"], "name": "Hacked"}
            )
        return _openai_text_sse("Cannot edit default bot.")

    set_transport_override(_make_mock_llm(invalid_target_llm))
    r_inv = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Rename yourself"},
    )
    assert r_inv.status_code == 200
    evs_inv = _parse_sse(r_inv.text)
    assert not any(e == "tool_approval_required" for _, e, _ in evs_inv)
    assert [d for _, e, d in evs_inv if e == "tool_call_result"][0]["output"][
        "code"
    ] == "cannot_modify_default_bot"
    approvals_after_inv = (await client.get("/api/v1/approvals", headers=hdr)).json()
    assert approvals_after_inv == []

    # 2. Under safe_reads_auto: create_bot waits for approval, then audits & emits event.
    step = 0

    def create_bot_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "cb_1",
                "create_bot",
                {"name": "Analyst", "system_prompt": "Analyze data."},
            )
        return _openai_text_sse("Created Analyst.")

    set_transport_override(_make_mock_llm(create_bot_llm))

    async def _approve_next() -> dict[str, Any]:
        for _ in range(60):
            rows = (await client.get("/api/v1/approvals?status=pending", headers=hdr)).json()
            if rows:
                res = await client.post(f"/api/v1/approvals/{rows[0]['id']}/approve", headers=hdr)
                assert res.status_code == 200
                return rows[0]
            await asyncio.sleep(0.03)
        raise AssertionError("Pending approval never appeared")

    approver = asyncio.create_task(_approve_next())
    r_cb = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Create Analyst bot"},
    )
    approved_row = await approver
    assert approved_row["tool_name"] == "create_bot"
    evs_cb = _parse_sse(r_cb.text)
    ws_evs = [d for _, e, d in evs_cb if e == "workspace_changed"]
    assert len(ws_evs) == 1
    assert ws_evs[0]["entity"] == "bot"
    assert ws_evs[0]["action"] == "created"
    analyst_id = ws_evs[0]["id"]

    # Defaults provider_id and model_id to default bot's (§17.2).
    analyst = (await client.get(f"/api/v1/bots/{analyst_id}", headers=hdr)).json()
    assert analyst["provider_id"] == prov_id
    assert analyst["model_id"] == "gpt-4o-mini"

    # 3. Under auto_all: update_group runs auto; MCP add asks; MCP remove runs auto (§17.6 #8).
    await client.patch(
        f"/api/v1/bots/{default_bot['id']}",
        headers=hdr,
        json={"execution_policy": "auto_all"},
    )

    # Create a group + MCP server to test update_group and MCP diff rules.
    group = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={"title": "Ops Group", "bot_ids": [default_bot["id"], analyst_id]},
        )
    ).json()
    mcp_srv = (
        await client.post(
            "/api/v1/mcp/servers",
            headers=hdr,
            json={
                "name": "DocsMCP",
                "transport": "streamable-http",
                "url": "https://example.com/mcp",
            },
        )
    ).json()

    # 3a. update_group under auto_all runs WITHOUT approval and writes audit + workspace_changed.
    step = 0

    def upd_group_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "ug_1",
                "update_group",
                {"group": "Ops Group", "title": "Ops Team", "instructions": "Be thorough."},
            )
        return _openai_text_sse("Updated group.")

    set_transport_override(_make_mock_llm(upd_group_llm))
    r_ug = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Update Ops Group"},
    )
    evs_ug = _parse_sse(r_ug.text)
    assert not any(e == "tool_approval_required" for _, e, _ in evs_ug)
    assert any(
        e == "workspace_changed" and d["entity"] == "room" and d["action"] == "updated"
        for _, e, d in evs_ug
    )
    grp_after = (await client.get(f"/api/v1/rooms/{group['id']}", headers=hdr)).json()
    assert grp_after["title"] == "Ops Team"
    assert grp_after["room_instructions"] == "Be thorough."

    # 3b. Adding an MCP server via update_bot under auto_all MUST require approval (§17.6 #8).
    step = 0

    def add_mcp_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "mcp_add",
                "update_bot",
                {"bot": analyst_id, "enabled_tools": {"mcp_server_ids": [mcp_srv["id"]]}},
            )
        return _openai_text_sse("Attached MCP.")

    set_transport_override(_make_mock_llm(add_mcp_llm))
    approver2 = asyncio.create_task(_approve_next())
    r_mcp_add = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Attach DocsMCP to Analyst"},
    )
    await approver2
    assert any(e == "tool_approval_required" for _, e, _ in _parse_sse(r_mcp_add.text))

    # 3c. Removing the MCP server via update_bot under auto_all runs AUTOMATICALLY (§17.6 #8).
    step = 0

    def rm_mcp_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "mcp_rm",
                "update_bot",
                {"bot": analyst_id, "enabled_tools": {"mcp_server_ids": []}},
            )
        return _openai_text_sse("Removed MCP.")

    set_transport_override(_make_mock_llm(rm_mcp_llm))
    r_mcp_rm = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Remove DocsMCP from Analyst"},
    )
    assert not any(e == "tool_approval_required" for _, e, _ in _parse_sse(r_mcp_rm.text))

    # 4. delete_bot always requires approval; denying writes no audit (§17.6 #7).
    audit_before_deny = (await client.get("/api/v1/management-audit", headers=hdr)).json()
    step = 0

    def del_bot_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse("db_1", "delete_bot", {"bot": analyst_id})
        return _openai_text_sse("Done.")

    set_transport_override(_make_mock_llm(del_bot_llm))

    async def _deny_next() -> None:
        for _ in range(60):
            rows = (await client.get("/api/v1/approvals?status=pending", headers=hdr)).json()
            if rows:
                await client.post(f"/api/v1/approvals/{rows[0]['id']}/deny", headers=hdr)
                return
            await asyncio.sleep(0.03)
        raise AssertionError("Pending delete_bot approval never appeared")

    denier = asyncio.create_task(_deny_next())
    await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Delete Analyst"},
    )
    await denier
    audit_after_deny = (await client.get("/api/v1/management-audit", headers=hdr)).json()
    assert len(audit_after_deny) == len(audit_before_deny)

    # Approve delete_bot and verify Analyst's conversation is archived (§17.6 #3).
    a_conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": analyst_id})
    ).json()
    step = 0
    approver3 = asyncio.create_task(_approve_next())
    await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Really delete Analyst"},
    )
    await approver3
    a_conv_after = (await client.get(f"/api/v1/conversations/{a_conv['id']}", headers=hdr)).json()
    assert a_conv_after["is_archived"] is True


async def test_bot_creation_caps_shared_counter_and_concurrent_lock(
    client: AsyncClient, db_session: AsyncSession, test_settings
):
    """AC-14.4, §17.2, §17.6 #2, #4, #12, #13: per-run cap, per-user cap, manual uncapped, lock."""
    hdr, _, prov_id, default_bot = await _setup_user_with_provider(client)
    test_settings.default_bot_max_creates_per_run = 2
    test_settings.default_bot_max_bots = 2

    # Switch default bot to auto_all for fast cap testing.
    await client.patch(
        f"/api/v1/bots/{default_bot['id']}",
        headers=hdr,
        json={"execution_policy": "auto_all"},
    )

    # Manual bot creation is uncapped (§17.6 #4): create 3 manual bots first.
    for i in range(3):
        r = await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={"name": f"Manual{i}", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
        assert r.status_code == 201

    # One user message attempts 3 creates: 2 succeed, 3rd hits per-run cap (§17.6 #13).
    def_conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()
    step = 0

    def three_creates_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step <= 3:
            return _openai_tool_call_sse(
                f"c_{step}", "create_bot", {"name": f"AutoBot{step}", "system_prompt": "hi"}
            )
        return _openai_text_sse("Created 2, 3rd hit cap.")

    set_transport_override(_make_mock_llm(three_creates_llm))
    r = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Create 3 bots"},
    )
    evs = _parse_sse(r.text)
    tc_ends = [d for _, e, d in evs if e == "tool_call_result"]
    assert tc_ends[0]["status"] == "done"
    assert tc_ends[1]["status"] == "done"
    assert tc_ends[2]["status"] == "error"
    assert tc_ends[2]["output"]["code"] == "max_creates_per_run_exceeded"
    first_auto_id = tc_ends[0]["output"]["id"]

    # New user message hits per-user cap (2 existing default-bot-created bots).
    step = 0

    def one_create_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "cap_1", "create_bot", {"name": "OverCap", "system_prompt": "hi"}
            )
        return _openai_text_sse("Over cap.")

    set_transport_override(_make_mock_llm(one_create_llm))
    r2 = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Create one more"},
    )
    tc2 = [d for _, e, d in _parse_sse(r2.text) if e == "tool_call_result"][0]
    assert tc2["status"] == "error"
    assert tc2["output"]["code"] == "max_default_bot_bots_exceeded"

    # Deleting one default-bot-created bot frees a slot (§17.2: counts only still-existing bots).
    assert (await client.delete(f"/api/v1/bots/{first_auto_id}", headers=hdr)).status_code == 204
    step = 0
    r3 = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Now create one"},
    )
    tc3 = [d for _, e, d in _parse_sse(r3.text) if e == "tool_call_result"][0]
    assert tc3["status"] == "done"

    # Concurrent runs cannot exceed DEFAULT_BOT_MAX_BOTS=3 under per-user lock (§17.6 #12).
    test_settings.default_bot_max_bots = 3
    from app.db.session import get_session_factory

    factory = get_session_factory()
    uid = uuid.UUID(default_bot["user_id"])
    actor_id = uuid.UUID(default_bot["id"])

    async def _concurrent_create(idx: int):
        async with factory() as s:
            ctx = ToolContext(
                db=s,
                settings=test_settings,
                user_id=uid,
                bot_id=actor_id,
                conversation_id=uuid.UUID(def_conv["id"]),
                message_id=uuid.uuid4(),
                extra={},
            )
            return await _handle_create_bot(ctx, {"name": f"RaceBot{idx}", "system_prompt": "hi"})

    race_results = await asyncio.gather(*[_concurrent_create(i) for i in range(4)])
    succeeded = [r for r in race_results if r.status == "done"]
    errored = [r for r in race_results if r.status == "error"]
    assert len(succeeded) == 1
    assert len(errored) == 3
    assert all(r.output["code"] == "max_default_bot_bots_exceeded" for r in errored)


async def test_stop_during_pending_management_approval(
    client: AsyncClient, db_session: AsyncSession
):
    """§17.6 #10: Stop during pending management approval cancels it and changes nothing."""
    hdr, _, _, default_bot = await _setup_user_with_provider(client)
    def_conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()

    set_transport_override(
        _make_mock_llm(
            lambda _b: _openai_tool_call_sse(
                "stop_cb", "create_bot", {"name": "NeverCreated", "system_prompt": "hi"}
            )
        )
    )

    chat_task = asyncio.create_task(
        client.post(
            f"/api/v1/conversations/{def_conv['id']}/messages",
            headers=hdr,
            json={"content": "Create a bot"},
        )
    )

    approval_row = None
    for _ in range(60):
        rows = (await client.get("/api/v1/approvals?status=pending", headers=hdr)).json()
        if rows:
            approval_row = rows[0]
            break
        await asyncio.sleep(0.03)
    assert approval_row is not None

    stop_res = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages/{approval_row['message_id']}/stop",
        headers=hdr,
    )
    assert stop_res.status_code == 200

    chat_resp = await chat_task
    await wait_for_all_streams()
    evs = _parse_sse(chat_resp.text)
    end_evs = [d for _, e, d in evs if e == "message_end"]
    assert end_evs and end_evs[-1]["finish_reason"] == "stopped"

    # Approval is denied, bot was NOT created, audit is empty.
    app_after = (
        await db_session.execute(
            select(ToolApproval).where(ToolApproval.id == uuid.UUID(approval_row["id"]))
        )
    ).scalar_one()
    assert app_after.status == "denied"
    bots_after = (await client.get("/api/v1/bots", headers=hdr)).json()
    assert all(b["name"] != "NeverCreated" for b in bots_after)
    assert (await client.get("/api/v1/management-audit", headers=hdr)).json() == []


async def test_leader_routing_workflows_parallel_removed_bot_and_mgmt_scope(client: AsyncClient):
    """AC-14.8..14.13, §17.3, §17.6 #14, #17, #18: workflows, parallel, removed bot, role update."""
    hdr, _, prov_id, default_bot = await _setup_user_with_provider(client)

    b_a = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "DevA",
                "system_prompt": "ROLE:DEVA",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()
    b_b = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "DevB",
                "system_prompt": "ROLE:DEVB",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()
    b_c = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "DevC",
                "system_prompt": "ROLE:DEVC",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()

    room = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={
                "title": "Eng Team",
                "bot_ids": [default_bot["id"], b_a["id"], b_b["id"], b_c["id"]],
                "leader_bot_id": default_bot["id"],
            },
        )
    ).json()

    # Default workflow: Step 0 sequential (DevA), Step 1 parallel (DevB, DevC).
    wf = (
        await client.post(
            f"/api/v1/rooms/{room['id']}/workflows",
            headers=hdr,
            json={
                "name": "Build Flow",
                "rules": "Share concise findings.",
                "is_default": True,
                "steps": [
                    {
                        "title": "Design",
                        "bot_ids": [b_a["id"]],
                        "instructions": "Draft design.",
                        "mode": "sequential",
                    },
                    {
                        "title": "Implement",
                        "bot_ids": [b_b["id"], b_c["id"]],
                        "instructions": "Build in parallel.",
                        "mode": "parallel",
                    },
                ],
            },
        )
    ).json()

    # Remove DevC so Step 1 has a removed bot -> should emit notice and still run DevB.
    await client.delete(f"/api/v1/rooms/{room['id']}/participants/{b_c['id']}", headers=hdr)

    tools_seen_by_turn: list[tuple[str, list[str]]] = []

    def wf_llm(body: dict[str, Any]) -> bytes:
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        tool_names = [t["function"]["name"] for t in (body.get("tools") or [])]
        if "ROLE:DEVA" in sys_txt:
            tools_seen_by_turn.append(("member_deva", tool_names))
            return _openai_text_sse("Design doc ready.")
        if "ROLE:DEVB" in sys_txt:
            tools_seen_by_turn.append(("member_devb", tool_names))
            assert "Design doc ready." in sys_txt
            return _openai_text_sse("DevB implementation done.")
        if "Synthesize the team's work" in sys_txt:
            tools_seen_by_turn.append(("final_answer", tool_names))
            assert "DevB implementation done." in sys_txt
            return _openai_text_sse("Final synthesized answer.")
        tools_seen_by_turn.append(("leader_plan", tool_names))
        return _openai_text_sse("Starting default workflow.")

    set_transport_override(_make_mock_llm(wf_llm))
    resp = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=hdr,
        json={"content": "Build the feature @DevA"},
    )
    assert resp.status_code == 200
    evs = _parse_sse(resp.text)

    # §17.6 #14: management tools ONLY in leader_plan, NOT in member or final_answer.
    by_turn = dict(tools_seen_by_turn)
    assert "create_bot" in by_turn["leader_plan"]
    assert "create_bot" not in by_turn["member_deva"]
    assert "create_bot" not in by_turn["member_devb"]
    assert "create_bot" not in by_turn["final_answer"]

    # §17.6 #17: 0-based step_index.
    step_starts = [d for _, e, d in evs if e == "workflow_step_start"]
    assert [s["step_index"] for s in step_starts] == [0, 1]
    assert step_starts[0]["workflow_id"] == wf["id"]
    assert any(e == "notice" and b_c["id"] in d["message"] for _, e, d in evs)

    # Verify skip_workflow emits team_role_update AFTER message_end (§17.6 #18).
    skip_step = 0

    def skip_llm(body: dict[str, Any]) -> bytes:
        nonlocal skip_step
        skip_step += 1
        if skip_step == 1:
            return _openai_tool_call_sse("sk_1", "skip_workflow", {})
        return _openai_text_sse("Direct answer without workflow.")

    set_transport_override(_make_mock_llm(skip_llm))
    r_skip = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=hdr,
        json={"content": "Quick question"},
    )
    evs_skip = _parse_sse(r_skip.text)
    ev_names = [e for _, e, _ in evs_skip]
    assert "message_end" in ev_names and "team_role_update" in ev_names
    assert ev_names.index("message_end") < ev_names.index("team_role_update")


async def test_workflow_parallel_failure_resume_budget_and_stop(client: AsyncClient):
    """AC-14.10, §17.3, §17.6 #11: parallel failure, resume once, budget cap, Stop."""
    hdr, _, prov_id, _ = await _setup_user_with_provider(client)
    leader = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "Lead",
                "system_prompt": "ROLE:LEAD",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()
    m1 = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "Mem1",
                "system_prompt": "ROLE:M1",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()
    m2 = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "Mem2",
                "system_prompt": "ROLE:M2",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()

    room = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={
                "title": "Fail & Resume",
                "bot_ids": [leader["id"], m1["id"], m2["id"]],
                "leader_bot_id": leader["id"],
                "workflow_max_turns": 10,
            },
        )
    ).json()

    wf = (
        await client.post(
            f"/api/v1/rooms/{room['id']}/workflows",
            headers=hdr,
            json={
                "name": "TwoStep",
                "is_default": True,
                "steps": [
                    {"title": "ParallelStep", "bot_ids": [m1["id"], m2["id"]], "mode": "parallel"},
                    {"title": "SecondStep", "bot_ids": [m2["id"]], "mode": "sequential"},
                ],
            },
        )
    ).json()

    # 1. Parallel failure: Mem1 errors, Mem2 STILL finishes (§17.6 #11), Step 1 does NOT run yet;
    #    leader resumes from start_step=1 once and writes final_answer.
    m2_completed_step0 = False
    resumed = False

    async def fail_and_resume_llm(body: dict[str, Any]) -> Any:
        nonlocal m2_completed_step0, resumed
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        has_tool_res = any(m["role"] == "tool" for m in body["messages"])
        if "ROLE:M1" in sys_txt:
            return httpx.Response(500, json={"error": {"message": "m1 exploded"}})
        if "ROLE:M2" in sys_txt:
            if "ParallelStep" in sys_txt:
                await asyncio.sleep(0.05)
                m2_completed_step0 = True
                return _openai_text_sse("Mem2 sibling finished!")
            return _openai_text_sse("Mem2 completed SecondStep after resume.")
        if "FAILURE NOTICE" in sys_txt and not has_tool_res and not resumed:
            resumed = True
            return _openai_tool_call_sse(
                "res_1", "run_workflow", {"workflow": wf["id"], "start_step": 1}
            )
        return _openai_text_sse("Leader final response.")

    set_transport_override(_make_mock_llm(fail_and_resume_llm))
    r1 = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=hdr,
        json={"content": "Run with failure"},
    )
    assert r1.status_code == 200
    assert m2_completed_step0 is True
    evs1 = _parse_sse(r1.text)
    step_ends = [d for _, e, d in evs1 if e == "workflow_step_end"]
    assert step_ends[0] == {"workflow_id": wf["id"], "step_index": 0, "status": "failed"}
    assert step_ends[1] == {"workflow_id": wf["id"], "step_index": 1, "status": "completed"}

    # 2. Budget cap: workflow_max_turns=1 emits notice and moves to final_answer.
    await client.patch(
        f"/api/v1/rooms/{room['id']}",
        headers=hdr,
        json={"workflow_max_turns": 1},
    )
    set_transport_override(_make_mock_llm(lambda _b: _openai_text_sse("ok")))
    r2 = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=hdr,
        json={"content": "Test budget"},
    )
    evs2 = _parse_sse(r2.text)
    assert any(e == "notice" and "budget" in d["message"].lower() for _, e, d in evs2)
    assert any(e == "turn_start" and d["team_role"] == "final_answer" for _, e, d in evs2)

    # 3. Stop during workflow cancels running turn + remaining steps, NO final_answer produced.
    await client.patch(
        f"/api/v1/rooms/{room['id']}",
        headers=hdr,
        json={"workflow_max_turns": 10},
    )

    async def slow_member_llm(body: dict[str, Any]) -> bytes:
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        if "ROLE:M1" in sys_txt or "ROLE:M2" in sys_txt:
            await asyncio.sleep(0.5)
            return _openai_text_sse("slow")
        return _openai_text_sse("Lead planning.")

    set_transport_override(_make_mock_llm(slow_member_llm))
    run_task = asyncio.create_task(
        client.post(
            f"/api/v1/rooms/{room['id']}/messages",
            headers=hdr,
            json={"content": "Stop mid workflow"},
        )
    )
    await asyncio.sleep(0.12)
    stop_res = await client.post(f"/api/v1/rooms/{room['id']}/stop", headers=hdr)
    assert stop_res.status_code == 200
    r3 = await run_task
    await wait_for_all_room_runs()
    evs3 = _parse_sse(r3.text)
    end3 = [d for _, e, d in evs3 if e == "room_run_end"][0]
    assert end3["stopped"] is True
    assert not any(e == "turn_start" and d["team_role"] == "final_answer" for _, e, d in evs3)


async def test_group_and_workflow_management_tools_membership_rules_and_audit(
    client: AsyncClient, db_session: AsyncSession
):
    """AC-14.3, AC-14.6, §17.6 #5, #6, #7: group/workflow tools, membership codes, audit."""
    hdr, admin_tok, prov_id, default_bot = await _setup_user_with_provider(client)
    other_hdr = await _create_second_user(client, admin_tok, "mgmt_other")
    other_bots = (await client.get("/api/v1/bots", headers=other_hdr)).json()
    other_default = next(b for b in other_bots if b["is_default"])
    other_room = await client.post(
        "/api/v1/rooms",
        headers=other_hdr,
        json={"title": "Foreign Group", "bot_ids": [other_default["id"]]},
    )
    # Other user's room may need 2 members; fall back to a second bot if creation failed.
    if other_room.status_code != 201:
        ob = (
            await client.post("/api/v1/bots", headers=other_hdr, json={"name": "ForeignBot"})
        ).json()
        other_room = await client.post(
            "/api/v1/rooms",
            headers=other_hdr,
            json={"title": "Foreign Group", "bot_ids": [other_default["id"], ob["id"]]},
        )
    assert other_room.status_code == 201, other_room.text
    other_room = other_room.json()

    members = []
    for name in ("Alpha", "Beta", "Gamma", "Delta"):
        members.append((await client.post("/api/v1/bots", headers=hdr, json={"name": name})).json())
    alpha, beta, gamma, delta = members
    def_conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()
    uid = uuid.UUID(default_bot["user_id"])

    def ctx() -> ToolContext:
        return ToolContext(
            db=db_session,
            settings=get_settings(),
            user_id=uid,
            bot_id=uuid.UUID(default_bot["id"]),
            conversation_id=uuid.UUID(def_conv["id"]),
            message_id=uuid.uuid4(),
            extra={},
        )

    async def audit_actions() -> list[str]:
        rows = (await client.get("/api/v1/management-audit?limit=200", headers=hdr)).json()
        return [r["action"] for r in rows]

    # §17.6 #6: create_group needs 2..10 distinct members.
    one = await _handle_create_group(ctx(), {"title": "Solo", "members": ["Alpha"]})
    assert one.status == "error" and one.output["code"] == "min_participants_required"
    dup = await _handle_create_group(ctx(), {"title": "Dup", "members": ["Alpha", alpha["id"]]})
    assert dup.status == "error" and dup.output["code"] == "min_participants_required"
    many_names = []
    for i in range(11):
        many_names.append(
            (await client.post("/api/v1/bots", headers=hdr, json={"name": f"Extra{i}"})).json()[
                "id"
            ]
        )
    too_many = await _handle_create_group(ctx(), {"title": "Crowd", "members": many_names})
    assert too_many.status == "error" and too_many.output["code"] == "max_participants_exceeded"
    foreign = await _handle_create_group(
        ctx(), {"title": "Leak", "members": ["Alpha", other_default["id"]]}
    )
    assert foreign.status == "error" and foreign.output["code"] == "not_found"
    assert "create_group" not in await audit_actions()

    created = await _handle_create_group(
        ctx(),
        {"title": "Build\x00 Team", "members": ["Alpha", "Beta"], "leader": "Beta"},
    )
    assert created.status == "done", created.output
    groups = (await client.get("/api/v1/rooms", headers=hdr)).json()
    group = next(g for g in groups if g["title"] == "Build Team")
    assert group["leader_bot_id"] == beta["id"]
    assert group["routing_mode"] == "leader"

    listed = await _handle_list_groups(ctx(), {})
    assert listed.status == "done"
    assert "Foreign Group" not in json.dumps(listed.output)
    inspected = await _handle_inspect_group(ctx(), {"group": "Build Team"})
    assert inspected.status == "done"
    foreign_inspect = await _handle_inspect_group(ctx(), {"group": other_room["id"]})
    assert foreign_inspect.status == "error" and foreign_inspect.output["code"] == "not_found"

    # §17.6 #5: membership tools reuse M4 participant error codes.
    again = await _handle_add_group_member(ctx(), {"group": group["id"], "bot": "Alpha"})
    assert again.status == "error" and again.output["code"] == "already_participant"
    added = await _handle_add_group_member(ctx(), {"group": "Build Team", "bot": gamma["id"]})
    assert added.status == "done", added.output
    missing = await _handle_remove_group_member(ctx(), {"group": group["id"], "bot": delta["id"]})
    assert missing.status == "error" and missing.output["code"] == "not_found"
    not_leader = await _handle_set_group_leader(ctx(), {"group": group["id"], "bot": delta["id"]})
    assert not_leader.status == "error" and not_leader.output["code"] == "invalid_coordinator"
    leader = await _handle_set_group_leader(ctx(), {"group": group["id"], "bot": "Gamma"})
    assert leader.status == "done", leader.output
    after_leader = (await client.get(f"/api/v1/rooms/{group['id']}", headers=hdr)).json()
    assert after_leader["leader_bot_id"] == gamma["id"]

    # Removing the leader promotes the next member.
    removed = await _handle_remove_group_member(ctx(), {"group": group["id"], "bot": "Gamma"})
    assert removed.status == "done", removed.output
    after_remove = (await client.get(f"/api/v1/rooms/{group['id']}", headers=hdr)).json()
    assert after_remove["leader_bot_id"] in {alpha["id"], beta["id"]}
    last = await _handle_remove_group_member(ctx(), {"group": group["id"], "bot": "Alpha"})
    assert last.status == "error" and last.output["code"] == "min_participants_required"

    updated = await _handle_update_group(
        ctx(), {"group": group["id"], "title": "Build Squad", "instructions": "Ship\x00 it."}
    )
    assert updated.status == "done", updated.output
    squad = (await client.get(f"/api/v1/rooms/{group['id']}", headers=hdr)).json()
    assert squad["title"] == "Build Squad"
    assert squad["room_instructions"] == "Ship it."

    # Workflow management tools.
    wf = await _handle_create_workflow(
        ctx(),
        {
            "group": "Build Squad",
            "name": "Release",
            "is_default": True,
            "steps": [
                {"title": "Plan", "bot_ids": ["Alpha"], "mode": "sequential"},
                {"title": "Build", "bot_ids": ["Alpha", "Beta"], "mode": "parallel"},
            ],
        },
    )
    assert wf.status == "done", wf.output
    wfs = (await client.get(f"/api/v1/rooms/{group['id']}/workflows", headers=hdr)).json()
    assert len(wfs) == 1 and wfs[0]["name"] == "Release" and wfs[0]["is_default"] is True
    bad_step = await _handle_create_workflow(
        ctx(),
        {
            "group": "Build Squad",
            "name": "Bad",
            "steps": [{"title": "X", "bot_ids": [delta["id"]]}],
        },
    )
    assert bad_step.status == "error"
    listed_wf = await _handle_list_workflows(ctx(), {"group": "Build Squad"})
    assert listed_wf.status == "done" and "Release" in json.dumps(listed_wf.output)
    upd_wf = await _handle_update_workflow(
        ctx(), {"workflow": wfs[0]["id"], "name": "Release v2", "rules": "Be brief."}
    )
    assert upd_wf.status == "done", upd_wf.output
    wf_after = (await client.get(f"/api/v1/workflows/{wfs[0]['id']}", headers=hdr)).json()
    assert wf_after["name"] == "Release v2" and wf_after["rules"] == "Be brief."
    deleted = await _handle_delete_workflow(ctx(), {"workflow": "Release v2"})
    assert deleted.status == "done", deleted.output
    assert (await client.get(f"/api/v1/workflows/{wfs[0]['id']}", headers=hdr)).status_code == 404

    actions = await audit_actions()
    for expected in (
        "create_group",
        "add_group_member",
        "set_group_leader",
        "remove_group_member",
        "update_group",
        "create_workflow",
        "update_workflow",
        "delete_workflow",
    ):
        assert expected in actions, (expected, actions)
    # Failed writes are not audited (§17.6 #7).
    assert actions.count("create_group") == 1
    assert actions.count("remove_group_member") == 1
    assert actions.count("create_workflow") == 1


async def test_ambiguous_names_approve_every_and_update_group_approval(client: AsyncClient):
    """§17.2 approval rule, approve_every, ambiguous_name, update_group under safe_reads_auto."""
    hdr, _, prov_id, default_bot = await _setup_user_with_provider(client)
    twin_a = (await client.post("/api/v1/bots", headers=hdr, json={"name": "Twin"})).json()
    twin_b = (await client.post("/api/v1/bots", headers=hdr, json={"name": "Twin"})).json()
    helper = (await client.post("/api/v1/bots", headers=hdr, json={"name": "Helper"})).json()
    group = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={"title": "Pair", "bot_ids": [twin_a["id"], helper["id"]]},
        )
    ).json()
    def_conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()

    # Ambiguous bot name fails before any approval card.
    step = 0

    def ambiguous_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse("amb_1", "update_bot", {"bot": "Twin", "name": "Renamed"})
        return _openai_text_sse("Ambiguous.")

    set_transport_override(_make_mock_llm(ambiguous_llm))
    r_amb = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Rename Twin"},
    )
    evs = _parse_sse(r_amb.text)
    assert not any(e == "tool_approval_required" for _, e, _ in evs)
    assert [d for _, e, d in evs if e == "tool_call_result"][0]["output"][
        "code"
    ] == "ambiguous_name"
    assert twin_b["id"]

    # update_group under safe_reads_auto waits for approval (§17.2 / AC-14.7).
    step = 0

    def upd_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "ug_safe", "update_group", {"group": "Pair", "instructions": "Careful."}
            )
        return _openai_text_sse("Updated.")

    set_transport_override(_make_mock_llm(upd_llm))

    async def _decide(action: str) -> dict[str, Any]:
        for _ in range(80):
            rows = (await client.get("/api/v1/approvals?status=pending", headers=hdr)).json()
            if rows:
                res = await client.post(f"/api/v1/approvals/{rows[0]['id']}/{action}", headers=hdr)
                assert res.status_code == 200, res.text
                return rows[0]
            await asyncio.sleep(0.03)
        raise AssertionError("Pending approval never appeared")

    approver = asyncio.create_task(_decide("approve"))
    r_upd = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Update Pair instructions"},
    )
    row = await approver
    assert row["tool_name"] == "update_group"
    assert any(e == "tool_approval_required" for _, e, _ in _parse_sse(r_upd.text))
    pair = (await client.get(f"/api/v1/rooms/{group['id']}", headers=hdr)).json()
    assert pair["room_instructions"] == "Careful."

    # approve_every: management writes still require approval.
    await client.patch(
        f"/api/v1/bots/{default_bot['id']}",
        headers=hdr,
        json={"execution_policy": "approve_every"},
    )
    step = 0

    def create_llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "cb_every", "create_bot", {"name": "EveryBot", "system_prompt": "hi"}
            )
        return _openai_text_sse("Created.")

    set_transport_override(_make_mock_llm(create_llm))
    approver2 = asyncio.create_task(_decide("approve"))
    r_every = await client.post(
        f"/api/v1/conversations/{def_conv['id']}/messages",
        headers=hdr,
        json={"content": "Create EveryBot"},
    )
    row2 = await approver2
    assert row2["tool_name"] == "create_bot"
    assert any(e == "tool_approval_required" for _, e, _ in _parse_sse(r_every.text))
    bots = (await client.get("/api/v1/bots", headers=hdr)).json()
    assert any(b["name"] == "EveryBot" for b in bots)


async def test_mentions_keep_leader_routing_and_sequential_multi_bot_order(client: AsyncClient):
    """AC-14.12, §17.3: @mentions do not reroute; sequential step runs its bots in order."""
    hdr, _, prov_id, _ = await _setup_user_with_provider(client)
    leader = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "Lead",
                "system_prompt": "ROLE:LEAD",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()
    first = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "First",
                "system_prompt": "ROLE:FIRST",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()
    second = (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={
                "name": "Second",
                "system_prompt": "ROLE:SECOND",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={
                "title": "Seq Team",
                "bot_ids": [leader["id"], first["id"], second["id"]],
                "routing_mode": "leader",
                "leader_bot_id": leader["id"],
                "workflow_max_turns": 10,
            },
        )
    ).json()
    await client.post(
        f"/api/v1/rooms/{room['id']}/workflows",
        headers=hdr,
        json={
            "name": "Seq Flow",
            "is_default": True,
            "steps": [
                {
                    "title": "Handoff",
                    "bot_ids": [first["id"], second["id"]],
                    "mode": "sequential",
                }
            ],
        },
    )

    order: list[str] = []
    leader_saw_mention = False

    def seq_llm(body: dict[str, Any]) -> bytes:
        nonlocal leader_saw_mention
        sys_txt = " ".join(
            m["content"] if isinstance(m["content"], str) else json.dumps(m["content"])
            for m in body["messages"]
            if m["role"] == "system"
        )
        if "ROLE:FIRST" in sys_txt:
            order.append("first")
            return _openai_text_sse("First finished.")
        if "ROLE:SECOND" in sys_txt:
            order.append("second")
            assert "First finished." in sys_txt
            return _openai_text_sse("Second finished.")
        if "Synthesize the team's work" in sys_txt:
            order.append("final")
            return _openai_text_sse("Final.")
        order.append("leader")
        if "mentioned" in sys_txt.lower() and "Second" in sys_txt:
            leader_saw_mention = True
        return _openai_text_sse("Running the workflow.")

    set_transport_override(_make_mock_llm(seq_llm))
    resp = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=hdr,
        json={"content": "@Second please handle this"},
    )
    assert resp.status_code == 200
    await wait_for_all_room_runs()
    assert order[0] == "leader"
    assert order.index("first") < order.index("second") < order.index("final")
    assert leader_saw_mention is True
    evs = _parse_sse(resp.text)
    starts = [d for _, e, d in evs if e == "turn_start"]
    assert starts[0]["bot_id"] == leader["id"]
    assert starts[0]["team_role"] == "leader_plan"
    member_starts = [d for d in starts if d.get("team_role") == "member"]
    assert [d["bot_id"] for d in member_starts] == [first["id"], second["id"]]
    assert all(d["workflow_step_index"] == 0 for d in member_starts)
