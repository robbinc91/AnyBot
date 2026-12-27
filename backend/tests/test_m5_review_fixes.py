"""Regression tests for the Tech Lead review of the M5 backend."""

import asyncio
import json
import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.rate_limit import get_redis_client
from app.services.providers import set_transport_override
from app.services.rooms import room_events_redis_key, wait_for_all_room_runs
from tests.test_m5_teams_workflows import (
    _make_mock_llm,
    _openai_text_sse,
    _openai_tool_call_sse,
    _parse_sse,
    _setup_user_with_provider,
)


def _openai_tool_calls_sse(calls: list[tuple[str, str, dict[str, Any]]]) -> bytes:
    chunks = [
        {
            "id": "cmpl-m5-multi",
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "index": i,
                                "id": cid,
                                "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args)},
                            }
                            for i, (cid, name, args) in enumerate(calls)
                        ],
                    },
                    "finish_reason": None,
                }
            ],
        },
        {
            "id": "cmpl-m5-multi",
            "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
        },
    ]
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def _sys(body: dict[str, Any]) -> str:
    return " ".join(
        m["content"] if isinstance(m["content"], str) else json.dumps(m["content"])
        for m in body["messages"]
        if m["role"] == "system"
    )


async def _bot(client: AsyncClient, hdr: dict, prov_id: str, name: str, **extra: Any) -> dict:
    return (
        await client.post(
            "/api/v1/bots",
            headers=hdr,
            json={"name": name, "provider_id": prov_id, "model_id": "gpt-4o-mini", **extra},
        )
    ).json()


async def _pending_approvals(client: AsyncClient, hdr: dict) -> list[dict]:
    return (await client.get("/api/v1/approvals?status=pending", headers=hdr)).json()


async def test_approval_uses_normalized_bot_write_payload(client: AsyncClient):
    """Review #1: coerced truthy shell / MCP lists cannot bypass approval under auto_all."""
    hdr, _, prov_id, default_bot = await _setup_user_with_provider(client)
    await client.patch(
        f"/api/v1/bots/{default_bot['id']}", headers=hdr, json={"execution_policy": "auto_all"}
    )
    conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()
    mcp = (
        await client.post(
            "/api/v1/mcp/servers",
            headers=hdr,
            json={"name": "RevMCP", "transport": "streamable-http", "url": "https://example.com/m"},
        )
    ).json()

    async def run_call(name: str, args: dict[str, Any]) -> tuple[list, bool]:
        step = 0

        def llm(body: dict[str, Any]) -> bytes:
            nonlocal step
            step += 1
            if step == 1:
                return _openai_tool_call_sse("rv", name, args)
            return _openai_text_sse("ok")

        set_transport_override(_make_mock_llm(llm))
        task = asyncio.create_task(
            client.post(
                f"/api/v1/conversations/{conv['id']}/messages",
                headers=hdr,
                json={"content": "do it"},
            )
        )
        asked = False
        for _ in range(60):
            rows = await _pending_approvals(client, hdr)
            if rows:
                asked = True
                await client.post(f"/api/v1/approvals/{rows[0]['id']}/deny", headers=hdr)
                break
            if task.done():
                break
            await asyncio.sleep(0.03)
        resp = await task
        return _parse_sse(resp.text), asked

    for shell_value in ("yes", "true", 1, "on"):
        _, asked = await run_call(
            "create_bot",
            {
                "name": f"ShellBot-{shell_value}",
                "system_prompt": "x",
                "enabled_tools": {"shell": shell_value},
            },
        )
        assert asked, f"shell={shell_value!r} bypassed approval"
        bots = (await client.get("/api/v1/bots", headers=hdr)).json()
        assert not any(b["name"] == f"ShellBot-{shell_value}" for b in bots)

    # Plain create without privilege grants still runs automatically under auto_all.
    _, asked = await run_call("create_bot", {"name": "PlainBot", "system_prompt": "x"})
    assert not asked
    bots = (await client.get("/api/v1/bots", headers=hdr)).json()
    plain = next(b for b in bots if b["name"] == "PlainBot")

    _, asked = await run_call("update_bot", {"bot": plain["id"], "enabled_tools": {"shell": "yes"}})
    assert asked
    after = (await client.get(f"/api/v1/bots/{plain['id']}", headers=hdr)).json()
    assert after["enabled_tools"]["shell"] is False

    _, asked = await run_call("update_bot", {"bot": plain["id"], "execution_policy": "auto_all"})
    assert asked

    _, asked = await run_call(
        "create_bot",
        {
            "name": "McpBot",
            "system_prompt": "x",
            "enabled_tools": {"mcp_server_ids": [mcp["id"]]},
        },
    )
    assert asked

    # Harmless update under auto_all stays automatic.
    _, asked = await run_call("update_bot", {"bot": plain["id"], "description": "fine"})
    assert not asked


async def test_turn_start_restores_m4_fields_and_one_based_index(client: AsyncClient):
    """Review #2: turn_start carries room_id, avatar_icon, max_turns, 1-based turn_index."""
    hdr, _, prov_id, _ = await _setup_user_with_provider(client)
    lead = await _bot(client, hdr, prov_id, "Lead", system_prompt="ROLE:LEAD", avatar_icon="🧭")
    mem = await _bot(client, hdr, prov_id, "Mem", system_prompt="ROLE:MEM")
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={
                "title": "Turns",
                "bot_ids": [lead["id"], mem["id"]],
                "leader_bot_id": lead["id"],
                "workflow_max_turns": 7,
            },
        )
    ).json()

    def llm(body: dict[str, Any]) -> bytes:
        sys_txt = _sys(body)
        if "ROLE:MEM" in sys_txt:
            return _openai_text_sse("member out")
        if "Synthesize the team's work" in sys_txt:
            return _openai_text_sse("final")
        if any(m["role"] == "tool" for m in body["messages"]):
            return _openai_text_sse("assigned")
        return _openai_tool_call_sse("a1", "assign_to_member", {"bot": "Mem", "task": "work"})

    set_transport_override(_make_mock_llm(llm))
    r = await client.post(
        f"/api/v1/rooms/{room['id']}/messages", headers=hdr, json={"content": "go"}
    )
    await wait_for_all_room_runs()
    turns = [d for _, e, d in _parse_sse(r.text) if e == "turn_start"]
    assert [t["turn_index"] for t in turns] == [1, 2, 3]
    for t in turns:
        assert t["room_id"] == room["id"]
        assert t["max_turns"] == 7
        assert "avatar_icon" in t
    assert turns[0]["avatar_icon"] == "🧭"

    redis = await get_redis_client(get_settings())
    replay = await client.get(f"/api/v1/rooms/{room['id']}/stream?after_seq=0", headers=hdr)
    redis_turns = [d for _, e, d in _parse_sse(replay.text) if e == "turn_start"]
    assert [t["turn_index"] for t in redis_turns] == [1, 2, 3]

    await redis.delete(room_events_redis_key(uuid.UUID(room["id"])))
    db_replay = await client.get(f"/api/v1/rooms/{room['id']}/stream", headers=hdr)
    # M4 deliberately emits no turn_start in the DB fallback replay.
    assert not any(e == "turn_start" for _, e, _ in _parse_sse(db_replay.text))


async def _leader_default_room(client: AsyncClient) -> tuple[dict, str, dict, dict, dict]:
    hdr, _, prov_id, default_bot = await _setup_user_with_provider(client)
    await client.patch(
        f"/api/v1/bots/{default_bot['id']}",
        headers=hdr,
        json={"provider_id": prov_id, "model_id": "gpt-4o-mini", "execution_policy": "auto_all"},
    )
    a = await _bot(client, hdr, prov_id, "Alpha", system_prompt="ROLE:ALPHA")
    b = await _bot(client, hdr, prov_id, "Beta", system_prompt="ROLE:BETA")
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={
                "title": "Lead Room",
                "bot_ids": [default_bot["id"], a["id"]],
                "leader_bot_id": default_bot["id"],
            },
        )
    ).json()
    conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()
    return hdr, conv["id"], room, a, b


async def test_leader_tools_see_same_turn_workflow_and_member(client: AsyncClient):
    """Review #3: workflows/members created in the leader_plan turn are usable immediately."""
    hdr, _, room, alpha, beta = await _leader_default_room(client)
    step = 0

    def llm(body: dict[str, Any]) -> bytes:
        nonlocal step
        sys_txt = _sys(body)
        if "ROLE:ALPHA" in sys_txt:
            return _openai_text_sse("alpha did it")
        if "ROLE:BETA" in sys_txt:
            return _openai_text_sse("beta did it")
        if "Synthesize the team's work" in sys_txt:
            return _openai_text_sse("final")
        step += 1
        if step == 1:
            return _openai_tool_calls_sse(
                [
                    (
                        "cw",
                        "create_workflow",
                        {
                            "group": "Lead Room",
                            "name": "Fresh Flow",
                            "steps": [{"title": "Do", "bot_ids": ["Alpha"]}],
                        },
                    ),
                    ("am", "add_group_member", {"group": "Lead Room", "bot": "Beta"}),
                ]
            )
        if step == 2:
            return _openai_tool_calls_sse(
                [
                    ("rw", "run_workflow", {"workflow": "Fresh Flow"}),
                    ("as", "assign_to_member", {"bot": "Beta", "task": "help"}),
                ]
            )
        return _openai_text_sse("planned")

    set_transport_override(_make_mock_llm(llm))
    r = await client.post(
        f"/api/v1/rooms/{room['id']}/messages", headers=hdr, json={"content": "build"}
    )
    await wait_for_all_room_runs()
    evs = _parse_sse(r.text)
    results = [d for _, e, d in evs if e == "tool_call_result"]
    by_name = {d.get("name"): d for d in results}
    assert by_name["run_workflow"]["status"] == "done", results
    assert by_name["assign_to_member"]["status"] == "done", results
    assert any(e == "workflow_start" and d["workflow_name"] == "Fresh Flow" for _, e, d in evs)
    msgs = (await client.get(f"/api/v1/rooms/{room['id']}/messages", headers=hdr)).json()
    members = [m["sender_bot_name"] for m in msgs if m["team_role"] == "member"]
    assert "Alpha" in members and "Beta" in members
    assert alpha["id"] and beta["id"]


async def test_resume_defaults_to_failed_workflow_and_final_prompt_has_no_resume(
    client: AsyncClient,
):
    """Review #4: omitted workflow on resume means the failed workflow; one resume only."""
    hdr, _, prov_id, _ = await _setup_user_with_provider(client)
    lead = await _bot(client, hdr, prov_id, "Lead", system_prompt="ROLE:LEAD")
    m1 = await _bot(client, hdr, prov_id, "Mem1", system_prompt="ROLE:M1")
    m2 = await _bot(client, hdr, prov_id, "Mem2", system_prompt="ROLE:M2")
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={
                "title": "Resume",
                "bot_ids": [lead["id"], m1["id"], m2["id"]],
                "leader_bot_id": lead["id"],
            },
        )
    ).json()
    default_wf = (
        await client.post(
            f"/api/v1/rooms/{room['id']}/workflows",
            headers=hdr,
            json={
                "name": "Default Flow",
                "is_default": True,
                "steps": [{"title": "DefaultStep", "bot_ids": [m2["id"]]}],
            },
        )
    ).json()
    other = (
        await client.post(
            f"/api/v1/rooms/{room['id']}/workflows",
            headers=hdr,
            json={
                "name": "Other Flow",
                "steps": [
                    {"title": "FailStep", "bot_ids": [m1["id"]]},
                    {"title": "RecoverStep", "bot_ids": [m2["id"]]},
                ],
            },
        )
    ).json()

    final_prompts: list[str] = []
    resumed_workflow_ids: list[str] = []
    phase = 0

    async def llm(body: dict[str, Any]) -> Any:
        nonlocal phase
        sys_txt = _sys(body)
        has_tool = any(m["role"] == "tool" for m in body["messages"])
        if "ROLE:M1" in sys_txt:
            from httpx import Response

            return Response(500, json={"error": {"message": "boom"}})
        if "ROLE:M2" in sys_txt:
            if "RecoverStep" in sys_txt:
                return Response(500, json={"error": {"message": "boom again"}})
            return _openai_text_sse("m2")
        if "FAILURE NOTICE" in sys_txt and not has_tool and phase == 0:
            phase = 1
            return _openai_tool_call_sse("res", "run_workflow", {"start_step": 1})
        if "Synthesize the team's work" in sys_txt or ("FAILURE NOTICE" in sys_txt and phase >= 1):
            final_prompts.append(sys_txt)
            return _openai_text_sse("final")
        if not has_tool:
            return _openai_tool_call_sse("rw", "run_workflow", {"workflow": other["id"]})
        return _openai_text_sse("planned")

    set_transport_override(_make_mock_llm(llm))
    r = await client.post(
        f"/api/v1/rooms/{room['id']}/messages", headers=hdr, json={"content": "go"}
    )
    await wait_for_all_room_runs()
    evs = _parse_sse(r.text)
    starts = [d["workflow_id"] for _, e, d in evs if e == "workflow_start"]
    assert starts[0] == other["id"]
    assert len(starts) >= 2
    assert starts[1] == other["id"], starts
    assert default_wf["id"] not in starts[1:]
    resumed_workflow_ids = starts
    assert final_prompts, "final answer turn missing"
    assert "run_workflow" not in final_prompts[-1]
    assert resumed_workflow_ids


async def test_parallel_siblings_do_not_see_each_others_output(client: AsyncClient):
    """Review #5: every parallel sibling's history is capped before the step started."""
    hdr, _, prov_id, _ = await _setup_user_with_provider(client)
    lead = await _bot(client, hdr, prov_id, "Lead", system_prompt="ROLE:LEAD")
    fast = await _bot(client, hdr, prov_id, "Fast", system_prompt="ROLE:FAST")
    slow = await _bot(client, hdr, prov_id, "Slow", system_prompt="ROLE:SLOW")
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=hdr,
            json={
                "title": "Parallel",
                "bot_ids": [lead["id"], fast["id"], slow["id"]],
                "leader_bot_id": lead["id"],
            },
        )
    ).json()
    await client.post(
        f"/api/v1/rooms/{room['id']}/workflows",
        headers=hdr,
        json={
            "name": "Par",
            "is_default": True,
            "steps": [
                {"title": "Together", "bot_ids": [fast["id"], slow["id"]], "mode": "parallel"}
            ],
        },
    )
    slow_saw: list[str] = []

    async def llm(body: dict[str, Any]) -> bytes:
        sys_txt = _sys(body)
        if "ROLE:FAST" in sys_txt:
            return _openai_text_sse("FAST_SECRET_OUTPUT")
        if "ROLE:SLOW" in sys_txt:
            await asyncio.sleep(0.4)
            blob = json.dumps(body["messages"])
            slow_saw.append(blob)
            return _openai_text_sse("slow done")
        if "Synthesize the team's work" in sys_txt:
            return _openai_text_sse("final")
        return _openai_text_sse("plan")

    set_transport_override(_make_mock_llm(llm))
    r = await client.post(
        f"/api/v1/rooms/{room['id']}/messages", headers=hdr, json={"content": "go"}
    )
    await wait_for_all_room_runs()
    assert r.status_code == 200
    assert slow_saw
    assert all("FAST_SECRET_OUTPUT" not in blob for blob in slow_saw)


async def test_update_bot_forces_approval_even_if_target_already_privileged(client: AsyncClient):
    """Cleanup #2: setting shell=true / auto_all always asks, even if the target already has it."""
    hdr, _, prov_id, default_bot = await _setup_user_with_provider(client)
    await client.patch(
        f"/api/v1/bots/{default_bot['id']}", headers=hdr, json={"execution_policy": "auto_all"}
    )
    priv = await _bot(
        client,
        hdr,
        prov_id,
        "Priv",
        enabled_tools={"shell": True},
        execution_policy="auto_all",
    )
    conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()

    async def run_call(args: dict[str, Any]) -> bool:
        step = 0

        def llm(body: dict[str, Any]) -> bytes:
            nonlocal step
            step += 1
            if step == 1:
                return _openai_tool_call_sse("rv2", "update_bot", args)
            return _openai_text_sse("ok")

        set_transport_override(_make_mock_llm(llm))
        task = asyncio.create_task(
            client.post(
                f"/api/v1/conversations/{conv['id']}/messages",
                headers=hdr,
                json={"content": "update"},
            )
        )
        asked = False
        for _ in range(60):
            rows = await _pending_approvals(client, hdr)
            if rows:
                asked = True
                await client.post(f"/api/v1/approvals/{rows[0]['id']}/approve", headers=hdr)
                break
            if task.done():
                break
            await asyncio.sleep(0.03)
        await task
        return asked

    assert await run_call({"bot": priv["id"], "enabled_tools": {"shell": "yes"}})
    assert await run_call({"bot": priv["id"], "execution_policy": "auto_all"})
    # Turning shell off is not a privilege grant and stays automatic under auto_all.
    assert not await run_call({"bot": priv["id"], "enabled_tools": {"shell": False}})


async def test_create_bot_and_audit_commit_together(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    """Cleanup #3: if the create_bot audit write fails, the bot is not persisted."""
    from sqlalchemy import func, select

    import app.services.management_tools as mt
    from app.db.models import ManagementAudit
    from app.services.tools import ToolContext

    hdr, _, _, default_bot = await _setup_user_with_provider(client)
    conv = (
        await client.post("/api/v1/conversations", headers=hdr, json={"bot_id": default_bot["id"]})
    ).json()
    uid = uuid.UUID(default_bot["user_id"])

    async def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("audit write failed")

    monkeypatch.setattr(mt, "record_management_audit", boom)
    ctx = ToolContext(
        db=db_session,
        settings=get_settings(),
        user_id=uid,
        bot_id=uuid.UUID(default_bot["id"]),
        conversation_id=uuid.UUID(conv["id"]),
        message_id=uuid.uuid4(),
        extra={},
    )
    raised = False
    try:
        await mt._handle_create_bot(ctx, {"name": "GhostBot", "system_prompt": "x"})
    except RuntimeError:
        raised = True
    assert raised
    await db_session.rollback()

    bots = (await client.get("/api/v1/bots", headers=hdr)).json()
    assert not any(b["name"] == "GhostBot" for b in bots)
    n_audit = await db_session.scalar(
        select(func.count()).select_from(ManagementAudit).where(ManagementAudit.user_id == uid)
    )
    assert n_audit == 0
