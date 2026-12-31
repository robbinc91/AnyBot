"""Layer 2 live API & security test suite for AnyBot Milestone 5 (AC-14.1–AC-14.15).

Runs against an isolated full Compose stack (default http://127.0.0.1:18085)
with PostgreSQL 16 (pgvector), Redis 7, Nginx, mock-llm (18995), mock-web (18994),
and mock-mcp (18993).
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from typing import Any

import httpx
import pytest

BASE_URL = os.environ.get("ANYBOT_LIVE_URL", "http://127.0.0.1:18085").rstrip("/")
API = f"{BASE_URL}/api/v1"
MOCK_LLM_HOST = os.environ.get("ANYBOT_MOCK_LLM_URL", "http://127.0.0.1:18995").rstrip("/")
MOCK_LLM_INTERNAL = os.environ.get("ANYBOT_MOCK_LLM_INTERNAL", "http://mock-llm:18999/v1")
MOCK_MCP_INTERNAL = os.environ.get("ANYBOT_MOCK_MCP_INTERNAL", "http://mock-mcp:18997/mcp")

ADMIN_EMAIL = "qa_m5_admin@example.com"
ADMIN_PW = "QaM5Admin!Pass2026"
USERB_EMAIL = "qa_m5_userb@example.com"
USERB_PW = "QaM5UserB!Pass2026"

PROVIDER_SECRET = "sk-secret-provider-KEY-9999"
MCP_SECRET = "mcp-test-TOKEN-7788"

MGMT_TOOL_NAMES = {
    "list_bots",
    "inspect_bot",
    "list_groups",
    "inspect_group",
    "list_workflows",
    "create_bot",
    "update_bot",
    "delete_bot",
    "create_group",
    "update_group",
    "add_group_member",
    "remove_group_member",
    "set_group_leader",
    "create_workflow",
    "update_workflow",
    "delete_workflow",
}


def _parse_sse(raw: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    cur_event = "message"
    cur_data: list[str] = []
    cur_id: str | None = None
    for line in raw.splitlines():
        if line == "":
            if cur_data:
                joined = "\n".join(cur_data)
                try:
                    parsed = json.loads(joined)
                except Exception:
                    parsed = joined
                events.append({"event": cur_event, "id": cur_id, "data": parsed})
            cur_event = "message"
            cur_data = []
            cur_id = None
        elif line.startswith("event:"):
            cur_event = line.split(":", 1)[1].strip()
        elif line.startswith("id:"):
            cur_id = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            cur_data.append(line.split(":", 1)[1].lstrip())
    if cur_data:
        joined = "\n".join(cur_data)
        try:
            parsed = json.loads(joined)
        except Exception:
            parsed = joined
        events.append({"event": cur_event, "id": cur_id, "data": parsed})
    return events


def _stream_post(
    client: httpx.Client,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout: float = 45.0,
) -> tuple[int, list[dict[str, Any]], str]:
    with client.stream("POST", url, headers=headers, json=body, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return resp.status_code, _parse_sse(raw), raw


def _mock_reset() -> None:
    r = httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    assert r.status_code == 200, r.text


def _mock_rule(rule: dict[str, Any]) -> None:
    r = httpx.post(f"{MOCK_LLM_HOST}/_qa/rules", json=rule, timeout=5.0)
    assert r.status_code == 200, r.text


def _mock_requests() -> list[dict[str, Any]]:
    r = httpx.get(f"{MOCK_LLM_HOST}/_qa/requests", timeout=5.0)
    assert r.status_code == 200, r.text
    return r.json()["requests"]


def _wait_for_approval(
    client: httpx.Client,
    headers: dict[str, str],
    conv_id: str,
    timeout: float = 15.0,
) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"{API}/approvals", headers=headers, params={"status": "pending"})
        if r.status_code == 200:
            for item in r.json():
                if item.get("conversation_id") == conv_id and item.get("status") == "pending":
                    return item
        time.sleep(0.15)
    raise AssertionError(f"No pending approval appeared for conversation {conv_id}")


def _tokens_text(events: list[dict[str, Any]]) -> str:
    return "".join(
        str(e["data"].get("delta", e["data"].get("text", "")))
        for e in events
        if e["event"] == "token" and isinstance(e["data"], dict)
    )


@pytest.fixture(scope="session")
def stack() -> dict[str, Any]:
    client = httpx.Client(base_url=BASE_URL, timeout=30.0)
    assert client.get("/api/v1/health").status_code == 200

    # Setup or login admin
    st = client.get("/api/v1/auth/setup-status").json()
    if st.get("needs_setup"):
        r = client.post(
            "/api/v1/auth/setup",
            json={"email": ADMIN_EMAIL, "username": "qam5admin", "password": ADMIN_PW},
        )
        assert r.status_code in (200, 201), r.text
        admin_tok = r.json()["access_token"]
    else:
        r = client.post("/api/v1/auth/login", json={"login": ADMIN_EMAIL, "password": ADMIN_PW})
        assert r.status_code == 200, r.text
        admin_tok = r.json()["access_token"]
    admin_h = {"Authorization": f"Bearer {admin_tok}"}

    # Create or login User B
    cu = client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={"email": USERB_EMAIL, "username": "qam5userb", "password": USERB_PW, "role": "user"},
    )
    assert cu.status_code in (200, 201, 409), cu.text
    lb = client.post("/api/v1/auth/login", json={"login": USERB_EMAIL, "password": USERB_PW})
    assert lb.status_code == 200, lb.text
    userb_h = {"Authorization": f"Bearer {lb.json()['access_token']}"}

    # Create server-wide mock LLM provider with a recognizable secret API key
    provs = client.get("/api/v1/providers", headers=admin_h).json()
    prov = next((p for p in provs if p["name"] == "QA M5 Mock LLM"), None)
    if prov is None:
        pr = client.post(
            "/api/v1/providers",
            headers=admin_h,
            json={
                "name": "QA M5 Mock LLM",
                "type": "openai-compatible",
                "base_url": MOCK_LLM_INTERNAL,
                "api_key": PROVIDER_SECRET,
                "scope": "server",
                "default_model": "gpt-4o-mock",
            },
        )
        assert pr.status_code in (200, 201), pr.text
        prov = pr.json()
    prov_id = prov["id"]

    # Create a mock MCP server with a secret Bearer token
    mcps = client.get("/api/v1/mcp/servers", headers=admin_h).json()
    mcp = next((m for m in mcps if m["name"] == "QA M5 Mock MCP"), None)
    if mcp is None:
        mr = client.post(
            "/api/v1/mcp/servers",
            headers=admin_h,
            json={
                "name": "QA M5 Mock MCP",
                "transport": "streamable-http",
                "url": MOCK_MCP_INTERNAL,
                "headers": {"Authorization": f"Bearer {MCP_SECRET}"},
                "scope": "server",
            },
        )
        assert mr.status_code in (200, 201), mr.text
        mcp = mr.json()
    mcp_id = mcp["id"]

    # Configure admin's default bot to use our mock provider & model
    admin_bots = client.get("/api/v1/bots", headers=admin_h).json()
    admin_def = next(b for b in admin_bots if b["is_default"])
    up = client.patch(
        f"/api/v1/bots/{admin_def['id']}",
        headers=admin_h,
        json={
            "provider_id": prov_id,
            "model_id": "gpt-4o-mock",
            "system_prompt": "SYS_DEFAULT_ADMIN",
            "execution_policy": "safe_reads_auto",
        },
    )
    assert up.status_code == 200, up.text
    admin_def = up.json()

    userb_bots = client.get("/api/v1/bots", headers=userb_h).json()
    userb_def = next(b for b in userb_bots if b["is_default"])
    upb = client.patch(
        f"/api/v1/bots/{userb_def['id']}",
        headers=userb_h,
        json={
            "provider_id": prov_id,
            "model_id": "gpt-4o-mock",
            "system_prompt": "SYS_DEFAULT_USERB",
            "execution_policy": "safe_reads_auto",
        },
    )
    assert upb.status_code == 200, upb.text
    userb_def = upb.json()

    def mk_bot(
        headers: dict[str, str],
        name: str,
        *,
        system_prompt: str = "",
        delegation: bool = False,
        shell: bool = False,
        policy: str = "safe_reads_auto",
    ) -> dict[str, Any]:
        r = client.post(
            "/api/v1/bots",
            headers=headers,
            json={
                "name": name,
                "description": f"QA bot {name}",
                "system_prompt": system_prompt or f"SYS_{name}",
                "provider_id": prov_id,
                "model_id": "gpt-4o-mock",
                "execution_policy": policy,
                "enabled_tools": {
                    "shell": shell,
                    "files": True,
                    "memory": True,
                    "delegation": delegation,
                },
            },
        )
        assert r.status_code in (200, 201), r.text
        return r.json()

    return {
        "client": client,
        "admin_h": admin_h,
        "userb_h": userb_h,
        "prov_id": prov_id,
        "mcp_id": mcp_id,
        "admin_def": admin_def,
        "userb_def": userb_def,
        "mk_bot": mk_bot,
    }


def test_01_default_bot_protections_and_duplication(stack: dict[str, Any]) -> None:
    """AC-14.1, §17.6 #1: exactly one default bot, undeletable (409), duplicate is ordinary, is_default ignored."""
    c, ah, bh = stack["client"], stack["admin_h"], stack["userb_h"]
    admin_def = stack["admin_def"]
    userb_def = stack["userb_def"]

    # Each user has exactly one default bot
    a_bots = c.get("/api/v1/bots", headers=ah).json()
    b_bots = c.get("/api/v1/bots", headers=bh).json()
    assert sum(1 for b in a_bots if b["is_default"]) == 1
    assert sum(1 for b in b_bots if b["is_default"]) == 1

    # Deleting default bot returns 409 default_bot_undeletable
    del_r = c.delete(f"/api/v1/bots/{admin_def['id']}", headers=ah)
    assert del_r.status_code == 409, del_r.text
    assert "default_bot_undeletable" in del_r.text

    # Duplicating default bot produces an ordinary bot (is_default=False)
    dup_r = c.post(f"/api/v1/bots/{admin_def['id']}/duplicate", headers=ah)
    assert dup_r.status_code in (200, 201), dup_r.text
    dup = dup_r.json()
    assert dup["is_default"] is False
    assert dup["id"] != admin_def["id"]

    # POST/PATCH with is_default is ignored (§17.6 #1)
    cr = c.post(
        "/api/v1/bots",
        headers=ah,
        json={
            "name": "TryDefaultCreate",
            "provider_id": stack["prov_id"],
            "model_id": "gpt-4o-mock",
            "is_default": True,
        },
    )
    assert cr.status_code in (200, 201), cr.text
    created = cr.json()
    assert created["is_default"] is False

    pr1 = c.patch(f"/api/v1/bots/{created['id']}", headers=ah, json={"is_default": True})
    assert pr1.status_code == 200 and pr1.json()["is_default"] is False

    pr2 = c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"is_default": False})
    assert pr2.status_code == 200 and pr2.json()["is_default"] is True

    # Cleanup ordinary bots
    assert c.delete(f"/api/v1/bots/{dup['id']}", headers=ah).status_code == 204
    assert c.delete(f"/api/v1/bots/{created['id']}", headers=ah).status_code == 204
    assert userb_def["is_default"] is True


def test_02_oversight_read_tools_truncation_and_secret_redaction(stack: dict[str, Any]) -> None:
    """AC-14.2, AC-14.5, §17.6 #16: default bot oversight tools, 20-msg/1000-char cap, zero secret leakage."""
    _mock_reset()
    c, ah, bh, mk = stack["client"], stack["admin_h"], stack["userb_h"], stack["mk_bot"]
    admin_def = stack["admin_def"]

    # Create an ordinary bot for Admin with >20 messages and a >1000-char message, plus a secret bot for User B
    obs_bot = mk(ah, "ObservedBot", system_prompt="SYS_OBSERVED")
    userb_bot = mk(bh, "UserBSecretBot", system_prompt="SYS_USERB_SECRET")

    # Seed 22 messages in obs_bot's conversation, including a 1500-char message
    obs_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": obs_bot["id"]}).json()
    _mock_rule({"system_match": "SYS_OBSERVED", "steps": [{"text": "SHORT_OK"}]})
    long_msg = "L" * 1500
    for i in range(11):
        txt = long_msg if i == 10 else f"msg-{i}"
        st, _, _ = _stream_post(c, f"{API}/conversations/{obs_conv['id']}/messages", ah, {"content": txt})
        assert st == 200

    # Ordinary bot must NOT be offered any management tools
    _mock_reset()
    _mock_rule({"system_match": "SYS_OBSERVED", "match": "CHECK_TOOLS", "steps": [{"text": "TOOLS={{TOOLS}}"}]})
    st, evs, _ = _stream_post(c, f"{API}/conversations/{obs_conv['id']}/messages", ah, {"content": "CHECK_TOOLS"})
    assert st == 200
    offered_ord = set(json.loads(_tokens_text(evs).split("TOOLS=", 1)[1]))
    assert offered_ord.isdisjoint(MGMT_TOOL_NAMES), f"Ordinary bot got mgmt tools: {offered_ord & MGMT_TOOL_NAMES}"

    # Even if ordinary bot forces a management tool call, server rejects it
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_OBSERVED",
        "match": "FORCE_MGMT",
        "steps": [
            {"tool_calls": [{"id": "fm1", "name": "list_bots", "arguments": {}}]},
            {"text": "FORCED={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{obs_conv['id']}/messages", ah, {"content": "FORCE_MGMT"})
    assert st == 200
    forced_txt = _tokens_text(evs)
    assert "UserBSecretBot" not in forced_txt
    assert "ObservedBot" not in forced_txt or "error" in forced_txt.lower() or "not" in forced_txt.lower()

    # Default bot gets all 16 management tools, read tools need no approval, no secrets leak, <=20 msgs & <=1000 chars
    _mock_reset()
    def_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": admin_def["id"]}).json()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "RUN_OVERSIGHT",
        "steps": [
            {
                "tool_calls": [
                    {"id": "ov1", "name": "list_bots", "arguments": {}},
                    {"id": "ov2", "name": "inspect_bot", "arguments": {"bot": obs_bot["id"], "include": ["config", "memories", "conversations", "routines", "delegations", "groups"]}},
                    {"id": "ov3", "name": "inspect_bot", "arguments": {"bot": userb_bot["id"]}},
                    {"id": "ov4", "name": "list_groups", "arguments": {}},
                    {"id": "ov5", "name": "list_workflows", "arguments": {}},
                ]
            },
            {"text": "TOOLS={{TOOLS}} ||| RESULTS={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, raw_sse = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "RUN_OVERSIGHT"})
    assert st == 200
    assert PROVIDER_SECRET not in raw_sse
    assert MCP_SECRET not in raw_sse
    assert "UserBSecretBot" not in raw_sse

    txt = _tokens_text(evs)
    tools_part, results_part = txt.split(" ||| RESULTS=", 1)
    offered_def = set(json.loads(tools_part.split("TOOLS=", 1)[1]))
    assert MGMT_TOOL_NAMES.issubset(offered_def), f"Missing mgmt tools: {MGMT_TOOL_NAMES - offered_def}"

    tool_results = json.loads(results_part)
    assert len(tool_results) == 5
    # Verify list_bots saw ObservedBot and NOT UserBSecretBot
    list_res = json.loads(tool_results[0]["content"])
    bot_names = {b["name"] for b in (list_res.get("bots") if isinstance(list_res, dict) else list_res)}
    assert "ObservedBot" in bot_names and "UserBSecretBot" not in bot_names

    # Verify inspect_bot on ObservedBot capped messages at <=20 and truncated 1500-char msg to <=1000 chars
    insp_res = json.loads(tool_results[1]["content"])
    recent_msgs = insp_res.get("recent_messages") or []
    if not recent_msgs and isinstance(insp_res.get("conversations"), list):
        for cv in insp_res["conversations"]:
            recent_msgs.extend(cv.get("messages") or [])
    assert 0 < len(recent_msgs) <= 20, f"Expected 1..20 messages, got {len(recent_msgs)}"
    for m in recent_msgs:
        content = m.get("content") or ""
        assert len(content) <= 1005, f"Message not truncated to ~1000 chars: len={len(content)}"

    # Verify inspect_bot on User B's bot returned error/not_found
    cross_res = tool_results[2]["content"]
    assert "not_found" in cross_res.lower() or "not found" in cross_res.lower() or "error" in cross_res.lower(), cross_res

    # Verify injected system prompt has roster and zero secrets
    reqs = _mock_requests()
    assert reqs, "No mock LLM requests recorded"
    sys_prompt = reqs[-1]["body"]["messages"][0]["content"]
    assert PROVIDER_SECRET not in sys_prompt and MCP_SECRET not in sys_prompt
    assert "ObservedBot" in sys_prompt and "UserBSecretBot" not in sys_prompt


def test_03_privilege_enforcement_in_delegation(stack: dict[str, Any]) -> None:
    """AC-14.5: default bot does NOT receive management tools during a delegated run."""
    _mock_reset()
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    admin_def = stack["admin_def"]
    caller = mk(ah, "DelCallerM5", system_prompt="SYS_DEL_CALLER_M5", delegation=True)

    conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": caller["id"]}).json()
    _mock_rule({
        "system_match": "SYS_DEL_CALLER_M5",
        "match": "CALL_DEFAULT",
        "steps": [
            {"tool_calls": [{"id": "d1", "name": "delegate_to_bot", "arguments": {"target_bot": admin_def["id"], "task": "REPORT_YOUR_TOOLS"}}]},
            {"text": "DELEGATED={{TOOL_RESULTS}}"},
        ],
    })
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "REPORT_YOUR_TOOLS",
        "steps": [{"text": "DEL_TOOLS={{TOOLS}}"}],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{conv['id']}/messages", ah, {"content": "CALL_DEFAULT"})
    assert st == 200
    txt = _tokens_text(evs)
    assert "DEL_TOOLS=" in txt, txt
    # Check recorded mock LLM request for default bot during delegation
    reqs = _mock_requests()
    def_reqs = [r for r in reqs if "SYS_DEFAULT_ADMIN" in r.get("system_preview", "")]
    assert def_reqs, "Default bot was never called"
    offered_in_del = set(def_reqs[-1]["tools"])
    assert offered_in_del.isdisjoint(MGMT_TOOL_NAMES), f"Default bot had mgmt tools in delegation: {offered_in_del & MGMT_TOOL_NAMES}"


def test_04_approvals_prevalidation_revalidation_stop_and_audit(stack: dict[str, Any]) -> None:
    """AC-14.3, AC-14.4, AC-14.7, §17.6 #2, #3, #7, #8, #9, #10."""
    _mock_reset()
    c, ah, bh, mk = stack["client"], stack["admin_h"], stack["userb_h"], stack["mk_bot"]
    admin_def = stack["admin_def"]
    mcp_id = stack["mcp_id"]

    # Ensure default bot is safe_reads_auto
    c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "safe_reads_auto"})
    def_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": admin_def["id"]}).json()

    # A) Pre-validation BEFORE approval (§17.6 #2): delete_bot / update_bot on default bot fails immediately with NO approval card
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "SELF_ATTACK",
        "steps": [
            {
                "tool_calls": [
                    {"id": "sa1", "name": "delete_bot", "arguments": {"bot": admin_def["id"]}},
                    {"id": "sa2", "name": "update_bot", "arguments": {"bot": admin_def["id"], "name": "Hacked"}},
                ]
            },
            {"text": "SELF_RES={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "SELF_ATTACK"})
    assert st == 200
    assert not any(e["event"] == "tool_approval_required" for e in evs), "Pre-validation should NOT request approval"
    assert "default" in _tokens_text(evs).lower()

    # B) Under safe_reads_auto: create_bot waits for approval; Approve creates bot, emits workspace_changed, writes audit
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "CREATE_APPROVE",
        "steps": [
            {"tool_calls": [{"id": "cb1", "name": "create_bot", "arguments": {"name": "MgmtCreated1", "system_prompt": "SYS_MC1"}}]},
            {"text": "CREATED={{TOOL_RESULTS}}"},
        ],
    })
    box: dict[str, Any] = {}
    def run_create() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box["res"] = _stream_post(sc, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "CREATE_APPROVE"})
    t = threading.Thread(target=run_create)
    t.start()
    app = _wait_for_approval(c, ah, def_conv["id"])
    assert c.post(f"{API}/approvals/{app['id']}/approve", headers=ah).status_code == 200
    t.join(timeout=30.0)
    st, evs, _ = box["res"]
    assert st == 200
    ws_evs = [e["data"] for e in evs if e["event"] == "workspace_changed"]
    assert any(w.get("entity") == "bot" and w.get("action") == "created" for w in ws_evs), ws_evs
    bots = c.get("/api/v1/bots", headers=ah).json()
    mc1 = next(b for b in bots if b["name"] == "MgmtCreated1")
    # Inherited default bot's provider & model
    assert mc1["provider_id"] == stack["prov_id"] and mc1["model_id"] == "gpt-4o-mock"

    # Verify audit recorded the create_bot and limit validation (§17.6 #9)
    audit = c.get("/api/v1/management-audit", headers=ah).json()
    assert any(a["action"] == "create_bot" and a["target_id"] == mc1["id"] for a in audit), audit
    assert c.get("/api/v1/management-audit?limit=0", headers=ah).status_code == 422
    assert c.get("/api/v1/management-audit?limit=201", headers=ah).status_code == 422
    assert c.get("/api/v1/management-audit?limit=1", headers=ah).status_code == 200
    # User B cannot see Admin's audit rows
    audit_b = c.get("/api/v1/management-audit", headers=bh).json()
    assert all(a["target_id"] != mc1["id"] for a in audit_b)

    # C) Deny create_bot writes NO audit row (§17.6 #7)
    _mock_reset()
    audit_before_deny = len(c.get("/api/v1/management-audit?limit=200", headers=ah).json())
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "CREATE_DENY",
        "steps": [
            {"tool_calls": [{"id": "cb2", "name": "create_bot", "arguments": {"name": "ShouldNotExist", "system_prompt": "SYS_NO"}}]},
            {"text": "DENIED={{TOOL_RESULTS}}"},
        ],
    })
    box2: dict[str, Any] = {}
    def run_deny() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box2["res"] = _stream_post(sc, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "CREATE_DENY"})
    t2 = threading.Thread(target=run_deny)
    t2.start()
    app2 = _wait_for_approval(c, ah, def_conv["id"])
    assert c.post(f"{API}/approvals/{app2['id']}/deny", headers=ah).status_code == 200
    t2.join(timeout=30.0)
    assert not any(b["name"] == "ShouldNotExist" for b in c.get("/api/v1/bots", headers=ah).json())
    assert len(c.get("/api/v1/management-audit?limit=200", headers=ah).json()) == audit_before_deny

    # D) Stop while management approval is pending cancels approval and changes nothing (§17.6 #10)
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "CREATE_STOP",
        "steps": [
            {"tool_calls": [{"id": "cb3", "name": "create_bot", "arguments": {"name": "StoppedBot", "system_prompt": "SYS_STOP"}}]},
            {"text": "AFTER_STOP={{TOOL_RESULTS}}"},
        ],
    })
    box3: dict[str, Any] = {}
    def run_stop() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box3["res"] = _stream_post(sc, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "CREATE_STOP"})
    t3 = threading.Thread(target=run_stop)
    t3.start()
    app3 = _wait_for_approval(c, ah, def_conv["id"])
    msgs = c.get(f"/api/v1/conversations/{def_conv['id']}/messages", headers=ah).json()
    active_msg = next(m for m in reversed(msgs) if m["role"] == "assistant")
    sr = c.post(f"{API}/conversations/{def_conv['id']}/messages/{active_msg['id']}/stop", headers=ah)
    assert sr.status_code == 200, sr.text
    t3.join(timeout=20.0)
    assert not any(b["name"] == "StoppedBot" for b in c.get("/api/v1/bots", headers=ah).json())
    # Approval is no longer pending
    pending_after = [a for a in c.get(f"{API}/approvals", headers=ah, params={"status": "pending"}).json() if a["id"] == app3["id"]]
    assert not pending_after, pending_after

    # E) Under auto_all: ordinary update_bot runs auto; shell, auto_all, attaching MCP, delete_bot ALWAYS require approval (§17.6 #8)
    c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "auto_all"})
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "AUTO_UPDATE",
        "steps": [
            {"tool_calls": [{"id": "u1", "name": "update_bot", "arguments": {"bot": mc1["id"], "description": "Updated auto"}}]},
            {"text": "AUTO_OK={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "AUTO_UPDATE"})
    assert st == 200 and not any(e["event"] == "tool_approval_required" for e in evs)

    # Attaching MCP server under auto_all MUST require approval
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "ATTACH_MCP",
        "steps": [
            {"tool_calls": [{"id": "u2", "name": "update_bot", "arguments": {"bot": mc1["id"], "enabled_tools": {"mcp_server_ids": [mcp_id]}}}]},
            {"text": "MCP_OK={{TOOL_RESULTS}}"},
        ],
    })
    box4: dict[str, Any] = {}
    def run_mcp() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box4["res"] = _stream_post(sc, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "ATTACH_MCP"})
    t4 = threading.Thread(target=run_mcp)
    t4.start()
    app4 = _wait_for_approval(c, ah, def_conv["id"])
    assert c.post(f"{API}/approvals/{app4['id']}/approve", headers=ah).status_code == 200
    t4.join(timeout=30.0)
    assert box4["res"][0] == 200

    # Removing MCP server under auto_all runs AUTOMATICALLY (§17.6 #8)
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "DETACH_MCP",
        "steps": [
            {"tool_calls": [{"id": "u3", "name": "update_bot", "arguments": {"bot": mc1["id"], "enabled_tools": {"mcp_server_ids": []}}}]},
            {"text": "DETACH_OK={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "DETACH_MCP"})
    assert st == 200 and not any(e["event"] == "tool_approval_required" for e in evs)

    # Granting shell=true under auto_all MUST require approval
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "GRANT_SHELL",
        "steps": [
            {"tool_calls": [{"id": "u4", "name": "update_bot", "arguments": {"bot": mc1["id"], "enabled_tools": {"shell": True}}}]},
            {"text": "SHELL_OK={{TOOL_RESULTS}}"},
        ],
    })
    box5: dict[str, Any] = {}
    def run_sh() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box5["res"] = _stream_post(sc, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "GRANT_SHELL"})
    t5 = threading.Thread(target=run_sh)
    t5.start()
    app5 = _wait_for_approval(c, ah, def_conv["id"])
    assert c.post(f"{API}/approvals/{app5['id']}/deny", headers=ah).status_code == 200
    t5.join(timeout=30.0)

    # F) Re-validation at execution (§17.6 #2): delete target via REST while delete_bot approval is pending
    temp_bot = mk(ah, "RaceDeleteBot")
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "RACE_DELETE",
        "steps": [
            {"tool_calls": [{"id": "rd1", "name": "delete_bot", "arguments": {"bot": temp_bot["id"]}}]},
            {"text": "RACE_RES={{TOOL_RESULTS}}"},
        ],
    })
    box6: dict[str, Any] = {}
    def run_race() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box6["res"] = _stream_post(sc, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "RACE_DELETE"})
    t6 = threading.Thread(target=run_race)
    t6.start()
    app6 = _wait_for_approval(c, ah, def_conv["id"])
    # Delete via REST before approving!
    assert c.delete(f"/api/v1/bots/{temp_bot['id']}", headers=ah).status_code == 204
    assert c.post(f"{API}/approvals/{app6['id']}/approve", headers=ah).status_code == 200
    t6.join(timeout=30.0)
    st6, evs6, _ = box6["res"]
    assert st6 == 200
    assert "not_found" in _tokens_text(evs6).lower() or "not found" in _tokens_text(evs6).lower()

    # G) delete_bot tool archives target bot's conversations (§17.6 #3)
    mc1_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": mc1["id"]}).json()
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "DELETE_MC1",
        "steps": [
            {"tool_calls": [{"id": "dm1", "name": "delete_bot", "arguments": {"bot": mc1["id"]}}]},
            {"text": "DEL_MC1={{TOOL_RESULTS}}"},
        ],
    })
    box7: dict[str, Any] = {}
    def run_del_mc1() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box7["res"] = _stream_post(sc, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "DELETE_MC1"})
    t7 = threading.Thread(target=run_del_mc1)
    t7.start()
    app7 = _wait_for_approval(c, ah, def_conv["id"])
    assert c.post(f"{API}/approvals/{app7['id']}/approve", headers=ah).status_code == 200
    t7.join(timeout=30.0)
    assert box7["res"][0] == 200
    # Conversation is archived (still accessible, is_archived=True)
    conv_after = c.get(f"/api/v1/conversations/{mc1_conv['id']}", headers=ah)
    assert conv_after.status_code == 200 and conv_after.json().get("is_archived") is True, conv_after.text

    # H) Ambiguous name resolution
    dup1 = mk(ah, "DupBotM5")
    dup2 = mk(ah, "dupbotm5")
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "AMBIG_CHECK",
        "steps": [
            {"tool_calls": [{"id": "am1", "name": "inspect_bot", "arguments": {"bot": "DupBotM5"}}]},
            {"text": "AMBIG={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "AMBIG_CHECK"})
    assert st == 200 and "ambiguous_name" in _tokens_text(evs), _tokens_text(evs)
    c.delete(f"/api/v1/bots/{dup1['id']}", headers=ah)
    c.delete(f"/api/v1/bots/{dup2['id']}", headers=ah)


def test_05_create_bot_per_run_cap_shared_counter(stack: dict[str, Any]) -> None:
    """AC-14.4, §17.6 #2, #4, #13: DEFAULT_BOT_MAX_CREATES_PER_RUN=5 enforced across turns of one message."""
    _mock_reset()
    c, ah = stack["client"], stack["admin_h"]
    admin_def = stack["admin_def"]
    c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "auto_all"})
    def_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": admin_def["id"]}).json()

    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "CREATE_SIX",
        "steps": [
            {"tool_calls": [{"id": f"c{i}", "name": "create_bot", "arguments": {"name": f"CapBot{i}", "system_prompt": f"SYS_CAP{i}"}} for i in range(1, 5)]},
            {"tool_calls": [{"id": "c5", "name": "create_bot", "arguments": {"name": "CapBot5", "system_prompt": "SYS_CAP5"}}, {"id": "c6", "name": "create_bot", "arguments": {"name": "CapBot6", "system_prompt": "SYS_CAP6"}}]},
            {"text": "CAP_RES={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "CREATE_SIX"})
    assert st == 200
    txt = _tokens_text(evs)
    bots = {b["name"]: b["id"] for b in c.get("/api/v1/bots", headers=ah).json()}
    for i in range(1, 6):
        assert f"CapBot{i}" in bots, f"CapBot{i} should have been created"
    assert "CapBot6" not in bots, "CapBot6 exceeded DEFAULT_BOT_MAX_CREATES_PER_RUN=5!"
    assert "max_creates_per_run_exceeded" in txt, txt

    # Cleanup
    for i in range(1, 6):
        c.delete(f"/api/v1/bots/{bots[f'CapBot{i}']}", headers=ah)


def test_06_group_and_workflow_tools_plus_rest_contract(stack: dict[str, Any]) -> None:
    """AC-14.6, AC-14.8, §17.6 #5, #6, #15, #19."""
    _mock_reset()
    c, ah, bh, mk = stack["client"], stack["admin_h"], stack["userb_h"], stack["mk_bot"]
    admin_def = stack["admin_def"]
    c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "auto_all"})
    def_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": admin_def["id"]}).json()

    sq = f"Alpha Squad {uuid.uuid4().hex[:6]}"
    m1 = mk(ah, "TeamBot1")
    m2 = mk(ah, "TeamBot2")
    m3 = mk(ah, "TeamBot3")

    # create_group with only 1 member fails pre-validation (§17.6 #6)
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "BAD_GROUP_ONE",
        "steps": [
            {"tool_calls": [{"id": "bg1", "name": "create_group", "arguments": {"title": "TooSmall", "members": [m1["id"]]}}]},
            {"text": "BAD_GRP={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "BAD_GROUP_ONE"})
    assert st == 200 and ("2" in _tokens_text(evs) or "error" in _tokens_text(evs).lower())

    # Default bot creates group, updates it, adds member, sets leader, creates workflow
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "BUILD_TEAM",
        "steps": [
            {"tool_calls": [{"id": "g1", "name": "create_group", "arguments": {"title": sq, "members": [m1["id"], m2["id"]], "leader": m2["id"], "instructions": "Work smart"}}]},
            {"tool_calls": [
                {"id": "g2", "name": "update_group", "arguments": {"group": sq, "title": f"{sq} v2"}},
                {"id": "g3", "name": "add_group_member", "arguments": {"group": f"{sq} v2", "bot": m3["id"]}},
                {"id": "g4", "name": "set_group_leader", "arguments": {"group": f"{sq} v2", "bot": m1["id"]}},
                {"id": "g5", "name": "create_workflow", "arguments": {
                    "group": f"{sq} v2",
                    "name": "Ship Flow",
                    "description": "Default shipping flow",
                    "rules": "Be concise",
                    "is_default": True,
                    "steps": [{"title": "Build", "bot_ids": [m2["id"]], "instructions": "Implement", "mode": "sequential"}],
                }},
            ]},
            {"text": "BUILT={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "BUILD_TEAM"})
    assert st == 200
    ws_evs = [e["data"] for e in evs if e["event"] == "workspace_changed"]
    assert any(w.get("entity") == "room" and w.get("action") == "created" for w in ws_evs), ws_evs
    assert any(w.get("entity") == "workflow" and w.get("action") == "created" for w in ws_evs), ws_evs

    rooms = c.get("/api/v1/rooms", headers=ah).json()
    squad = next(r for r in rooms if r["title"] == f"{sq} v2")
    assert squad["routing_mode"] == "leader"
    assert squad["leader_bot_id"] == m1["id"] and squad["coordinator_bot_id"] == m1["id"]
    wfs = c.get(f"/api/v1/rooms/{squad['id']}/workflows", headers=ah).json()
    assert len(wfs) == 1 and wfs[0]["name"] == "Ship Flow" and wfs[0]["is_default"] is True
    wf_id = wfs[0]["id"]

    # REST workflow CRUD: optional client UUID, defaults to "", switching is_default clears old, 422 non-member, 404 cross-user, NO audit row (§17.6 #15, #19)
    audit_before_rest = len(c.get("/api/v1/management-audit?limit=200", headers=ah).json())
    client_step_uuid = str(uuid.uuid4())
    r_wf2 = c.post(
        f"/api/v1/rooms/{squad['id']}/workflows",
        headers=ah,
        json={
            "name": "REST Flow",
            "is_default": True,
            "steps": [{"id": client_step_uuid, "title": "Review", "bot_ids": [m3["id"]], "mode": "sequential"}],
        },
    )
    assert r_wf2.status_code == 201, r_wf2.text
    wf2 = r_wf2.json()
    assert wf2["steps"][0]["id"] == client_step_uuid
    assert wf2["description"] == "" and wf2["rules"] == "" and wf2["steps"][0]["instructions"] == ""
    # Previous default cleared
    assert c.get(f"/api/v1/workflows/{wf_id}", headers=ah).json()["is_default"] is False
    # Cross-user isolation -> 404
    assert c.get(f"/api/v1/workflows/{wf2['id']}", headers=bh).status_code == 404
    assert c.get(f"/api/v1/rooms/{squad['id']}/workflows", headers=bh).status_code == 404
    # Non-member bot in step -> 422
    outsider = mk(ah, "OutsiderBot")
    assert c.post(
        f"/api/v1/rooms/{squad['id']}/workflows",
        headers=ah,
        json={"name": "BadMember", "steps": [{"title": "S", "bot_ids": [outsider["id"]], "mode": "sequential"}]},
    ).status_code == 422
    # Delete REST workflow -> 204
    assert c.delete(f"/api/v1/workflows/{wf2['id']}", headers=ah).status_code == 204
    # No management_audit rows created by REST (§17.6 #15)
    assert len(c.get("/api/v1/management-audit?limit=200", headers=ah).json()) == audit_before_rest

    # delete_workflow tool ALWAYS requires approval even under auto_all (AC-14.7)
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "DEL_WF_TOOL",
        "steps": [
            {"tool_calls": [{"id": "dw1", "name": "delete_workflow", "arguments": {"workflow": wf_id}}]},
            {"text": "DEL_WF={{TOOL_RESULTS}}"},
        ],
    })
    box: dict[str, Any] = {}
    def run_dw() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box["res"] = _stream_post(sc, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "DEL_WF_TOOL"})
    t = threading.Thread(target=run_dw)
    t.start()
    app = _wait_for_approval(c, ah, def_conv["id"])
    assert c.post(f"{API}/approvals/{app['id']}/approve", headers=ah).status_code == 200
    t.join(timeout=30.0)
    assert c.get(f"/api/v1/workflows/{wf_id}", headers=ah).status_code == 404


def test_07_leader_routing_workflows_parallel_removed_bot_and_mgmt_scope(stack: dict[str, Any]) -> None:
    """AC-14.9, AC-14.11, AC-14.12, AC-14.13, §17.6 #14, #17, #18."""
    _mock_reset()
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    admin_def = stack["admin_def"]
    w1 = mk(ah, "WorkerOne", system_prompt="SYS_W1")
    w2 = mk(ah, "WorkerTwo", system_prompt="SYS_W2")
    w3 = mk(ah, "WorkerThree", system_prompt="SYS_W3")

    # Create room led by default bot so we also verify §17.6 #14 (mgmt tools only in leader_plan, not final_answer)
    room = c.post(
        "/api/v1/rooms",
        headers=ah,
        json={
            "title": "Workflow Arena",
            "bot_ids": [admin_def["id"], w1["id"], w2["id"], w3["id"]],
            "leader_bot_id": admin_def["id"],
            "workflow_max_turns": 10,
        },
    ).json()
    rid = room["id"]
    assert room["routing_mode"] == "leader" and room["leader_bot_id"] == admin_def["id"]

    # A) Direct answer (no workflow) -> team_role_update emitted AFTER message_end (§17.6 #18)
    _mock_rule({"system_match": "SYS_DEFAULT_ADMIN", "match": "DIRECT_Q", "steps": [{"text": "DIRECT_LEADER_ANSWER"}]})
    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "DIRECT_Q"})
    assert st == 200
    ev_names = [e["event"] for e in evs]
    assert "team_role_update" in ev_names, ev_names
    last_msg_end_idx = max(i for i, e in enumerate(evs) if e["event"] == "message_end")
    tru_idx = max(i for i, e in enumerate(evs) if e["event"] == "team_role_update")
    assert tru_idx > last_msg_end_idx, f"team_role_update ({tru_idx}) must come after message_end ({last_msg_end_idx})"
    assert evs[tru_idx]["data"]["team_role"] == "final_answer"

    # B) @mention still routes to leader, leader assigns mentioned member, writes final_answer (AC-14.12)
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "has_tool": "assign_to_member",
        "match": "@WorkerOne",
        "steps": [
            {"tool_calls": [{"id": "as1", "name": "assign_to_member", "arguments": {"bot": w1["id"], "task": "Handle mention"}}]},
            {"text": "PLAN_ASSIGNED"},
        ],
    })
    _mock_rule({"system_match": "SYS_W1", "steps": [{"text": "W1_HANDLED_MENTION"}]})
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "not_has_tool": "assign_to_member",
        "steps": [{"text": "FINAL_MENTION_ANSWER"}],
    })
    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "@WorkerOne please help"})
    assert st == 200
    turn_starts = [e["data"] for e in evs if e["event"] == "turn_start"]
    assert turn_starts[0]["bot_name"] == admin_def["name"] and turn_starts[0]["turn_index"] == 1
    assert turn_starts[1]["bot_name"] == "WorkerOne" and turn_starts[1]["team_role"] == "member"
    assert turn_starts[-1]["bot_name"] == admin_def["name"] and turn_starts[-1]["team_role"] == "final_answer"

    # C) Default workflow: step 0 sequential (w1), step 1 parallel (w2, w3), step 2 removed bot -> skipped notice
    wf = c.post(
        f"/api/v1/rooms/{rid}/workflows",
        headers=ah,
        json={
            "name": "Full Pipeline",
            "description": "Seq then parallel",
            "rules": "Share outputs",
            "is_default": True,
            "steps": [
                {"title": "Draft", "bot_ids": [w1["id"]], "instructions": "Draft it", "mode": "sequential"},
                {"title": "Review", "bot_ids": [w2["id"], w3["id"]], "instructions": "Review in parallel", "mode": "parallel"},
            ],
        },
    ).json()

    _mock_reset()
    # Leader plan doesn't call skip_workflow -> default workflow auto-runs!
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "has_tool": "run_workflow",
        "steps": [{"text": "PLAN_AUTO_WF TOOLS={{TOOLS}}"}],
    })
    _mock_rule({"system_match": "SYS_W1", "steps": [{"text": "W1_DRAFT_OUT"}]})
    _mock_rule({"system_match": "SYS_W2", "steps": [{"text": "W2_REV_OUT"}]})
    _mock_rule({"system_match": "SYS_W3", "steps": [{"text": "W3_REV_OUT"}]})
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "not_has_tool": "run_workflow",
        "steps": [{"text": "FINAL_WF_ANSWER TOOLS={{TOOLS}}"}],
    })

    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "Run full pipeline"})
    assert st == 200
    wf_starts = [e["data"] for e in evs if e["event"] == "workflow_start"]
    step_starts = [e["data"] for e in evs if e["event"] == "workflow_step_start"]
    step_ends = [e["data"] for e in evs if e["event"] == "workflow_step_end"]
    assert len(wf_starts) == 1 and wf_starts[0]["workflow_id"] == wf["id"] and wf_starts[0]["total_steps"] == 2
    assert [s["step_index"] for s in step_starts] == [0, 1], step_starts  # 0-based!
    assert [s["status"] for s in step_ends] == ["completed", "completed"], step_ends

    # Verify §17.6 #14: default bot had mgmt tools in leader_plan, NOT in final_answer
    reqs = _mock_requests()
    def_plan_req = next(r for r in reqs if "SYS_DEFAULT_ADMIN" in r["system_preview"] and "run_workflow" in r["tools"])
    def_final_req = next(r for r in reqs if "SYS_DEFAULT_ADMIN" in r["system_preview"] and "run_workflow" not in r["tools"])
    assert "create_bot" in def_plan_req["tools"]
    assert set(def_final_req["tools"]).isdisjoint(MGMT_TOOL_NAMES), def_final_req["tools"]

    # D) Removed bot in workflow step produces visible notice (AC-14.9)
    assert c.delete(f"/api/v1/rooms/{rid}/participants/{w3['id']}", headers=ah).status_code == 200
    _mock_reset()
    _mock_rule({"system_match": "SYS_DEFAULT_ADMIN", "has_tool": "run_workflow", "steps": [{"text": "PLAN_WITH_REMOVED"}]})
    _mock_rule({"system_match": "SYS_W1", "steps": [{"text": "W1_OK"}]})
    _mock_rule({"system_match": "SYS_W2", "steps": [{"text": "W2_OK"}]})
    _mock_rule({"system_match": "SYS_DEFAULT_ADMIN", "not_has_tool": "run_workflow", "steps": [{"text": "FINAL_AFTER_SKIP"}]})
    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "Run after removing w3"})
    assert st == 200
    notices = [e["data"] for e in evs if e["event"] == "notice"]
    assert notices, f"Expected skip notice for removed bot w3, got events: {[e['event'] for e in evs]}"

    # E) Removing leader promotes lowest-position remaining participant (AC-14.11)
    assert c.delete(f"/api/v1/rooms/{rid}/participants/{admin_def['id']}", headers=ah).status_code == 200
    room_after = c.get(f"/api/v1/rooms/{rid}", headers=ah).json()
    assert room_after["leader_bot_id"] == w1["id"] and room_after["coordinator_bot_id"] == w1["id"]


def test_08_workflow_parallel_failure_resume_budget_stop_and_member_approval(stack: dict[str, Any]) -> None:
    """AC-14.10, AC-14.13, §17.6 #11, #17."""
    _mock_reset()
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    leader = mk(ah, "TeamLeader8", system_prompt="SYS_TL8")
    m_ok = mk(ah, "MemberOK8", system_prompt="SYS_MOK8", shell=True, policy="safe_reads_auto")
    m_fail = mk(ah, "MemberFail8", system_prompt="SYS_MFAIL8")

    room = c.post(
        "/api/v1/rooms",
        headers=ah,
        json={"title": "Failure & Stop Arena", "bot_ids": [leader["id"], m_ok["id"], m_fail["id"]], "leader_bot_id": leader["id"], "workflow_max_turns": 10},
    ).json()
    rid = room["id"]

    wf = c.post(
        f"/api/v1/rooms/{rid}/workflows",
        headers=ah,
        json={
            "name": "FailResumeFlow",
            "is_default": True,
            "steps": [
                {"title": "ParallelRisk", "bot_ids": [m_ok["id"], m_fail["id"]], "instructions": "Work", "mode": "parallel"},
                {"title": "Followup", "bot_ids": [m_ok["id"]], "instructions": "Finish", "mode": "sequential"},
            ],
        },
    ).json()

    # A) Parallel step: m_fail 500s, m_ok finishes, step 0 ends 'failed', step 1 skipped until leader calls run_workflow(start_step=1) once
    _mock_rule({
        "system_match": "SYS_TL8",
        "has_tool": "assign_to_member",
        "steps": [{"text": "PLAN_RISK"}],
    })
    _mock_rule({"system_match": "SYS_MFAIL8", "steps": [{"error_status": 500, "error_message": "Simulated crash"}]})
    _mock_rule({"system_match": "SYS_MOK8", "steps": [{"delay_s": 0.3, "text": "MOK8_FINISHED_OK"}]})
    # Closing turn after failure HAS run_workflow to resume!
    _mock_rule({
        "system_match": "SYS_TL8",
        "not_has_tool": "assign_to_member",
        "has_tool": "run_workflow",
        "consume_once": True,
        "steps": [
            {"tool_calls": [{"id": "res1", "name": "run_workflow", "arguments": {"workflow": wf["id"], "start_step": 1}}]},
            {"text": "RESUMING_STEP_1"},
        ],
    })
    _mock_rule({
        "system_match": "SYS_TL8",
        "not_has_tool": "run_workflow",
        "steps": [{"text": "FINAL_AFTER_RESUME"}],
    })

    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "Trigger parallel failure"})
    assert st == 200
    step_ends = [e["data"] for e in evs if e["event"] == "workflow_step_end"]
    assert any(s["step_index"] == 0 and s["status"] == "failed" for s in step_ends), step_ends
    assert any(s["step_index"] == 1 and s["status"] == "completed" for s in step_ends), step_ends
    assert "MOK8_FINISHED_OK" in _tokens_text(evs)
    assert "FINAL_AFTER_RESUME" in _tokens_text(evs)

    # B) Stop during slow workflow step cancels remaining steps and produces NO final_answer (AC-14.10)
    _mock_reset()
    _mock_rule({"system_match": "SYS_TL8", "has_tool": "assign_to_member", "steps": [{"text": "PLAN_SLOW"}]})
    _mock_rule({"system_match": "SYS_MOK8", "steps": [{"text": "x", "chunks": [f"tok{i} " for i in range(50)], "token_delay_s": 0.1}]})
    _mock_rule({"system_match": "SYS_MFAIL8", "steps": [{"delay_s": 2.0, "text": "SLOW_SIBLING"}]})
    _mock_rule({"system_match": "SYS_TL8", "not_has_tool": "assign_to_member", "steps": [{"text": "FINAL_SHOULD_NOT_EXIST"}]})

    stop_box: dict[str, Any] = {}
    def run_slow_wf() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            stop_box["res"] = _stream_post(sc, f"{API}/rooms/{rid}/messages", ah, {"content": "SLOW_WF_STOP"})
    ts = threading.Thread(target=run_slow_wf)
    ts.start()
    time.sleep(0.9)
    sr = c.post(f"{API}/rooms/{rid}/stop", headers=ah)
    assert sr.status_code == 200 and sr.json()["stopped"] is True
    ts.join(timeout=15.0)
    st_s, evs_s, _ = stop_box["res"]
    assert st_s == 200
    end_s = [e["data"] for e in evs_s if e["event"] == "room_run_end"][-1]
    assert end_s["stopped"] is True and end_s["status"] == "stopped"
    assert "FINAL_SHOULD_NOT_EXIST" not in _tokens_text(evs_s)
    assert not any(e["event"] == "turn_start" and e["data"].get("team_role") == "final_answer" for e in evs_s)

    # C) Budget cap (workflow_max_turns=1) emits notice and moves to final_answer
    assert c.patch(f"/api/v1/rooms/{rid}", headers=ah, json={"workflow_max_turns": 1}).status_code == 200
    _mock_reset()
    _mock_rule({"system_match": "SYS_TL8", "has_tool": "assign_to_member", "steps": [{"text": "PLAN_BUDGET"}]})
    _mock_rule({"system_match": "SYS_MOK8", "steps": [{"text": "MOK8_B"}]})
    _mock_rule({"system_match": "SYS_MFAIL8", "steps": [{"text": "MFAIL8_B"}]})
    _mock_rule({"system_match": "SYS_TL8", "not_has_tool": "assign_to_member", "steps": [{"text": "FINAL_BUDGET_OK"}]})
    st_b, evs_b, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "BUDGET_TEST"})
    assert st_b == 200
    assert any(e["event"] == "notice" for e in evs_b), [e["event"] for e in evs_b]
    assert "FINAL_BUDGET_OK" in _tokens_text(evs_b)

    # D) Member tool approval surfaces in the room with member attribution (AC-14.13)
    assert c.patch(f"/api/v1/rooms/{rid}", headers=ah, json={"workflow_max_turns": 5}).status_code == 200
    assert c.delete(f"/api/v1/workflows/{wf['id']}", headers=ah).status_code == 204
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_TL8",
        "has_tool": "assign_to_member",
        "steps": [
            {"tool_calls": [{"id": "am_sh", "name": "assign_to_member", "arguments": {"bot": m_ok["id"], "task": "RUN_MEMBER_SHELL"}}]},
            {"text": "PLAN_SH"},
        ],
    })
    _mock_rule({
        "system_match": "SYS_MOK8",
        "steps": [
            {"tool_calls": [{"id": "msh1", "name": "shell_exec", "arguments": {"command": "echo MEMBER_SH_OK"}}]},
            {"text": "MEMBER_SH_OUT={{TOOL_RESULTS}}"},
        ],
    })
    _mock_rule({"system_match": "SYS_TL8", "not_has_tool": "assign_to_member", "steps": [{"text": "FINAL_SH_OK"}]})
    sh_box: dict[str, Any] = {}
    def run_msh() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            sh_box["res"] = _stream_post(sc, f"{API}/rooms/{rid}/messages", ah, {"content": "RUN_SH_IN_TEAM"})
    tm = threading.Thread(target=run_msh)
    tm.start()
    m_app = _wait_for_approval(c, ah, rid)
    assert m_app["bot_id"] == m_ok["id"] and m_app["bot_name"] == "MemberOK8", m_app
    assert c.post(f"{API}/approvals/{m_app['id']}/approve", headers=ah).status_code == 200
    tm.join(timeout=30.0)
    assert sh_box["res"][0] == 200 and "MEMBER_SH_OK" in _tokens_text(sh_box["res"][1])


def test_09_routine_privilege_exclusion_and_approve_every_policy(stack: dict[str, Any]) -> None:
    """AC-14.5 & AC-14.7: management tools unavailable in routines; reads auto & writes ask under approve_every."""
    _mock_reset()
    c, ah = stack["client"], stack["admin_h"]
    admin_def = stack["admin_def"]

    # A) Routine on default bot must NOT be offered management tools (AC-14.5)
    rt = c.post(
        "/api/v1/routines",
        headers=ah,
        json={
            "bot_id": admin_def["id"],
            "name": "DefaultBotRoutineM5",
            "prompt": "ROUTINE_TOOLS_CHECK",
            "schedule_type": "cron",
            "schedule_expr": "0 9 * * *",
            "timezone": "UTC",
            "is_enabled": True,
        },
    )
    assert rt.status_code in (200, 201), rt.text
    rid = rt.json()["id"]
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "ROUTINE_TOOLS_CHECK",
        "steps": [{"text": "RT_TOOLS={{TOOLS}}"}],
    })
    run_r = c.post(f"/api/v1/routines/{rid}/run", headers=ah)
    assert run_r.status_code in (200, 201, 202), run_r.text
    # Poll until routine run finishes
    deadline = time.time() + 15.0
    while time.time() < deadline:
        reqs = _mock_requests()
        rt_reqs = [r for r in reqs if "ROUTINE_TOOLS_CHECK" in r.get("prompt_preview", "")]
        if rt_reqs:
            offered = set(rt_reqs[-1]["tools"])
            assert offered.isdisjoint(MGMT_TOOL_NAMES), f"Routine on default bot got mgmt tools: {offered & MGMT_TOOL_NAMES}"
            break
        time.sleep(0.2)
    else:
        raise AssertionError("Routine did not invoke mock LLM within 15s")
    assert c.delete(f"/api/v1/routines/{rid}", headers=ah).status_code == 204

    # B) Under approve_every: read tools still auto-run, write tools require approval (AC-14.7)
    assert c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "approve_every"}).status_code == 200
    def_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": admin_def["id"]}).json()
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "AE_READ",
        "steps": [
            {"tool_calls": [{"id": "aer1", "name": "list_bots", "arguments": {}}]},
            {"text": "AE_READ_OK={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "AE_READ"})
    assert st == 200 and not any(e["event"] == "tool_approval_required" for e in evs)

    # Restore safe_reads_auto
    c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "safe_reads_auto"})


def _tool_results(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parse the {{TOOL_RESULTS}} JSON echoed by the mock's final text."""
    txt = _tokens_text(events)
    if "TOOL_RESULTS=" in txt:
        txt = txt.split("TOOL_RESULTS=", 1)[1]
    return json.loads(txt)


def _codes(results: list[dict[str, Any]]) -> list[str | None]:
    out: list[str | None] = []
    for r in results:
        try:
            body = json.loads(r["content"])
        except (json.JSONDecodeError, TypeError, KeyError):
            out.append(None)
            continue
        out.append(body.get("code") if isinstance(body, dict) else None)
    return out


def _run_with_approvals(
    ah: dict[str, str],
    conv_id: str,
    content: str,
    *,
    max_approvals: int = 12,
    timeout: float = 90.0,
) -> tuple[tuple[int, list[dict[str, Any]], str], list[dict[str, Any]]]:
    """Send a message and approve every management approval that appears until the stream ends."""
    box: dict[str, Any] = {}

    def run() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=timeout) as sc:
            box["res"] = _stream_post(sc, f"{API}/conversations/{conv_id}/messages", ah, {"content": content}, timeout=timeout)

    t = threading.Thread(target=run)
    t.start()
    approved: list[dict[str, Any]] = []
    seen: set[str] = set()
    deadline = time.time() + timeout
    with httpx.Client(base_url=BASE_URL, timeout=30.0) as c:
        while t.is_alive() and time.time() < deadline and len(approved) < max_approvals:
            r = c.get(f"{API}/approvals", headers=ah, params={"status": "pending"})
            if r.status_code == 200:
                for item in r.json():
                    if item.get("conversation_id") == conv_id and item["id"] not in seen:
                        seen.add(item["id"])
                        ar = c.post(f"{API}/approvals/{item['id']}/approve", headers=ah)
                        approved.append({"approval": item, "status": ar.status_code})
            time.sleep(0.15)
    t.join(timeout=timeout)
    assert not t.is_alive(), "stream did not finish"
    return box["res"], approved


def test_10_group_workflow_tools_inspect_remove_update_skip_and_error_codes(stack: dict[str, Any]) -> None:
    """AC-14.2, AC-14.6, AC-14.8, AC-14.9, §17.6 #5: inspect_group, remove_group_member, update_workflow, skip_workflow, membership error codes."""
    _mock_reset()
    c, ah, bh, mk = stack["client"], stack["admin_h"], stack["userb_h"], stack["mk_bot"]
    admin_def = stack["admin_def"]
    c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "auto_all"})
    def_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": admin_def["id"]}).json()
    tag = uuid.uuid4().hex[:6]

    a = mk(ah, f"GrpA{tag}")
    b = mk(ah, f"GrpB{tag}")
    d = mk(ah, f"GrpD{tag}")
    outsider = mk(ah, f"GrpOut{tag}")
    room = c.post("/api/v1/rooms", headers=ah, json={"title": f"GrpRoom{tag}", "bot_ids": [a["id"], b["id"], d["id"]], "leader_bot_id": a["id"]}).json()
    rid = room["id"]
    wf = c.post(
        f"/api/v1/rooms/{rid}/workflows",
        headers=ah,
        json={"name": f"WfOrig{tag}", "is_default": True, "steps": [{"title": "S0", "bot_ids": [b["id"]], "mode": "sequential"}]},
    ).json()

    # User B group for cross-user check
    b1 = mk(bh, f"BOne{tag}")
    b2 = mk(bh, f"BTwo{tag}")
    broom = c.post("/api/v1/rooms", headers=bh, json={"title": f"BRoom{tag}", "bot_ids": [b1["id"], b2["id"]]}).json()

    # A) inspect_group (read, no approval) shows members, leader and workflows; cross-user -> not_found
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "INSPECT_GRP",
        "steps": [
            {"tool_calls": [
                {"id": "ig1", "name": "inspect_group", "arguments": {"group": f"grproom{tag}"}},
                {"id": "ig2", "name": "inspect_group", "arguments": {"group": broom["id"]}},
                {"id": "ig3", "name": "list_workflows", "arguments": {"group": rid}},
            ]},
            {"text": "IG={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, raw = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "INSPECT_GRP"})
    assert st == 200
    assert not any(e["event"] == "tool_approval_required" for e in evs)
    res = _tool_results([{"event": "token", "data": {"delta": _tokens_text(evs).split("IG=", 1)[1]}}])
    ig = res[0]["content"]
    for needle in (a["name"], b["name"], d["name"], f"WfOrig{tag}"):
        assert needle in ig, (needle, ig)
    assert "leader" in ig.lower(), ig
    assert _codes(res)[1] == "not_found", res[1]
    assert f"BRoom{tag}" not in ig
    assert PROVIDER_SECRET not in raw

    # B) §17.6 #5 membership error codes
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "MEMBER_ERRORS",
        "steps": [
            {"tool_calls": [
                {"id": "me1", "name": "add_group_member", "arguments": {"group": rid, "bot": b["id"]}},
                {"id": "me2", "name": "remove_group_member", "arguments": {"group": rid, "bot": outsider["id"]}},
                {"id": "me3", "name": "add_group_member", "arguments": {"group": rid, "bot": outsider["id"]}},
                {"id": "me4", "name": "remove_group_member", "arguments": {"group": rid, "bot": d["id"]}},
                {"id": "me5", "name": "remove_group_member", "arguments": {"group": rid, "bot": b["id"]}},
            ]},
            {"text": "ME={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "MEMBER_ERRORS"})
    assert st == 200
    res = _tool_results([{"event": "token", "data": {"delta": _tokens_text(evs).split("ME=", 1)[1]}}])
    codes = _codes(res)
    assert codes[0] == "already_participant", res
    assert codes[1] == "not_found", res
    assert codes[2] is None, res  # outsider added -> 4 members
    assert codes[3] is None, res  # d removed -> 3 members
    assert codes[4] is None, res  # b removed -> 2 members
    after = c.get(f"/api/v1/rooms/{rid}", headers=ah).json()
    assert {p["bot_id"] for p in after["participants"]} == {a["id"], outsider["id"]}, after

    # min_participants_required when removing from a 2-member group
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "MIN_PARTS",
        "steps": [
            {"tool_calls": [{"id": "mp1", "name": "remove_group_member", "arguments": {"group": rid, "bot": outsider["id"]}}]},
            {"text": "MP={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "MIN_PARTS"})
    assert st == 200
    res = _tool_results([{"event": "token", "data": {"delta": _tokens_text(evs).split("MP=", 1)[1]}}])
    assert _codes(res) == ["min_participants_required"], res
    assert len(c.get(f"/api/v1/rooms/{rid}", headers=ah).json()["participants"]) == 2

    # max_participants_exceeded: fill to 10 then add an 11th
    fillers = [mk(ah, f"Fill{tag}_{i}") for i in range(8)]
    for f in fillers:
        assert c.post(f"/api/v1/rooms/{rid}/participants", headers=ah, json={"bot_id": f["id"]}).status_code == 200
    assert len(c.get(f"/api/v1/rooms/{rid}", headers=ah).json()["participants"]) == 10
    eleventh = mk(ah, f"Eleventh{tag}")
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "MAX_PARTS",
        "steps": [
            {"tool_calls": [{"id": "xp1", "name": "add_group_member", "arguments": {"group": rid, "bot": eleventh["id"]}}]},
            {"text": "XP={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "MAX_PARTS"})
    assert st == 200
    res = _tool_results([{"event": "token", "data": {"delta": _tokens_text(evs).split("XP=", 1)[1]}}])
    assert _codes(res) == ["max_participants_exceeded"], res
    assert len(c.get(f"/api/v1/rooms/{rid}", headers=ah).json()["participants"]) == 10

    # C) update_workflow tool: edit name/rules/steps; invalid step (non-member) rejected; audited
    _mock_reset()
    audit_before = len(c.get("/api/v1/management-audit?limit=200", headers=ah).json())
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "UPD_WF",
        "steps": [
            {"tool_calls": [
                {"id": "uw1", "name": "update_workflow", "arguments": {
                    "workflow": wf["id"],
                    "name": f"WfEdited{tag}",
                    "rules": "Edited rules",
                    "steps": [
                        {"title": "E0", "bot_ids": [a["id"]], "instructions": "first", "mode": "sequential"},
                        {"title": "E1", "bot_ids": [a["id"], outsider["id"]], "instructions": "second", "mode": "parallel"},
                    ],
                }},
                {"id": "uw2", "name": "update_workflow", "arguments": {
                    "workflow": wf["id"],
                    "steps": [{"title": "Bad", "bot_ids": [b["id"]], "mode": "sequential"}],
                }},
            ]},
            {"text": "UW={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{def_conv['id']}/messages", ah, {"content": "UPD_WF"})
    assert st == 200
    res = _tool_results([{"event": "token", "data": {"delta": _tokens_text(evs).split("UW=", 1)[1]}}])
    got = c.get(f"/api/v1/workflows/{wf['id']}", headers=ah).json()
    assert got["name"] == f"WfEdited{tag}" and got["rules"] == "Edited rules", got
    assert [s["title"] for s in got["steps"]] == ["E0", "E1"] and got["steps"][1]["mode"] == "parallel", got
    assert _codes(res)[1] is not None, res  # b was removed from the room -> rejected
    audit_after = c.get("/api/v1/management-audit?limit=200", headers=ah).json()
    upd_rows = [r for r in audit_after if r["action"] == "update_workflow" and r["target_id"] == wf["id"]]
    assert len(upd_rows) == 1, upd_rows
    assert upd_rows[0]["before"] and upd_rows[0]["after"], upd_rows
    assert any(e["event"] == "workspace_changed" and e["data"].get("entity") == "workflow" and e["data"].get("action") == "updated" for e in evs)
    assert len(audit_after) == audit_before + 1

    # D) skip_workflow: default workflow exists, leader calls skip_workflow -> no workflow runs, plan becomes final answer
    lead = mk(ah, f"SkipLead{tag}", system_prompt=f"SYS_SKIP_LEAD_{tag}")
    mem = mk(ah, f"SkipMem{tag}", system_prompt=f"SYS_SKIP_MEM_{tag}")
    sroom = c.post("/api/v1/rooms", headers=ah, json={"title": f"SkipRoom{tag}", "bot_ids": [lead["id"], mem["id"]], "leader_bot_id": lead["id"]}).json()
    sid = sroom["id"]
    assert c.post(
        f"/api/v1/rooms/{sid}/workflows",
        headers=ah,
        json={"name": f"SkipDefault{tag}", "is_default": True, "steps": [{"title": "Only", "bot_ids": [mem["id"]], "mode": "sequential"}]},
    ).status_code == 201
    _mock_reset()
    _mock_rule({
        "system_match": f"SYS_SKIP_LEAD_{tag}",
        "has_tool": "skip_workflow",
        "steps": [
            {"tool_calls": [{"id": "sk1", "name": "skip_workflow", "arguments": {}}]},
            {"text": "SKIP_PLAN_DIRECT_ANSWER"},
        ],
    })
    _mock_rule({"system_match": f"SYS_SKIP_MEM_{tag}", "steps": [{"text": "MEMBER_SHOULD_NOT_RUN"}]})
    _mock_rule({"system_match": f"SYS_SKIP_LEAD_{tag}", "not_has_tool": "skip_workflow", "steps": [{"text": "FINAL_SHOULD_NOT_RUN"}]})
    st, evs, _ = _stream_post(c, f"{API}/rooms/{sid}/messages", ah, {"content": "Just answer directly"})
    assert st == 200
    names = [e["event"] for e in evs]
    assert "workflow_start" not in names, names
    assert [e["data"]["bot_name"] for e in evs if e["event"] == "turn_start"] == [lead["name"]], names
    txt = _tokens_text(evs)
    assert "SKIP_PLAN_DIRECT_ANSWER" in txt and "MEMBER_SHOULD_NOT_RUN" not in txt and "FINAL_SHOULD_NOT_RUN" not in txt, txt
    tru = [e["data"] for e in evs if e["event"] == "team_role_update"]
    assert tru and tru[-1]["team_role"] == "final_answer", tru
    msgs = c.get(f"/api/v1/rooms/{sid}/messages", headers=ah).json()
    msgs = msgs if isinstance(msgs, list) else msgs.get("items", msgs.get("messages"))
    assert [m["team_role"] for m in msgs if m["role"] == "assistant"] == ["final_answer"], msgs

    # Control: without skip, the same default workflow runs
    _mock_reset()
    _mock_rule({"system_match": f"SYS_SKIP_LEAD_{tag}", "has_tool": "skip_workflow", "steps": [{"text": "PLAN_NO_SKIP"}]})
    _mock_rule({"system_match": f"SYS_SKIP_MEM_{tag}", "steps": [{"text": "MEMBER_RAN"}]})
    _mock_rule({"system_match": f"SYS_SKIP_LEAD_{tag}", "not_has_tool": "skip_workflow", "steps": [{"text": "FINAL_RAN"}]})
    st, evs, _ = _stream_post(c, f"{API}/rooms/{sid}/messages", ah, {"content": "Use the workflow"})
    assert st == 200 and any(e["event"] == "workflow_start" for e in evs)
    assert "MEMBER_RAN" in _tokens_text(evs) and "FINAL_RAN" in _tokens_text(evs)


def test_11_per_message_cap_shared_across_approval_continuations(stack: dict[str, Any]) -> None:
    """AC-14.4, §17.6 #2, #13: under safe_reads_auto the per-message create counter survives approval continuations; 6th create fails pre-validation with no approval card."""
    _mock_reset()
    c, ah = stack["client"], stack["admin_h"]
    admin_def = stack["admin_def"]
    assert c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "safe_reads_auto"}).status_code == 200
    def_conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": admin_def["id"]}).json()
    tag = uuid.uuid4().hex[:6]
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "match": "APPROVE_SIX",
        "steps": [
            {"tool_calls": [{"id": f"ac{i}", "name": "create_bot", "arguments": {"name": f"ApprCap{tag}_{i}", "system_prompt": "SYS_AC"}}]}
            for i in range(1, 7)
        ] + [{"text": "AC_RES={{TOOL_RESULTS}}"}],
    })
    (st, evs, _), approved = _run_with_approvals(ah, def_conv["id"], "APPROVE_SIX")
    assert st == 200
    bots = {b["name"] for b in c.get("/api/v1/bots", headers=ah).json()}
    created = [i for i in range(1, 7) if f"ApprCap{tag}_{i}" in bots]
    approval_cards = [e for e in evs if e["event"] == "tool_approval_required"]
    txt = _tokens_text(evs)
    print(f"approved={len(approved)} created={created} approval_required_events={len(approval_cards)}")
    assert created == [1, 2, 3, 4, 5], created
    assert len(approved) == 5, f"expected 5 approvals, got {len(approved)}"
    assert len(approval_cards) == 5, f"6th create must not raise an approval card: {len(approval_cards)}"
    assert "max_creates_per_run_exceeded" in txt, txt
    for b in c.get("/api/v1/bots", headers=ah).json():
        if b["name"].startswith(f"ApprCap{tag}_"):
            c.delete(f"/api/v1/bots/{b['id']}", headers=ah)
    c.patch(f"/api/v1/bots/{admin_def['id']}", headers=ah, json={"execution_policy": "safe_reads_auto"})


CAP_LIMIT = os.environ.get("QA_EXPECT_MAX_BOTS")


@pytest.mark.skipif(not CAP_LIMIT, reason="needs backend restarted with lowered DEFAULT_BOT_MAX_BOTS")
def test_12_per_user_cap_and_concurrent_lock_on_postgres(stack: dict[str, Any]) -> None:
    """AC-14.4, §17.6 #4, #12: DEFAULT_BOT_MAX_BOTS enforced live on PostgreSQL, concurrent runs cannot exceed it, manual creation uncapped."""
    limit = int(CAP_LIMIT or "0")
    c, bh, mk = stack["client"], stack["userb_h"], stack["mk_bot"]
    bdef = stack["userb_def"]
    assert c.patch(f"/api/v1/bots/{bdef['id']}", headers=bh, json={"execution_policy": "auto_all"}).status_code == 200
    tag = uuid.uuid4().hex[:6]

    def tool_created_alive() -> int:
        rows = c.get("/api/v1/management-audit?limit=200", headers=bh).json()
        alive = {b["id"] for b in c.get("/api/v1/bots", headers=bh).json()}
        return len({r["target_id"] for r in rows if r["action"] == "create_bot" and r["target_id"] in alive})

    def conv() -> str:
        return c.post("/api/v1/conversations", headers=bh, json={"bot_id": bdef["id"]}).json()["id"]

    def create_calls(prefix: str, n: int) -> list[dict[str, Any]]:
        return [
            {"id": f"{prefix}{i}", "name": "create_bot", "arguments": {"name": f"{prefix}{tag}_{i}", "system_prompt": "SYS_CAP"}}
            for i in range(n)
        ]

    base = tool_created_alive()
    assert base < limit, f"precondition: {base} tool-created bots already >= cap {limit}"

    # A) Fill up to the cap sequentially
    need = limit - base
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_USERB",
        "match": "FILL_CAP",
        "steps": [{"tool_calls": create_calls("Fill", need)}, {"text": "FILL={{TOOL_RESULTS}}"}],
    })
    cv = conv()
    st, evs, _ = _stream_post(c, f"{API}/conversations/{cv}/messages", bh, {"content": "FILL_CAP"})
    assert st == 200
    assert tool_created_alive() == limit, tool_created_alive()

    # B) One more create is rejected with the cap error code, no approval, nothing created
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_USERB",
        "match": "OVER_CAP",
        "steps": [{"tool_calls": create_calls("Over", 1)}, {"text": "OVER={{TOOL_RESULTS}}"}],
    })
    st, evs, _ = _stream_post(c, f"{API}/conversations/{cv}/messages", bh, {"content": "OVER_CAP"})
    assert st == 200
    assert "max_default_bot_bots_exceeded" in _tokens_text(evs), _tokens_text(evs)
    assert tool_created_alive() == limit

    # C) Manual creation by the user is uncapped (§17.6 #4)
    manual = [mk(bh, f"Manual{tag}_{i}") for i in range(3)]
    assert all(m["is_default"] is False for m in manual)
    assert tool_created_alive() == limit

    # D) Delete one tool-created bot -> count drops -> creation succeeds again
    fill_bot = next(b for b in c.get("/api/v1/bots", headers=bh).json() if b["name"] == f"Fill{tag}_0")
    assert c.delete(f"/api/v1/bots/{fill_bot['id']}", headers=bh).status_code == 204
    assert tool_created_alive() == limit - 1

    # E) Two concurrent user messages each try to create one bot with only one slot left (§17.6 #12)
    cv1, cv2 = conv(), conv()
    _mock_reset()
    _mock_rule({
        "system_match": "SYS_DEFAULT_USERB",
        "match": "RACE_A",
        "steps": [{"tool_calls": [{"id": "ra", "name": "create_bot", "arguments": {"name": f"RaceA{tag}", "system_prompt": "SYS_R"}}]}, {"text": "RA={{TOOL_RESULTS}}"}],
    })
    _mock_rule({
        "system_match": "SYS_DEFAULT_USERB",
        "match": "RACE_B",
        "steps": [{"tool_calls": [{"id": "rb", "name": "create_bot", "arguments": {"name": f"RaceB{tag}", "system_prompt": "SYS_R"}}]}, {"text": "RB={{TOOL_RESULTS}}"}],
    })
    out: dict[str, Any] = {}

    def go(key: str, cid: str, content: str) -> None:
        with httpx.Client(base_url=BASE_URL, timeout=60.0) as sc:
            out[key] = _stream_post(sc, f"{API}/conversations/{cid}/messages", bh, {"content": content}, timeout=60.0)

    ts = [threading.Thread(target=go, args=("a", cv1, "RACE_A")), threading.Thread(target=go, args=("b", cv2, "RACE_B"))]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=70.0)
    texts = [_tokens_text(out[k][1]) for k in ("a", "b")]
    names = {b["name"] for b in c.get("/api/v1/bots", headers=bh).json()}
    winners = [n for n in (f"RaceA{tag}", f"RaceB{tag}") if n in names]
    print(f"concurrent winners={winners} tool_created_alive={tool_created_alive()} errors={[('max_default_bot_bots_exceeded' in t) for t in texts]}")
    assert len(winners) == 1, winners
    assert sum("max_default_bot_bots_exceeded" in t for t in texts) == 1, texts
    assert tool_created_alive() == limit, tool_created_alive()


def test_13_default_delete_modes_cross_user_leader_member_privilege_and_sse_ids(stack: dict[str, Any]) -> None:
    """UT-DEF-02, IT-SEC-04, IT-PRV-05, IT-SSE-02 / REG-M4-05."""
    _mock_reset()
    c, ah, bh, mk = stack["client"], stack["admin_h"], stack["userb_h"], stack["mk_bot"]
    admin_def = stack["admin_def"]
    tag = uuid.uuid4().hex[:6]

    # UT-DEF-02: both conversation modes are refused with 409 default_bot_undeletable
    convs_before = c.get("/api/v1/conversations", headers=ah).json()
    for mode in ("archive", "delete"):
        r = c.delete(f"/api/v1/bots/{admin_def['id']}?conversations={mode}", headers=ah)
        assert r.status_code == 409 and "default_bot_undeletable" in r.text, (mode, r.status_code, r.text)
    assert any(b["id"] == admin_def["id"] and b["is_default"] for b in c.get("/api/v1/bots", headers=ah).json())
    assert len(c.get("/api/v1/conversations", headers=ah).json()) == len(convs_before)

    # IT-SEC-04: leader_bot_id pointing at another user's bot is rejected and leader unchanged
    a1 = mk(ah, f"SecA{tag}")
    a2 = mk(ah, f"SecB{tag}")
    bbot = mk(bh, f"SecOther{tag}")
    room = c.post("/api/v1/rooms", headers=ah, json={"title": f"SecRoom{tag}", "bot_ids": [a1["id"], a2["id"]], "leader_bot_id": a1["id"]}).json()
    pr = c.patch(f"/api/v1/rooms/{room['id']}", headers=ah, json={"leader_bot_id": bbot["id"]})
    assert pr.status_code in (400, 404, 422), (pr.status_code, pr.text)
    assert c.get(f"/api/v1/rooms/{room['id']}", headers=ah).json()["leader_bot_id"] == a1["id"]
    cr = c.post("/api/v1/rooms", headers=ah, json={"title": f"SecRoom2{tag}", "bot_ids": [a1["id"], a2["id"]], "leader_bot_id": bbot["id"]})
    assert cr.status_code in (400, 404, 422), (cr.status_code, cr.text)

    # IT-PRV-05: default bot as a workflow member step gets no management tools
    lead = mk(ah, f"MemLead{tag}", system_prompt=f"SYS_MEMLEAD_{tag}")
    mroom = c.post("/api/v1/rooms", headers=ah, json={"title": f"MemRoom{tag}", "bot_ids": [lead["id"], admin_def["id"]], "leader_bot_id": lead["id"]}).json()
    assert c.post(
        f"/api/v1/rooms/{mroom['id']}/workflows",
        headers=ah,
        json={"name": f"MemWf{tag}", "is_default": True, "steps": [{"title": "Def", "bot_ids": [admin_def["id"]], "mode": "sequential"}]},
    ).status_code == 201
    _mock_rule({"system_match": f"SYS_MEMLEAD_{tag}", "has_tool": "run_workflow", "steps": [{"text": "MEM_PLAN"}]})
    _mock_rule({"system_match": f"SYS_MEMLEAD_{tag}", "not_has_tool": "run_workflow", "steps": [{"text": "MEM_FINAL"}]})
    _mock_rule({
        "system_match": "SYS_DEFAULT_ADMIN",
        "steps": [
            {"tool_calls": [{"id": "mc1", "name": "create_bot", "arguments": {"name": f"MemberCreated{tag}", "system_prompt": "x"}}]},
            {"text": "DEF_MEMBER_TOOLS={{TOOLS}} RES={{TOOL_RESULTS}}"},
        ],
    })
    st, evs, _ = _stream_post(c, f"{API}/rooms/{mroom['id']}/messages", ah, {"content": "MEMBER_PRIV"})
    assert st == 200
    reqs = _mock_requests()
    member_reqs = [q for q in reqs if "SYS_DEFAULT_ADMIN" in q.get("system_preview", "")]
    assert member_reqs, "default bot member step never ran"
    offered = set(member_reqs[0]["tools"])
    assert offered.isdisjoint(MGMT_TOOL_NAMES), offered & MGMT_TOOL_NAMES
    assert not any(b["name"] == f"MemberCreated{tag}" for b in c.get("/api/v1/bots", headers=ah).json())

    # IT-SSE-02 / REG-M4-05: every team-run message_start carries the persisted user message id
    starts = [e["data"] for e in evs if e["event"] == "message_start"]
    body = c.get(f"/api/v1/rooms/{mroom['id']}/messages", headers=ah).json()
    msgs = body if isinstance(body, list) else body.get("items", body.get("messages"))
    user_ids = {m["id"] for m in msgs if m["role"] == "user" and m["content"] == "MEMBER_PRIV"}
    assistant_ids = {m["id"] for m in msgs if m["role"] == "assistant"}
    assert len(starts) >= 3, [e["event"] for e in evs]
    for ms in starts:
        assert ms.get("user_message_id") in user_ids, ms
        assert ms["user_message_id"] != ms["message_id"], ms
        assert ms["message_id"] in assistant_ids, ms
