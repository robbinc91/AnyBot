"""Milestone 4 tests: bot-to-bot delegation (§16.2, §16.4, AC-13.1..AC-13.5)."""

import asyncio
import json
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import BotDelegation, Conversation, ToolApproval
from app.services.approvals import requires_approval
from app.services.delegation import wait_for_all_delegation_tasks
from app.services.providers import set_transport_override
from tests.conftest import create_and_login_user, setup_admin


async def _setup_admin_headers(client: AsyncClient) -> tuple[dict[str, str], str]:
    tok = (await setup_admin(client))["access_token"]
    return {"Authorization": f"Bearer {tok}"}, tok


async def _create_user_headers(
    client: AsyncClient, admin_token: str, username: str
) -> dict[str, str]:
    tok = (
        await create_and_login_user(
            client,
            admin_token,
            email=f"{username}@example.test",
            username=username,
        )
    )["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def _parse_sse(raw: str) -> list[tuple[int | None, str, dict[str, Any]]]:
    events: list[tuple[int | None, str, dict[str, Any]]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip() or block.strip().startswith(":"):
            continue
        ev_id: int | None = None
        ev_type = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("id:"):
                try:
                    ev_id = int(line[3:].strip())
                except ValueError:
                    ev_id = None
            elif line.startswith("event:"):
                ev_type = line[6:].strip()
            elif line.startswith("data:"):
                data_raw += line[5:].strip()
        if ev_type:
            events.append((ev_id, ev_type, json.loads(data_raw) if data_raw else {}))
    return events


def _openai_text_sse(text: str) -> bytes:
    chunks = [
        {"choices": [{"delta": {"content": text}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
    ]
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def _openai_tool_call_sse(call_id: str, name: str, args: dict[str, Any]) -> bytes:
    chunks = [
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": call_id,
                                "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args)},
                            }
                        ]
                    },
                    "finish_reason": None,
                }
            ]
        },
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    ]
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def _make_mock_llm(handler: Callable[[dict[str, Any]], Any]) -> httpx.MockTransport:
    async def _dispatch(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            res = handler(body)
            if asyncio.iscoroutine(res):
                res = await res
            if isinstance(res, httpx.Response):
                return res
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=res,
            )
        return httpx.Response(404, json={"error": "unexpected"})

    return httpx.MockTransport(_dispatch)


async def _setup_provider_and_bots(
    client: AsyncClient,
    *,
    admin_headers: dict[str, str],
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    prov = await client.post(
        "/api/v1/providers",
        headers=admin_headers,
        json={
            "name": "Mock OpenAI",
            "type": "openai",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test-key",
            "scope": "server",
            "default_model": "gpt-4o-mini",
        },
    )
    assert prov.status_code == 201, prov.text
    prov_id = prov.json()["id"]

    alpha = await client.post(
        "/api/v1/bots",
        headers=admin_headers,
        json={
            "name": "Alpha",
            "system_prompt": "You are Alpha.",
            "provider_id": prov_id,
            "model_id": "gpt-4o-mini",
            "enabled_tools": {"delegation": True, "memory": True},
        },
    )
    assert alpha.status_code == 201, alpha.text

    beta = await client.post(
        "/api/v1/bots",
        headers=admin_headers,
        json={
            "name": "Beta",
            "system_prompt": "You are Beta specialist.",
            "provider_id": prov_id,
            "model_id": "gpt-4o-mini",
            "enabled_tools": {"delegation": False, "shell": True},
        },
    )
    assert beta.status_code == 201, beta.text
    return prov_id, alpha.json(), beta.json()


def test_delegation_tools_exempt_from_approve_every():
    assert requires_approval("approve_every", "delegate_to_bot") is False
    assert requires_approval("approve_every", "list_collaborator_bots") is False
    assert requires_approval("safe_reads_auto", "delegate_to_bot") is False


async def test_bot_enabled_tools_merge_validation_and_duplicate(client: AsyncClient):
    admin_headers, admin_tok = await _setup_admin_headers(client)
    other_headers = await _create_user_headers(client, admin_tok, "bob")

    prov_id, alpha, beta = await _setup_provider_and_bots(client, admin_headers=admin_headers)
    other_bot = (
        await client.post(
            "/api/v1/bots",
            headers=other_headers,
            json={
                "name": "Bob Bot",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
            },
        )
    ).json()

    assert beta["enabled_tools"]["delegation"] is False
    assert beta["enabled_tools"]["delegation_allowed_bot_ids"] == []

    bad_self = await client.patch(
        f"/api/v1/bots/{alpha['id']}",
        headers=admin_headers,
        json={"enabled_tools": {"delegation_allowed_bot_ids": [alpha["id"]]}},
    )
    assert bad_self.status_code == 422

    bad_foreign = await client.patch(
        f"/api/v1/bots/{alpha['id']}",
        headers=admin_headers,
        json={"enabled_tools": {"delegation_allowed_bot_ids": [other_bot["id"]]}},
    )
    assert bad_foreign.status_code == 404

    patched = await client.patch(
        f"/api/v1/bots/{alpha['id']}",
        headers=admin_headers,
        json={"enabled_tools": {"delegation_allowed_bot_ids": [beta["id"]]}},
    )
    assert patched.status_code == 200, patched.text
    et = patched.json()["enabled_tools"]
    assert et["delegation"] is True
    assert et["memory"] is True
    assert et["delegation_allowed_bot_ids"] == [beta["id"]]

    dup = await client.post(f"/api/v1/bots/{alpha['id']}/duplicate", headers=admin_headers)
    assert dup.status_code == 201
    dup_et = dup.json()["enabled_tools"]
    assert dup_et["delegation"] is True
    assert dup_et["delegation_allowed_bot_ids"] == [beta["id"]]
    assert dup.json()["id"] not in dup_et["delegation_allowed_bot_ids"]


async def test_sync_delegation_audit_isolation_and_target_prompt(client: AsyncClient):
    admin_headers, admin_tok = await _setup_admin_headers(client)
    other_headers = await _create_user_headers(client, admin_tok, "eve")
    prov_id, alpha, beta = await _setup_provider_and_bots(client, admin_headers=admin_headers)

    eve_bot = (
        await client.post(
            "/api/v1/bots",
            headers=other_headers,
            json={"name": "EveSecret", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()

    seen_beta_system_prompts: list[str] = []
    alpha_step = 0

    def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal alpha_step
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        if "You are Beta specialist." in sys_txt:
            seen_beta_system_prompts.append(sys_txt)
            return _openai_text_sse("Beta computed answer 42.")

        alpha_step += 1
        if alpha_step == 1:
            return _openai_tool_call_sse("call_list", "list_collaborator_bots", {})
        if alpha_step == 2:
            last_tool = json.loads(body["messages"][-1]["content"])
            names = [b["name"] for b in last_tool["bots"]]
            assert "Beta" in names
            assert "Alpha" not in names
            assert "EveSecret" not in names
            return _openai_tool_call_sse(
                "call_del_1",
                "delegate_to_bot",
                {"target_bot": "beta", "task": "Calculate answer", "context": "x=6*7"},
            )
        if alpha_step == 3:
            last_tool = json.loads(body["messages"][-1]["content"])
            assert last_tool["status"] == "completed"
            assert last_tool["reply"] == "Beta computed answer 42."
            return _openai_tool_call_sse(
                "call_del_2",
                "delegate_to_bot",
                {"target_bot": eve_bot["id"], "task": "Leak secret"},
            )
        last_tool = json.loads(body["messages"][-1]["content"])
        assert last_tool["error"] == "delegation_forbidden"
        return _openai_text_sse("Done with Beta; EveSecret denied.")

    set_transport_override(_make_mock_llm(llm_handler))

    conv = (
        await client.post(
            "/api/v1/conversations",
            headers=admin_headers,
            json={"bot_id": alpha["id"], "title": "Delegation Test"},
        )
    ).json()

    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=admin_headers,
        json={"content": "Ask Beta and also test isolation."},
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert seen_beta_system_prompts == ["You are Beta specialist."]

    del_results = [
        data
        for _, ev, data in events
        if ev == "tool_call_result" and data["name"] == "delegate_to_bot"
    ]
    assert len(del_results) == 2
    assert del_results[0]["delegation_id"]
    assert del_results[0]["target_bot_id"] == beta["id"]
    assert del_results[0]["target_bot_name"] == "Beta"
    assert del_results[0]["mode"] == "sync"

    audit = await client.get(
        f"/api/v1/conversations/{conv['id']}/delegations", headers=admin_headers
    )
    assert audit.status_code == 200
    rows = audit.json()
    assert len(rows) == 2
    assert rows[0]["status"] == "completed"
    assert rows[0]["response_text"] == "Beta computed answer 42."
    assert rows[0]["caller_bot_name"] == "Alpha"
    assert rows[0]["target_bot_name"] == "Beta"
    assert rows[1]["status"] == "failed"
    assert rows[1]["error"] == "delegation_forbidden"
    assert rows[1]["target_bot_id"] is None

    eve_audit = await client.get(
        f"/api/v1/conversations/{conv['id']}/delegations", headers=other_headers
    )
    assert eve_audit.status_code == 404

    convs = (await client.get("/api/v1/conversations", headers=admin_headers)).json()
    assert [c["id"] for c in convs] == [conv["id"]]


async def test_delegation_allowlist_self_ambiguous_name_depth_and_cycle(
    client: AsyncClient, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(test_settings, "delegation_max_depth", 2)
    admin_headers, admin_tok = await _setup_admin_headers(client)
    prov_id, alpha, beta = await _setup_provider_and_bots(client, admin_headers=admin_headers)

    await client.patch(
        f"/api/v1/bots/{beta['id']}",
        headers=admin_headers,
        json={"enabled_tools": {"delegation": True}},
    )
    gamma = (
        await client.post(
            "/api/v1/bots",
            headers=admin_headers,
            json={
                "name": "Gamma",
                "system_prompt": "You are Gamma.",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mini",
                "enabled_tools": {"delegation": True},
            },
        )
    ).json()
    twin1 = (
        await client.post(
            "/api/v1/bots",
            headers=admin_headers,
            json={"name": "Twin", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()
    twin2 = (
        await client.post(
            "/api/v1/bots",
            headers=admin_headers,
            json={"name": "Twin", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()

    alpha_calls = 0
    beta_calls = 0
    gamma_calls = 0

    def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal alpha_calls, beta_calls, gamma_calls
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        if "You are Alpha." in sys_txt:
            alpha_calls += 1
            if alpha_calls == 1:
                return _openai_tool_call_sse(
                    "self_1", "delegate_to_bot", {"target_bot": "Alpha", "task": "self"}
                )
            if alpha_calls == 2:
                err = json.loads(body["messages"][-1]["content"])["error"]
                assert err == "delegation_forbidden"
                return _openai_tool_call_sse(
                    "ambig_1", "delegate_to_bot", {"target_bot": "Twin", "task": "hi"}
                )
            if alpha_calls == 3:
                ambig = json.loads(body["messages"][-1]["content"])
                assert ambig["error"] == "ambiguous_bot_name"
                assert {m["id"] for m in ambig["matches"]} == {twin1["id"], twin2["id"]}
                return _openai_tool_call_sse(
                    "chain_1", "delegate_to_bot", {"target_bot": beta["id"], "task": "go"}
                )
            return _openai_text_sse("All guardrails verified.")
        if "You are Beta specialist." in sys_txt:
            beta_calls += 1
            if beta_calls == 1:
                return _openai_tool_call_sse(
                    "cyc_1", "delegate_to_bot", {"target_bot": alpha["id"], "task": "back"}
                )
            if beta_calls == 2:
                err = json.loads(body["messages"][-1]["content"])["error"]
                assert err == "delegation_cycle_detected"
                return _openai_tool_call_sse(
                    "dep_2", "delegate_to_bot", {"target_bot": gamma["id"], "task": "deeper"}
                )
            return _openai_text_sse("Beta done.")
        if "You are Gamma." in sys_txt:
            gamma_calls += 1
            if gamma_calls == 1:
                return _openai_tool_call_sse(
                    "dep_3", "delegate_to_bot", {"target_bot": twin1["id"], "task": "too deep"}
                )
            assert json.loads(body["messages"][-1]["content"])["error"] == "max_depth_exceeded"
            return _openai_text_sse("Gamma hit max depth cleanly.")
        return _openai_text_sse("ok")

    set_transport_override(_make_mock_llm(llm_handler))

    conv = (
        await client.post(
            "/api/v1/conversations",
            headers=admin_headers,
            json={"bot_id": alpha["id"], "title": "Guardrails"},
        )
    ).json()
    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=admin_headers,
        json={"content": "run"},
    )
    assert resp.status_code == 200
    assert "All guardrails verified." in resp.text

    audit = (
        await client.get(f"/api/v1/conversations/{conv['id']}/delegations", headers=admin_headers)
    ).json()
    errors = {r["error"] for r in audit if r["status"] == "failed"}
    assert "delegation_forbidden" in errors
    assert "ambiguous_bot_name" in errors
    assert "delegation_cycle_detected" in errors
    assert "max_depth_exceeded" in errors


async def test_delegation_allowlist_blocks_unlisted_bot(client: AsyncClient):
    admin_headers, admin_tok = await _setup_admin_headers(client)
    prov_id, alpha, beta = await _setup_provider_and_bots(client, admin_headers=admin_headers)
    gamma = (
        await client.post(
            "/api/v1/bots",
            headers=admin_headers,
            json={"name": "Gamma", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()

    await client.patch(
        f"/api/v1/bots/{alpha['id']}",
        headers=admin_headers,
        json={"enabled_tools": {"delegation_allowed_bot_ids": [beta["id"]]}},
    )

    step = 0

    def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal step
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "allow_1", "delegate_to_bot", {"target_bot": gamma["id"], "task": "blocked"}
            )
        assert json.loads(body["messages"][-1]["content"])["error"] == "delegation_forbidden"
        return _openai_text_sse("Blocked by allowlist.")

    set_transport_override(_make_mock_llm(llm_handler))
    conv = (
        await client.post(
            "/api/v1/conversations", headers=admin_headers, json={"bot_id": alpha["id"]}
        )
    ).json()
    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=admin_headers,
        json={"content": "try gamma"},
    )
    assert resp.status_code == 200
    assert "Blocked by allowlist." in resp.text


async def test_sync_delegation_timeout(
    client: AsyncClient, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(test_settings, "delegation_timeout_seconds", 0.12)
    admin_headers, admin_tok = await _setup_admin_headers(client)
    _, alpha, beta = await _setup_provider_and_bots(client, admin_headers=admin_headers)

    step = 0

    async def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal step
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        if "You are Beta specialist." in sys_txt:
            await asyncio.sleep(0.5)
            return _openai_text_sse("too late")
        step += 1
        if step == 1:
            return _openai_tool_call_sse(
                "to_1", "delegate_to_bot", {"target_bot": beta["id"], "task": "slow"}
            )
        assert json.loads(body["messages"][-1]["content"])["status"] == "timed_out"
        return _openai_text_sse("Recovered from timeout.")

    set_transport_override(_make_mock_llm(llm_handler))
    conv = (
        await client.post(
            "/api/v1/conversations", headers=admin_headers, json={"bot_id": alpha["id"]}
        )
    ).json()
    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=admin_headers,
        json={"content": "go"},
    )
    assert resp.status_code == 200
    assert "Recovered from timeout." in resp.text

    audit = (
        await client.get(f"/api/v1/conversations/{conv['id']}/delegations", headers=admin_headers)
    ).json()
    assert audit[0]["status"] == "timed_out"
    assert audit[0]["error"] == "delegation_timed_out"


async def test_sync_delegation_approval_surfaces_and_pauses_timer(
    client: AsyncClient, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(test_settings, "delegation_timeout_seconds", 0.4)
    admin_headers, admin_tok = await _setup_admin_headers(client)
    _, alpha, beta = await _setup_provider_and_bots(client, admin_headers=admin_headers)

    alpha_step = 0
    beta_step = 0

    def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal alpha_step, beta_step
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        if "You are Beta specialist." in sys_txt:
            beta_step += 1
            if beta_step == 1:
                return _openai_tool_call_sse("sh_1", "shell_exec", {"command": "echo hi-from-beta"})
            return _openai_text_sse("Shell ran cleanly.")
        alpha_step += 1
        if alpha_step == 1:
            return _openai_tool_call_sse(
                "d_1", "delegate_to_bot", {"target_bot": beta["id"], "task": "run echo"}
            )
        assert json.loads(body["messages"][-1]["content"])["status"] == "completed"
        return _openai_text_sse("Delegated approval succeeded.")

    set_transport_override(_make_mock_llm(llm_handler))
    conv = (
        await client.post(
            "/api/v1/conversations", headers=admin_headers, json={"bot_id": alpha["id"]}
        )
    ).json()

    async def _approve_after_pause() -> None:
        for _ in range(50):
            r = await client.get("/api/v1/approvals?status=pending", headers=admin_headers)
            rows = r.json()
            if rows:
                assert rows[0]["bot_id"] == beta["id"]
                assert rows[0]["bot_name"] == "Beta"
                await asyncio.sleep(0.55)
                ok = await client.post(
                    f"/api/v1/approvals/{rows[0]['id']}/approve", headers=admin_headers
                )
                assert ok.status_code == 200
                return
            await asyncio.sleep(0.05)
        raise AssertionError("Pending approval never appeared")

    approver = asyncio.create_task(_approve_after_pause())
    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=admin_headers,
        json={"content": "run shell via beta"},
    )
    await approver
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    app_events = [data for _, ev, data in events if ev == "tool_approval_required"]
    assert len(app_events) == 1
    assert app_events[0]["bot_id"] == beta["id"]
    assert app_events[0]["bot_name"] == "Beta"
    assert "Delegated approval succeeded." in resp.text


async def test_stop_cancels_sync_delegation_and_denies_pending_approval(
    client: AsyncClient, db_session: AsyncSession
):
    admin_headers, admin_tok = await _setup_admin_headers(client)
    _, alpha, beta = await _setup_provider_and_bots(client, admin_headers=admin_headers)

    alpha_step = 0

    def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal alpha_step
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        if "You are Beta specialist." in sys_txt:
            return _openai_tool_call_sse("sh_cancel", "shell_exec", {"command": "echo nope"})
        alpha_step += 1
        if alpha_step == 1:
            return _openai_tool_call_sse(
                "d_cancel", "delegate_to_bot", {"target_bot": beta["id"], "task": "run"}
            )
        return _openai_text_sse("stopped")

    set_transport_override(_make_mock_llm(llm_handler))
    conv = (
        await client.post(
            "/api/v1/conversations", headers=admin_headers, json={"bot_id": alpha["id"]}
        )
    ).json()

    async def _stop_when_waiting() -> None:
        for _ in range(50):
            r = await client.get("/api/v1/approvals?status=pending", headers=admin_headers)
            rows = r.json()
            if rows:
                msg_id = rows[0]["message_id"]
                stop = await client.post(
                    f"/api/v1/conversations/{conv['id']}/messages/{msg_id}/stop",
                    headers=admin_headers,
                )
                assert stop.status_code == 200
                return
            await asyncio.sleep(0.05)
        raise AssertionError("Pending approval never appeared")

    stopper = asyncio.create_task(_stop_when_waiting())
    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=admin_headers,
        json={"content": "start"},
    )
    await stopper
    assert resp.status_code == 200

    audit = (
        await client.get(f"/api/v1/conversations/{conv['id']}/delegations", headers=admin_headers)
    ).json()
    assert audit[0]["status"] == "cancelled"

    apps = (
        (
            await db_session.execute(
                select(ToolApproval).where(ToolApproval.conversation_id == uuid.UUID(conv["id"]))
            )
        )
        .scalars()
        .all()
    )
    assert len(apps) == 1
    assert apps[0].status == "denied"


async def test_async_delegation_creates_handoff_chat_and_denies_gated_tools(
    client: AsyncClient, db_session: AsyncSession
):
    admin_headers, admin_tok = await _setup_admin_headers(client)
    _, alpha, beta = await _setup_provider_and_bots(client, admin_headers=admin_headers)

    alpha_step = 0
    beta_step = 0

    def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal alpha_step, beta_step
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        if "You are Beta specialist." in sys_txt:
            beta_step += 1
            if beta_step == 1:
                return _openai_tool_call_sse("sh_async", "shell_exec", {"command": "ls"})
            last_tool = json.loads(body["messages"][-1]["content"])
            assert last_tool["status"] == "denied"
            assert last_tool["reason"] == "approval_required_in_headless_delegation"
            return _openai_text_sse("Headless handoff completed.")
        alpha_step += 1
        if alpha_step == 1:
            return _openai_tool_call_sse(
                "d_async",
                "delegate_to_bot",
                {"target_bot": beta["id"], "task": "background job", "mode": "async"},
            )
        res = json.loads(body["messages"][-1]["content"])
        assert res["status"] == "queued"
        assert res["mode"] == "async"
        return _openai_text_sse("Queued handoff to Beta.")

    set_transport_override(_make_mock_llm(llm_handler))
    conv = (
        await client.post(
            "/api/v1/conversations", headers=admin_headers, json={"bot_id": alpha["id"]}
        )
    ).json()

    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=admin_headers,
        json={"content": "async delegate"},
    )
    assert resp.status_code == 200
    assert "Queued handoff to Beta." in resp.text

    await wait_for_all_delegation_tasks()

    audit = (
        await client.get(f"/api/v1/conversations/{conv['id']}/delegations", headers=admin_headers)
    ).json()
    assert len(audit) == 1
    assert audit[0]["mode"] == "async"
    assert audit[0]["status"] == "completed"
    assert audit[0]["response_text"] == "Headless handoff completed."

    target_conv_id = uuid.UUID(audit[0]["target_conversation_id"])
    target_conv = (
        await db_session.execute(select(Conversation).where(Conversation.id == target_conv_id))
    ).scalar_one()
    assert target_conv.kind == "chat"
    assert target_conv.title == "Handoff from Alpha"

    del_row = (
        await db_session.execute(
            select(BotDelegation).where(BotDelegation.id == uuid.UUID(audit[0]["id"]))
        )
    ).scalar_one()
    assert del_row.status == "completed"
