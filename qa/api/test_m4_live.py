"""AnyBot Milestone 4 — Live Full-Stack API, Delegation & Group Rooms Suite.

Runs against the live Docker Compose stack (anybot-qa-m4) behind Nginx
(default http://127.0.0.1:18080) with Postgres 16 (pgvector), Redis 7,
restricted docker-proxy, anybot-sandbox:latest, and m4_server.py mock LLM.
"""

from __future__ import annotations

import base64
import json
import os
import shlex
import subprocess
import threading
import time
from typing import Any

import httpx
import pytest

BASE_URL = os.environ.get("QA_BASE_URL", "http://127.0.0.1:18080").rstrip("/")
API = f"{BASE_URL}/api/v1"
MOCK_LLM_HOST = os.environ.get("QA_MOCK_LLM_HOST", "http://127.0.0.1:18999").rstrip("/")
MOCK_LLM_INT = os.environ.get("QA_MOCK_LLM_INTERNAL", "http://mock-llm:18999").rstrip("/")
COMPOSE_CMD = os.environ.get("QA_COMPOSE_CMD", "")

ADMIN_EMAIL = "m4-admin@example.com"
ADMIN_USER = "m4_admin"
ADMIN_PW = "AdminStr0ng!Pass1"

BOB_EMAIL = "m4-bob@example.com"
BOB_USER = "m4_bob"
BOB_PW = "BobStr0ng!Pass1"

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _compose(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    if not COMPOSE_CMD:
        pytest.skip("QA_COMPOSE_CMD not set")
    cmd = [*shlex.split(COMPOSE_CMD), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def _psql(sql: str) -> str:
    return _compose(
        "exec", "-T", "postgres", "psql", "-U", "anybot", "-d", "anybot", "-tAc", sql
    ).stdout.strip()


def _reset_stack() -> None:
    if COMPOSE_CMD:
        _psql(
            "TRUNCATE TABLE bot_delegations, conversation_participants, routine_runs, routines, "
            "tool_approvals, mcp_servers, memories, files, messages, conversations, bots, "
            "llm_providers, refresh_tokens, users CASCADE;"
        )
        _psql(
            "UPDATE app_settings SET value='true'::jsonb WHERE key='allow_user_local_providers';"
            "UPDATE app_settings SET value='false'::jsonb WHERE key='allow_registration';"
            "UPDATE app_settings SET value='300'::jsonb WHERE key='approval_timeout_seconds';"
        )
        _compose("exec", "-T", "redis", "redis-cli", "FLUSHDB")
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)


def _mock_rule(rule: dict[str, Any]) -> None:
    r = httpx.post(f"{MOCK_LLM_HOST}/_qa/rules", json=rule, timeout=5.0)
    assert r.status_code == 200, r.text


def _parse_sse(raw_text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    cur_event: str | None = None
    cur_id: str | None = None
    cur_data: list[str] = []
    for line in raw_text.splitlines():
        if line.startswith(":"):
            continue
        if line == "":
            if cur_data:
                raw_data = "\n".join(cur_data)
                try:
                    data = json.loads(raw_data)
                except json.JSONDecodeError:
                    data = {"_raw": raw_data}
                events.append({"event": cur_event or "message", "id": cur_id, "data": data})
            cur_event = None
            cur_id = None
            cur_data = []
        elif line.startswith("event:"):
            cur_event = line[6:].strip()
        elif line.startswith("id:"):
            cur_id = line[3:].strip()
        elif line.startswith("data:"):
            cur_data.append(line[5:].lstrip())
    if cur_data:
        raw_data = "\n".join(cur_data)
        try:
            data = json.loads(raw_data)
        except json.JSONDecodeError:
            data = {"_raw": raw_data}
        events.append({"event": cur_event or "message", "id": cur_id, "data": data})
    return events


def _stream_post(client: httpx.Client, url: str, headers: dict[str, str], json_body: dict[str, Any], *, timeout: float = 45.0) -> tuple[int, list[dict[str, Any]], str]:
    with client.stream("POST", url, headers=headers, json=json_body, timeout=timeout) as resp:
        text = resp.read().decode("utf-8", errors="replace")
        return resp.status_code, _parse_sse(text), text


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _wait_for_approval(client: httpx.Client, headers: dict[str, str], conv_id: str, timeout: float = 20.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"{API}/approvals", headers=headers, params={"status": "pending"})
        if r.status_code == 200:
            for item in r.json():
                if item.get("conversation_id") == conv_id and item.get("status") == "pending":
                    return item
        time.sleep(0.15)
    raise AssertionError(f"No pending approval for conv {conv_id} within {timeout}s")


@pytest.fixture(scope="module")
def stack() -> Any:
    _reset_stack()
    client = httpx.Client(base_url=BASE_URL, timeout=30.0)
    r = client.post("/api/v1/auth/setup", json={"email": ADMIN_EMAIL, "username": ADMIN_USER, "password": ADMIN_PW})
    assert r.status_code in (200, 201), r.text
    admin_h = _headers(r.json()["access_token"])

    r = client.post("/api/v1/admin/users", headers=admin_h, json={"email": BOB_EMAIL, "username": BOB_USER, "password": BOB_PW, "role": "user"})
    assert r.status_code in (200, 201), r.text
    bob_login = client.post("/api/v1/auth/login", json={"login": BOB_EMAIL, "password": BOB_PW})
    assert bob_login.status_code == 200, bob_login.text
    bob_tok = bob_login.json()["access_token"]
    if bob_login.json().get("must_change_password"):
        ch = client.post("/api/v1/auth/change-password", headers=_headers(bob_tok), json={"current_password": BOB_PW, "new_password": "BobNewStr0ng!Pass2"})
        assert ch.status_code == 200, ch.text
        bob_login2 = client.post("/api/v1/auth/login", json={"login": BOB_EMAIL, "password": "BobNewStr0ng!Pass2"})
        assert bob_login2.status_code == 200, bob_login2.text
        bob_tok = bob_login2.json()["access_token"]
    bob_h = _headers(bob_tok)

    prov_r = client.post("/api/v1/providers", headers=admin_h, json={
        "name": "M4 Mock OpenAI", "type": "openai-compatible",
        "base_url": f"{MOCK_LLM_INT}/v1", "api_key": "sk-test-m4-key",
        "scope": "server", "default_model": "gpt-4o-mock",
    })
    assert prov_r.status_code in (200, 201), prov_r.text
    prov_id = prov_r.json()["id"]

    def mk_bot(headers: dict[str, str], name: str, *, system_prompt: str = "", delegation: bool = False, allowed: list[str] | None = None, shell: bool = False, policy: str = "safe_reads_auto") -> dict[str, Any]:
        res = client.post("/api/v1/bots", headers=headers, json={
            "name": name, "description": f"QA bot {name}",
            "system_prompt": system_prompt or f"You are {name}.",
            "provider_id": prov_id, "model_id": "gpt-4o-mock",
            "execution_policy": policy,
            "enabled_tools": {"delegation": delegation, "delegation_allowed_bot_ids": allowed or [], "shell": shell},
        })
        assert res.status_code in (200, 201), res.text
        return res.json()

    yield {"client": client, "admin_h": admin_h, "bob_h": bob_h, "prov_id": prov_id, "mk_bot": mk_bot}
    client.close()


def test_01_bot_collab_settings_and_patch_merge(stack: dict[str, Any]) -> None:
    c, ah, bh, mk = stack["client"], stack["admin_h"], stack["bob_h"], stack["mk_bot"]
    dbot = c.post("/api/v1/bots", headers=ah, json={"name": "DefaultsBot", "provider_id": stack["prov_id"], "model_id": "gpt-4o-mock"}).json()
    assert dbot["enabled_tools"]["delegation"] is False
    assert dbot["enabled_tools"]["delegation_allowed_bot_ids"] == []
    peer = mk(ah, "PeerBot")
    bob_bot = mk(bh, "BobSecretBot")

    assert c.patch(f"/api/v1/bots/{dbot['id']}", headers=ah, json={"enabled_tools": {"delegation": True, "delegation_allowed_bot_ids": [dbot["id"]]}}).status_code == 422
    assert c.patch(f"/api/v1/bots/{dbot['id']}", headers=ah, json={"enabled_tools": {"delegation": True, "delegation_allowed_bot_ids": [bob_bot["id"]]}}).status_code == 404

    r_ok = c.patch(f"/api/v1/bots/{dbot['id']}", headers=ah, json={"enabled_tools": {"delegation": True, "delegation_allowed_bot_ids": [peer["id"]]}})
    assert r_ok.status_code == 200
    r_merge = c.patch(f"/api/v1/bots/{dbot['id']}", headers=ah, json={"enabled_tools": {"shell": True}})
    assert r_merge.status_code == 200
    et = r_merge.json()["enabled_tools"]
    assert et["shell"] is True and et["delegation"] is True and et["delegation_allowed_bot_ids"] == [peer["id"]]

    r_dup = c.post(f"/api/v1/bots/{dbot['id']}/duplicate", headers=ah)
    assert r_dup.status_code in (200, 201)
    assert r_dup.json()["enabled_tools"]["delegation"] is True
    assert r_dup.json()["enabled_tools"]["delegation_allowed_bot_ids"] == [peer["id"]]

    conv_no = c.post("/api/v1/conversations", headers=ah, json={"bot_id": peer["id"]}).json()
    st, evs, _ = _stream_post(c, f"{API}/conversations/{conv_no['id']}/messages", ah, {"content": "[echo-system]"})
    assert st == 200
    no_tools = json.loads("".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token"))["tools"]
    assert "delegate_to_bot" not in no_tools and "list_collaborator_bots" not in no_tools

    conv_yes = c.post("/api/v1/conversations", headers=ah, json={"bot_id": dbot["id"]}).json()
    st, evs, _ = _stream_post(c, f"{API}/conversations/{conv_yes['id']}/messages", ah, {"content": "[echo-system]"})
    assert st == 200
    yes_tools = json.loads("".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token"))["tools"]
    assert "delegate_to_bot" in yes_tools and "list_collaborator_bots" in yes_tools


def test_02_delegation_list_sync_and_allowlist_isolation(stack: dict[str, Any]) -> None:
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    c, ah, bh, mk = stack["client"], stack["admin_h"], stack["bob_h"], stack["mk_bot"]
    allowed_target = mk(ah, "TargetAllowed", system_prompt="SYS_TARGET_ALLOWED", delegation=False)
    mk(ah, "TargetBlocked", system_prompt="SYS_TARGET_BLOCKED", delegation=False)
    bob_bot = mk(bh, "BobPrivateBot", system_prompt="SYS_BOB_PRIVATE", delegation=False)
    caller = mk(ah, "CallerAlpha", system_prompt="SYS_CALLER_ALPHA", delegation=True, allowed=[allowed_target["id"]], policy="approve_every")
    conv = c.post("/api/v1/conversations", headers=ah, json={"bot_id": caller["id"]}).json()

    _mock_rule({"system_match": "SYS_CALLER_ALPHA", "match": "DO_LIST_AND_DELEGATE", "steps": [
        {"tool_calls": [{"id": "c1", "name": "list_collaborator_bots", "arguments": {}}]},
        {"tool_calls": [{"id": "c2", "name": "delegate_to_bot", "arguments": {"target_bot": "TargetAllowed", "task": "COMPUTE_42", "mode": "sync"}}]},
        {"text": "FINAL_RESULTS: {{TOOL_RESULTS}}"},
    ]})
    _mock_rule({"system_match": "SYS_TARGET_ALLOWED", "match": "COMPUTE_42", "steps": [{"text": "ANSWER_IS_42_FROM_TARGET"}]})
    st, evs, raw = _stream_post(c, f"{API}/conversations/{conv['id']}/messages", ah, {"content": "DO_LIST_AND_DELEGATE"})
    assert st == 200, raw
    assert "tool_approval_required" not in [e["event"] for e in evs], "Exempt tools triggered approval!"
    final_txt = "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")
    assert "TargetAllowed" in final_txt and "TargetBlocked" not in final_txt and "BobPrivateBot" not in final_txt
    assert "ANSWER_IS_42_FROM_TARGET" in final_txt
    deleg_starts = [e["data"] for e in evs if e["event"] == "tool_call_start" and e["data"].get("name") == "delegate_to_bot"]
    assert len(deleg_starts) == 1
    assert deleg_starts[0].get("target_bot_id") == allowed_target["id"] or deleg_starts[0].get("target_bot_name") == "TargetAllowed"

    for idx, (label, bad_target) in enumerate([("NOT_ALLOWED", "TargetBlocked"), ("SELF_DEL", caller["id"]), ("CROSS_USER", bob_bot["id"])]):
        _mock_rule({"system_match": "SYS_CALLER_ALPHA", "match": f"TRY_{label}", "steps": [
            {"tool_calls": [{"id": f"bad_{idx}", "name": "delegate_to_bot", "arguments": {"target_bot": bad_target, "task": "secret"}}]},
            {"text": "RES: {{TOOL_RESULTS}}"},
        ]})
        st, evs, _ = _stream_post(c, f"{API}/conversations/{conv['id']}/messages", ah, {"content": f"TRY_{label}"})
        assert st == 200
        txt = "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")
        assert "delegation_forbidden" in txt, f"{label}: {txt}"

    rows = c.get(f"/api/v1/conversations/{conv['id']}/delegations", headers=ah).json()
    statuses = [r["status"] for r in rows]
    assert statuses.count("completed") >= 1 and statuses.count("failed") >= 3, rows
    assert c.get(f"/api/v1/conversations/{conv['id']}/delegations", headers=bh).status_code == 404


def test_03_delegation_ambiguous_name_depth_and_cycle(stack: dict[str, Any]) -> None:
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    dup1 = mk(ah, "TwinBot", system_prompt="SYS_TWIN1")
    dup2 = mk(ah, "TwinBot", system_prompt="SYS_TWIN2")
    root = mk(ah, "RootDel", system_prompt="SYS_ROOT_DEL", delegation=True)
    conv_amb = c.post("/api/v1/conversations", headers=ah, json={"bot_id": root["id"]}).json()
    _mock_rule({"system_match": "SYS_ROOT_DEL", "match": "TRY_AMBIG", "steps": [
        {"tool_calls": [{"id": "amb1", "name": "delegate_to_bot", "arguments": {"target_bot": "TwinBot", "task": "hi"}}]},
        {"text": "AMB: {{TOOL_RESULTS}}"},
    ]})
    st, evs, _ = _stream_post(c, f"{API}/conversations/{conv_amb['id']}/messages", ah, {"content": "TRY_AMBIG"})
    assert st == 200
    txt = "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")
    assert "ambiguous_bot_name" in txt and dup1["id"] in txt and dup2["id"] in txt, txt

    cyc_a = mk(ah, "CycA", system_prompt="SYS_CYC_A", delegation=True)
    cyc_b = mk(ah, "CycB", system_prompt="SYS_CYC_B", delegation=True)
    _mock_rule({"system_match": "SYS_CYC_A", "match": "START_CYCLE", "steps": [
        {"tool_calls": [{"id": "cy1", "name": "delegate_to_bot", "arguments": {"target_bot": cyc_b["id"], "task": "BOUNCE_TO_A"}}]},
        {"text": "CYCA_DONE: {{TOOL_RESULTS}}"},
    ]})
    _mock_rule({"system_match": "SYS_CYC_B", "match": "BOUNCE_TO_A", "steps": [
        {"tool_calls": [{"id": "cy2", "name": "delegate_to_bot", "arguments": {"target_bot": cyc_a["id"], "task": "LOOP"}}]},
        {"text": "CYCB_CAUGHT: {{TOOL_RESULTS}}"},
    ]})
    conv_cyc = c.post("/api/v1/conversations", headers=ah, json={"bot_id": cyc_a["id"]}).json()
    st, evs, _ = _stream_post(c, f"{API}/conversations/{conv_cyc['id']}/messages", ah, {"content": "START_CYCLE"})
    assert st == 200
    assert "delegation_cycle_detected" in "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")

    d0 = mk(ah, "D0", system_prompt="SYS_D0", delegation=True)
    d1 = mk(ah, "D1", system_prompt="SYS_D1", delegation=True)
    d2 = mk(ah, "D2", system_prompt="SYS_D2", delegation=True)
    d3 = mk(ah, "D3", system_prompt="SYS_D3", delegation=True)
    d4 = mk(ah, "D4", system_prompt="SYS_D4", delegation=True)
    for cur_sys, next_bot, trig, next_trig in [("SYS_D0", d1, "GO_DEPTH", "STEP_1"), ("SYS_D1", d2, "STEP_1", "STEP_2"), ("SYS_D2", d3, "STEP_2", "STEP_3"), ("SYS_D3", d4, "STEP_3", "STEP_4")]:
        _mock_rule({"system_match": cur_sys, "match": trig, "steps": [
            {"tool_calls": [{"id": f"dp_{trig}", "name": "delegate_to_bot", "arguments": {"target_bot": next_bot["id"], "task": next_trig}}]},
            {"text": f"{cur_sys}: {{{{TOOL_RESULTS}}}}"},
        ]})
    conv_dep = c.post("/api/v1/conversations", headers=ah, json={"bot_id": d0["id"]}).json()
    st, evs, _ = _stream_post(c, f"{API}/conversations/{conv_dep['id']}/messages", ah, {"content": "GO_DEPTH"})
    assert st == 200
    assert "max_depth_exceeded" in "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")
    d_rows = c.get(f"/api/v1/conversations/{conv_dep['id']}/delegations", headers=ah).json()
    assert any(r["status"] == "failed" and "depth" in (r["error"] or "").lower() for r in d_rows), d_rows


def test_04_async_delegation_and_approval_inheritance(stack: dict[str, Any]) -> None:
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    worker = mk(ah, "AsyncWorker", system_prompt="SYS_ASYNC_WORKER", shell=True, policy="safe_reads_auto")
    boss = mk(ah, "AsyncBoss", system_prompt="SYS_ASYNC_BOSS", delegation=True)
    conv_async = c.post("/api/v1/conversations", headers=ah, json={"bot_id": boss["id"]}).json()

    _mock_rule({"system_match": "SYS_ASYNC_BOSS", "match": "QUEUE_ASYNC", "steps": [
        {"tool_calls": [{"id": "as1", "name": "delegate_to_bot", "arguments": {"target_bot": worker["id"], "task": "BG_TASK_SHELL", "mode": "async"}}]},
        {"text": "QUEUED: {{TOOL_RESULTS}}"},
    ]})
    _mock_rule({"system_match": "SYS_ASYNC_WORKER", "match": "BG_TASK_SHELL", "steps": [
        {"tool_calls": [{"id": "wsh1", "name": "shell_exec", "arguments": {"command": "echo nope"}}]},
        {"text": "ASYNC_DONE: {{TOOL_RESULTS}}"},
    ]})
    st, evs, _ = _stream_post(c, f"{API}/conversations/{conv_async['id']}/messages", ah, {"content": "QUEUE_ASYNC"})
    assert st == 200
    assert "queued" in "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token").lower()

    deadline = time.time() + 15.0
    async_row = None
    while time.time() < deadline:
        rows = c.get(f"/api/v1/conversations/{conv_async['id']}/delegations", headers=ah).json()
        if rows and rows[0]["status"] in ("completed", "failed", "timed_out"):
            async_row = rows[0]
            break
        time.sleep(0.2)
    assert async_row is not None and async_row["status"] == "completed", async_row
    assert async_row["target_conversation_id"] is not None
    assert "denied" in (async_row["response_text"] or "").lower() or "approval" in (async_row["response_text"] or "").lower(), async_row
    target_conv = c.get(f"/api/v1/conversations/{async_row['target_conversation_id']}", headers=ah).json()
    assert target_conv["kind"] == "chat" and "Handoff from AsyncBoss" in target_conv["title"], target_conv

    conv_sync_app = c.post("/api/v1/conversations", headers=ah, json={"bot_id": boss["id"]}).json()
    _mock_rule({"system_match": "SYS_ASYNC_BOSS", "match": "SYNC_NEEDS_APPROVAL", "steps": [
        {"tool_calls": [{"id": "sa1", "name": "delegate_to_bot", "arguments": {"target_bot": worker["id"], "task": "RUN_SHELL_APPROVED", "mode": "sync"}}]},
        {"text": "SYNC_APP_DONE: {{TOOL_RESULTS}}"},
    ]})
    _mock_rule({"system_match": "SYS_ASYNC_WORKER", "match": "RUN_SHELL_APPROVED", "steps": [
        {"tool_calls": [{"id": "sa_sh", "name": "shell_exec", "arguments": {"command": "echo M4_APPROVED_OK"}}]},
        {"text": "SHELL_OUT: {{TOOL_RESULTS}}"},
    ]})
    result_box: dict[str, Any] = {}
    def run_stream() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=60.0) as sc:
            result_box["res"] = _stream_post(sc, f"{API}/conversations/{conv_sync_app['id']}/messages", ah, {"content": "SYNC_NEEDS_APPROVAL"}, timeout=60.0)
    t = threading.Thread(target=run_stream)
    t.start()
    approval = _wait_for_approval(c, ah, conv_sync_app["id"], timeout=20.0)
    assert approval.get("bot_id") == worker["id"] and approval.get("bot_name") == "AsyncWorker", approval
    assert c.post(f"{API}/approvals/{approval['id']}/approve", headers=ah).status_code == 200
    t.join(timeout=30.0)
    assert not t.is_alive()
    st, evs, _ = result_box["res"]
    assert st == 200 and any(e["event"] == "tool_approval_required" for e in evs)
    assert "M4_APPROVED_OK" in "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")


def test_05_room_crud_isolation_and_legacy_conversations(stack: dict[str, Any]) -> None:
    c, ah, bh, mk = stack["client"], stack["admin_h"], stack["bob_h"], stack["mk_bot"]
    b1 = mk(ah, "RoomBot Alpha", system_prompt="SYS_ROOM_ALPHA")
    b2 = mk(ah, "RoomBot Beta", system_prompt="SYS_ROOM_BETA")
    b3 = mk(ah, "RoomBot Gamma", system_prompt="SYS_ROOM_GAMMA")
    bob_bot = mk(bh, "BobRoomBot", system_prompt="SYS_BOB_ROOM")

    assert c.post("/api/v1/rooms", headers=ah, json={"title": "TooFew", "bot_ids": [b1["id"]]}).status_code == 422
    assert c.post("/api/v1/rooms", headers=ah, json={"title": "DupIds", "bot_ids": [b1["id"], b1["id"]]}).status_code == 422
    assert c.post("/api/v1/rooms", headers=ah, json={"title": "BadTurns0", "bot_ids": [b1["id"], b2["id"]], "max_bot_turns": 0}).status_code == 422
    assert c.post("/api/v1/rooms", headers=ah, json={"title": "BadTurns11", "bot_ids": [b1["id"], b2["id"]], "max_bot_turns": 11}).status_code == 422
    assert c.post("/api/v1/rooms", headers=ah, json={"title": "CrossBot", "bot_ids": [b1["id"], bob_bot["id"]]}).status_code in (404, 422)
    assert c.post("/api/v1/rooms", headers=ah, json={"title": "BadCoord", "bot_ids": [b1["id"], b2["id"]], "routing_mode": "coordinator", "coordinator_bot_id": b3["id"]}).status_code == 422

    cr = c.post("/api/v1/rooms", headers=ah, json={
        "title": "QA War Room", "bot_ids": [b1["id"], b2["id"]],
        "room_instructions": "Be concise QA bots.",
        "routing_mode": "coordinator", "coordinator_bot_id": b1["id"], "max_bot_turns": 4,
    })
    assert cr.status_code in (200, 201), cr.text
    room = cr.json()
    rid = room["id"]
    assert room["kind"] == "room" and len(room["participants"]) == 2

    convs_default = c.get("/api/v1/conversations", headers=ah).json()
    assert all(cv["id"] != rid for cv in convs_default)
    assert all(cv["kind"] in ("chat", "routine") for cv in convs_default)
    assert any(cv["id"] == rid for cv in c.get("/api/v1/conversations?kind=room", headers=ah).json())
    assert c.post(f"/api/v1/conversations/{rid}/messages", headers=ah, json={"content": "hi"}).status_code == 400
    assert c.get(f"/api/v1/conversations/{rid}/messages", headers=ah).status_code == 200

    assert c.get(f"/api/v1/rooms/{rid}", headers=bh).status_code == 404
    assert c.patch(f"/api/v1/rooms/{rid}", headers=bh, json={"title": "Hacked"}).status_code == 404
    assert c.post(f"/api/v1/rooms/{rid}/participants", headers=bh, json={"bot_id": bob_bot["id"]}).status_code == 404
    assert c.delete(f"/api/v1/rooms/{rid}/participants/{b1['id']}", headers=bh).status_code == 404
    assert c.get(f"/api/v1/rooms/{rid}/messages", headers=bh).status_code == 404
    assert c.post(f"/api/v1/rooms/{rid}/messages", headers=bh, json={"content": "hi"}).status_code == 404
    assert c.post(f"/api/v1/rooms/{rid}/stop", headers=bh).status_code == 404
    assert c.delete(f"/api/v1/rooms/{rid}", headers=bh).status_code == 404
    assert all(r["id"] != rid for r in c.get("/api/v1/rooms", headers=bh).json())

    assert c.post(f"/api/v1/rooms/{rid}/participants", headers=ah, json={"bot_id": b1["id"]}).status_code == 409
    assert c.delete(f"/api/v1/rooms/{rid}/participants/{b1['id']}", headers=ah).status_code == 422
    assert c.post(f"/api/v1/rooms/{rid}/participants", headers=ah, json={"bot_id": b3["id"]}).status_code == 200

    assert c.delete(f"/api/v1/bots/{b1['id']}", headers=ah).status_code in (200, 204)
    room_after_del = c.get(f"/api/v1/rooms/{rid}", headers=ah).json()
    assert len(room_after_del["participants"]) == 2 and room_after_del["coordinator_bot_id"] == b2["id"]

    assert c.delete(f"/api/v1/bots/{b2['id']}", headers=ah).status_code in (200, 204)
    room_one = c.get(f"/api/v1/rooms/{rid}", headers=ah).json()
    assert len(room_one["participants"]) == 1 and room_one["coordinator_bot_id"] == b3["id"]
    assert c.get(f"/api/v1/rooms/{rid}/messages", headers=ah).status_code == 200
    assert c.post(f"/api/v1/rooms/{rid}/messages", headers=ah, json={"content": "hello"}).status_code == 400

    assert c.delete(f"/api/v1/rooms/{rid}", headers=ah).status_code == 204
    assert c.get(f"/api/v1/rooms/{rid}", headers=ah).status_code == 404


def test_06_room_mentions_routing_turn_cap_and_followups(stack: dict[str, Any]) -> None:
    """Updated for M5 leader routing (AC-14.11, AC-14.12, AC-14.15)."""
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    alpha = mk(ah, "Alpha", system_prompt="SYS_R_ALPHA")
    be = mk(ah, "Backend Engineer", system_prompt="SYS_R_BE")
    qa = mk(ah, "QA", system_prompt="SYS_R_QA")
    _mock_rule({"system_match": "SYS_R_ALPHA", "steps": [{"text": "ALPHA_SAID_HI"}]})
    _mock_rule({"system_match": "SYS_R_BE", "steps": [{"text": "BE_SAID_HI"}]})
    _mock_rule({"system_match": "SYS_R_QA", "steps": [{"text": "QA_SAID_HI"}]})

    # Legacy routing_mode='round_robin' is accepted and stored as 'leader' with first participant as leader
    room = c.post("/api/v1/rooms", headers=ah, json={"title": "Routing Lab", "bot_ids": [alpha["id"], be["id"], qa["id"]], "routing_mode": "round_robin", "max_bot_turns": 2}).json()
    rid = room["id"]
    assert room["routing_mode"] == "leader" and room["leader_bot_id"] == alpha["id"]

    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "Everyone check in"})
    assert st == 200
    assert [e["data"]["bot_name"] for e in evs if e["event"] == "turn_start"] == ["Alpha"]
    end_ev = [e["data"] for e in evs if e["event"] == "room_run_end"][-1]
    assert end_ev["turns_executed"] == 1 and end_ev["status"] == "completed"

    # Switching leader routes subsequent messages to QA
    assert c.patch(f"/api/v1/rooms/{rid}", headers=ah, json={"routing_mode": "coordinator", "coordinator_bot_id": qa["id"], "max_bot_turns": 5}).status_code == 200
    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "Status update?"})
    assert st == 200 and [e["data"]["bot_name"] for e in evs if e["event"] == "turn_start"] == ["QA"]

    # @mentions still route to leader (QA), which can involve mentioned members via assign_to_member
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    _mock_rule({
        "system_match": "SYS_R_QA",
        "has_tool": "assign_to_member",
        "steps": [
            {
                "tool_calls": [
                    {"id": "m1", "name": "assign_to_member", "arguments": {"bot": be["id"], "task": "Review BE"}},
                    {"id": "m2", "name": "assign_to_member", "arguments": {"bot": alpha["id"], "task": "Review Alpha"}},
                ]
            },
            {"text": "QA_ASSIGNED_MENTIONS"},
        ],
    })
    _mock_rule({"system_match": "SYS_R_BE", "steps": [{"text": "BE_SAID_HI"}]})
    _mock_rule({"system_match": "SYS_R_ALPHA", "steps": [{"text": "ALPHA_SAID_HI"}]})
    _mock_rule({"system_match": "SYS_R_QA", "not_has_tool": "assign_to_member", "steps": [{"text": "QA_FINAL_MENTION_SYNTHESIS"}]})

    msg = 'Please review @"Backend Engineer" and @alpha and @Alpha. Ignore bob@QA.com, @Alphabet, and `@QA`.\n```\n@QA should not fire\n```'
    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": msg})
    assert st == 200
    turns = [e["data"]["bot_name"] for e in evs if e["event"] == "turn_start"]
    assert turns == ["QA", "Backend Engineer", "Alpha", "QA"], turns

    msgs = c.get(f"/api/v1/rooms/{rid}/messages", headers=ah).json()
    bot_msgs = [m for m in msgs if m["role"] == "assistant"]
    assert len(bot_msgs) >= 3 and all(m.get("sender_bot_id") and m.get("sender_bot_name") for m in bot_msgs)


def test_07_room_stop_409_conflict_partial_error_and_reattach(stack: dict[str, Any]) -> None:
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    s1 = mk(ah, "SlowOne", system_prompt="SYS_SLOW1")
    s2 = mk(ah, "SlowTwo", system_prompt="SYS_SLOW2")
    room = c.post("/api/v1/rooms", headers=ah, json={"title": "Stop & Reattach", "bot_ids": [s1["id"], s2["id"]], "routing_mode": "round_robin", "max_bot_turns": 4}).json()
    rid = room["id"]

    _mock_rule({"system_match": "SYS_SLOW1", "steps": [{"text": "x", "chunks": [f"s{i} " for i in range(40)], "token_delay_s": 0.1}]})
    _mock_rule({"system_match": "SYS_SLOW2", "steps": [{"text": "SECOND_BOT_SHOULD_NOT_RUN"}]})

    stream_res: dict[str, Any] = {}
    def run_slow() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=30.0) as sc:
            stream_res["out"] = _stream_post(sc, f"{API}/rooms/{rid}/messages", ah, {"content": "GO_SLOW"}, timeout=30.0)
    t = threading.Thread(target=run_slow)
    t.start()
    time.sleep(0.6)

    assert c.post(f"{API}/rooms/{rid}/messages", headers=ah, json={"content": "CONCURRENT"}).status_code == 409

    reattach_ev_seen: list[Any] = []
    def attach_reader() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=15.0) as rc:
            with rc.stream("GET", f"{API}/rooms/{rid}/stream?after_seq=0", headers=ah, timeout=15.0) as r:
                reattach_ev_seen.append(r.status_code)
                reattach_ev_seen.append(_parse_sse(r.read().decode("utf-8", errors="replace")))
    tr = threading.Thread(target=attach_reader)
    tr.start()
    time.sleep(0.4)

    stop_r = c.post(f"{API}/rooms/{rid}/stop", headers=ah)
    assert stop_r.status_code == 200
    stop_body = stop_r.json()
    assert stop_body["stopped"] is True and stop_body["room_id"] == rid and "active_message_id" in stop_body

    t.join(timeout=10.0)
    tr.join(timeout=10.0)
    assert not t.is_alive()
    st, evs, _ = stream_res["out"]
    assert st == 200 and [e["data"]["bot_name"] for e in evs if e["event"] == "turn_start"] == ["SlowOne"]
    end_ev = [e["data"] for e in evs if e["event"] == "room_run_end"][-1]
    assert end_ev["stopped"] is True and end_ev["status"] == "stopped"
    assert reattach_ev_seen[0] == 200 and any(e["event"] == "turn_start" for e in reattach_ev_seen[1])

    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    _mock_rule({"system_match": "SYS_SLOW1", "steps": [{"text": "RECOVERED_ONE"}]})
    _mock_rule({"system_match": "SYS_SLOW2", "steps": [{"text": "RECOVERED_TWO"}]})
    st2, evs2, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "AFTER_STOP"})
    assert st2 == 200 and [e["data"]["bot_name"] for e in evs2 if e["event"] == "turn_start"] == ["SlowOne"]
    end_ev2 = [e["data"] for e in evs2 if e["event"] == "room_run_end"][-1]
    assert end_ev2["status"] == "completed" and end_ev2["stopped"] is False

    # Partial error in leader routing: leader assigns SlowTwo which 500s, then leader still writes final_answer
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    _mock_rule({
        "system_match": "SYS_SLOW1",
        "has_tool": "assign_to_member",
        "steps": [
            {"tool_calls": [{"id": "pe1", "name": "assign_to_member", "arguments": {"bot": s2["id"], "task": "BOOM_TASK"}}]},
            {"text": "ASSIGNED_BOOM"},
        ],
    })
    _mock_rule({"system_match": "SYS_SLOW2", "steps": [{"error_status": 500, "error_message": "Boom1"}]})
    _mock_rule({"system_match": "SYS_SLOW1", "not_has_tool": "assign_to_member", "steps": [{"text": "OK_DESPITE_BOOM"}]})
    st3, evs3, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "PARTIAL_ERR"})
    assert st3 == 200 and any(e["event"] == "error" for e in evs3)
    assert [e["data"] for e in evs3 if e["event"] == "room_run_end"][-1]["status"] == "partial_error"


def test_08_room_files_vision_delegation_and_approvals(stack: dict[str, Any]) -> None:
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    helper = mk(ah, "OutsideHelper", system_prompt="SYS_OUTSIDE_HELPER", delegation=False)
    rb1 = mk(ah, "VisionBot", system_prompt="SYS_VIS_BOT", delegation=True, shell=True, policy="safe_reads_auto")
    rb2 = mk(ah, "SilentBot", system_prompt="SYS_SILENT_BOT")
    room = c.post("/api/v1/rooms", headers=ah, json={"title": "Files & Tools Room", "bot_ids": [rb1["id"], rb2["id"]], "routing_mode": "round_robin"}).json()
    rid = room["id"]

    up = c.post("/api/v1/files", headers=ah, files={"file": ("pixel.png", TINY_PNG, "image/png")})
    assert up.status_code in (200, 201), up.text
    fid = up.json()["id"]
    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "@VisionBot [echo-request]", "file_ids": [fid]})
    assert st == 200
    txt = "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")
    assert '"has_image": true' in txt or '"has_image":true' in txt, txt

    _mock_rule({"system_match": "SYS_VIS_BOT", "match": "DEL_OUTSIDE", "steps": [
        {"tool_calls": [{"id": "ro1", "name": "delegate_to_bot", "arguments": {"target_bot": helper["id"], "task": "OUTSIDE_Q"}}]},
        {"text": "GOT_OUTSIDE: {{TOOL_RESULTS}}"},
    ]})
    _mock_rule({"system_match": "SYS_OUTSIDE_HELPER", "match": "OUTSIDE_Q", "steps": [{"text": "OUTSIDE_ANSWER_99"}]})
    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": "@VisionBot DEL_OUTSIDE"})
    assert st == 200 and "OUTSIDE_ANSWER_99" in "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")

    _mock_rule({"system_match": "SYS_VIS_BOT", "match": "ROOM_SHELL", "steps": [
        {"tool_calls": [{"id": "rsh1", "name": "shell_exec", "arguments": {"command": "echo ROOM_TOOL_OK"}}]},
        {"text": "ROOM_SH_DONE: {{TOOL_RESULTS}}"},
    ]})
    res_box: dict[str, Any] = {}
    def run_room_sh() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            res_box["out"] = _stream_post(sc, f"{API}/rooms/{rid}/messages", ah, {"content": "@VisionBot ROOM_SHELL"}, timeout=45.0)
    t = threading.Thread(target=run_room_sh)
    t.start()
    app = _wait_for_approval(c, ah, rid, timeout=20.0)
    assert app.get("bot_id") == rb1["id"] and app.get("bot_name") == "VisionBot", app
    assert c.post(f"{API}/approvals/{app['id']}/approve", headers=ah).status_code == 200
    t.join(timeout=30.0)
    st, evs, _ = res_box["out"]
    assert st == 200 and "ROOM_TOOL_OK" in "".join(e["data"].get("delta", e["data"].get("text", "")) for e in evs if e["event"] == "token")


def test_09_stop_cancels_sync_delegation_not_async_and_deny_path(stack: dict[str, Any]) -> None:
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    slow_tgt = mk(ah, "SlowSyncTarget", system_prompt="SYS_SLOW_SYNC_TGT", shell=True, policy="safe_reads_auto")
    async_tgt = mk(ah, "AsyncSafeTarget", system_prompt="SYS_ASYNC_SAFE_TGT")
    caller = mk(ah, "StopCaller", system_prompt="SYS_STOP_CALLER", delegation=True)

    # A) Deny interactive approval inside sync delegation
    conv_deny = c.post("/api/v1/conversations", headers=ah, json={"bot_id": caller["id"]}).json()
    _mock_rule({"system_match": "SYS_STOP_CALLER", "match": "SYNC_DENY", "steps": [
        {"tool_calls": [{"id": "sd1", "name": "delegate_to_bot", "arguments": {"target_bot": slow_tgt["id"], "task": "DENY_SHELL", "mode": "sync"}}]},
        {"text": "DENY_RES: {{TOOL_RESULTS}}"},
    ]})
    _mock_rule({"system_match": "SYS_SLOW_SYNC_TGT", "match": "DENY_SHELL", "steps": [
        {"tool_calls": [{"id": "sdsh", "name": "shell_exec", "arguments": {"command": "echo SHOULD_NOT_RUN"}}]},
        {"text": "AFTER_DENY: {{TOOL_RESULTS}}"},
    ]})
    box: dict[str, Any] = {}
    def run_deny() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            box["res"] = _stream_post(sc, f"{API}/conversations/{conv_deny['id']}/messages", ah, {"content": "SYNC_DENY"}, timeout=45.0)
    td = threading.Thread(target=run_deny)
    td.start()
    app = _wait_for_approval(c, ah, conv_deny["id"], timeout=20.0)
    assert c.post(f"{API}/approvals/{app['id']}/deny", headers=ah).status_code == 200
    td.join(timeout=30.0)
    st, evs, _ = box["res"]
    assert st == 200
    txt = "".join(e["data"].get("delta", "") for e in evs if e["event"] == "token")
    assert "SHOULD_NOT_RUN" not in txt and ("denied" in txt.lower() or "refused" in txt.lower()), txt

    # B) Stop cancels in-flight sync delegation (marked cancelled), queued async finishes independently
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    conv_stop = c.post("/api/v1/conversations", headers=ah, json={"bot_id": caller["id"]}).json()
    _mock_rule({"system_match": "SYS_STOP_CALLER", "match": "STOP_ME", "steps": [
        {"tool_calls": [{"id": "qa1", "name": "delegate_to_bot", "arguments": {"target_bot": async_tgt["id"], "task": "ASYNC_SURVIVE", "mode": "async"}}]},
        {"tool_calls": [{"id": "qs1", "name": "delegate_to_bot", "arguments": {"target_bot": slow_tgt["id"], "task": "SYNC_CANCEL_ME", "mode": "sync"}}]},
        {"text": "DONE: {{TOOL_RESULTS}}"},
    ]})
    _mock_rule({"system_match": "SYS_ASYNC_SAFE_TGT", "match": "ASYNC_SURVIVE", "steps": [{"delay_s": 1.2, "text": "SURVIVED_STOP_OK"}]})
    _mock_rule({"system_match": "SYS_SLOW_SYNC_TGT", "match": "SYNC_CANCEL_ME", "steps": [{"text": "x", "chunks": [f"w{i} " for i in range(60)], "token_delay_s": 0.1}]})

    stop_box: dict[str, Any] = {}
    def run_stop_conv() -> None:
        with httpx.Client(base_url=BASE_URL, timeout=45.0) as sc:
            stop_box["res"] = _stream_post(sc, f"{API}/conversations/{conv_stop['id']}/messages", ah, {"content": "STOP_ME"}, timeout=45.0)
    ts = threading.Thread(target=run_stop_conv)
    ts.start()

    # Wait until sync delegation appears running in DB
    deadline = time.time() + 10.0
    active_msg_id = None
    while time.time() < deadline:
        msgs = c.get(f"/api/v1/conversations/{conv_stop['id']}/messages", headers=ah).json()
        streaming = [m for m in msgs if m["role"] == "assistant" and m["status"] == "streaming"]
        dels = c.get(f"/api/v1/conversations/{conv_stop['id']}/delegations", headers=ah).json()
        if streaming and any(d["mode"] == "sync" and d["status"] == "running" for d in dels):
            active_msg_id = streaming[-1]["id"]
            break
        time.sleep(0.15)
    assert active_msg_id is not None, "Sync delegation never entered running state"
    sr = c.post(f"{API}/conversations/{conv_stop['id']}/messages/{active_msg_id}/stop", headers=ah)
    assert sr.status_code == 200, sr.text
    ts.join(timeout=15.0)
    assert not ts.is_alive()

    # Wait for async handoff to finish
    deadline2 = time.time() + 10.0
    while time.time() < deadline2:
        dels = c.get(f"/api/v1/conversations/{conv_stop['id']}/delegations", headers=ah).json()
        if all(d["status"] not in ("queued", "running") for d in dels):
            break
        time.sleep(0.2)
    dels = c.get(f"/api/v1/conversations/{conv_stop['id']}/delegations", headers=ah).json()
    sync_rows = [d for d in dels if d["mode"] == "sync"]
    async_rows = [d for d in dels if d["mode"] == "async"]
    assert sync_rows and sync_rows[0]["status"] == "cancelled", dels
    assert async_rows and async_rows[0]["status"] == "completed" and "SURVIVED_STOP_OK" in (async_rows[0]["response_text"] or ""), dels


def test_10_room_message_start_user_message_id_is_persisted_user_message(stack: dict[str, Any]) -> None:
    """BUG-M4-02 regression: every room SSE message_start carries the persisted user message id."""
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)
    c, ah, mk = stack["client"], stack["admin_h"], stack["mk_bot"]
    be = mk(ah, "Backend Engineer", system_prompt="SYS_ID_BE")
    qa = mk(ah, "QA", system_prompt="SYS_ID_QA")
    _mock_rule({"system_match": "SYS_ID_BE", "steps": [{"text": "BE_ROOM_REPLY"}]})
    _mock_rule({"system_match": "SYS_ID_QA", "steps": [{"text": "QA_ROOM_REPLY"}]})
    room = c.post("/api/v1/rooms", headers=ah, json={"title": "ID Contract Room", "bot_ids": [be["id"], qa["id"]], "routing_mode": "round_robin", "max_bot_turns": 2}).json()
    rid = room["id"]

    content = '@"Backend Engineer" please check'
    st, evs, _ = _stream_post(c, f"{API}/rooms/{rid}/messages", ah, {"content": content})
    assert st == 200
    starts = [e["data"] for e in evs if e["event"] == "message_start"]
    assert len(starts) >= 1, [e["event"] for e in evs]

    body = c.get(f"/api/v1/rooms/{rid}/messages", headers=ah).json()
    msgs = body if isinstance(body, list) else body.get("items", body.get("messages"))
    user_msgs = [m for m in msgs if m["role"] == "user" and m["content"] == content]
    assert len(user_msgs) == 1, msgs
    persisted_user_msg_id = user_msgs[0]["id"]
    assistant_ids = {m["id"] for m in msgs if m["role"] == "assistant"}

    for ms in starts:
        print(f"message_start message_id={ms['message_id']} user_message_id={ms.get('user_message_id')} persisted_user_msg_id={persisted_user_msg_id}")
        assert "user_message_id" in ms, ms
        assert ms["user_message_id"] != ms["message_id"], f"BUG-M4-02 collision: {ms}"
        assert ms["user_message_id"] == persisted_user_msg_id, f"user_message_id mismatch: {ms} vs {persisted_user_msg_id}"
        assert ms["message_id"] in assistant_ids, ms
    # Each bot turn has its own assistant message id.
    assert len({ms["message_id"] for ms in starts}) == len(starts)
