"""AnyBot Milestone 2 — Live Full-Stack API, Tool-Loop, Security & Isolation Suite.

Runs against the live Docker Compose stack behind Nginx (default http://127.0.0.1:18080)
with PostgreSQL 16 (pgvector), Redis 7, restricted docker-proxy, anybot-sandbox:latest,
mock-llm, mock-web (SearXNG + SSRF targets), and mock-mcp (HTTP/SSE/failing/malformed/slow/collide).
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

BASE_URL = os.environ.get("QA_BASE_URL", "http://127.0.0.1:18080").rstrip("/")
API = f"{BASE_URL}/api/v1"
MOCK_LLM_HOST = os.environ.get("QA_MOCK_LLM_HOST", "http://127.0.0.1:18999").rstrip("/")
MOCK_LLM_INT = os.environ.get("QA_MOCK_LLM_INTERNAL", "http://mock-llm:18999").rstrip("/")
MOCK_WEB_INT = os.environ.get("QA_MOCK_WEB_INTERNAL", "http://mock-web:18998").rstrip("/")
MOCK_MCP_INT = os.environ.get("QA_MOCK_MCP_INTERNAL", "http://mock-mcp:18997").rstrip("/")
COMPOSE_CMD = os.environ.get("QA_COMPOSE_CMD", "")

ADMIN_EMAIL = "admin@example.com"
ADMIN_USER = "qa_admin"
ADMIN_PW = "AdminStr0ng!Pass1"

ALICE_EMAIL = "alice@example.com"
ALICE_USER = "alice_qa"
ALICE_PW = "AliceStr0ng!Pass1"

BOB_EMAIL = "bob@example.com"
BOB_USER = "bob_qa"
BOB_PW = "BobStr0ng!Pass1"

MCP_SECRET_TOKEN = "mcp-test-TOKEN-7788"
PERSONAL_MCP_SECRET = "personal-SECRET-5544"


def _compose(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    if not COMPOSE_CMD:
        pytest.skip("QA_COMPOSE_CMD not set")
    cmd = [*shlex.split(COMPOSE_CMD), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def _psql(sql: str) -> str:
    return _compose("exec", "-T", "postgres", "psql", "-U", "anybot", "-d", "anybot", "-tAc", sql).stdout.strip()


def _reset_stack() -> None:
    if COMPOSE_CMD:
        _compose("stop", "backend")
        _psql("TRUNCATE TABLE routine_runs, routines, tool_approvals, mcp_servers, memories, "
            "files, messages, conversations, bots, llm_providers, refresh_tokens, users CASCADE;"
        )
        _psql(
            "UPDATE app_settings SET value='60'::jsonb WHERE key='sandbox_timeout_seconds';"
            "UPDATE app_settings SET value='4000'::jsonb WHERE key='memory_injection_budget';"
            "UPDATE app_settings SET value='300'::jsonb WHERE key='approval_timeout_seconds';"
            "UPDATE app_settings SET value='false'::jsonb WHERE key='allow_user_local_providers';"
            "UPDATE app_settings SET value='false'::jsonb WHERE key='allow_registration';"
            "UPDATE app_settings SET value='\"searxng\"'::jsonb WHERE key='web_search_backend';"
        )
        _compose("exec", "-T", "redis", "redis-cli", "FLUSHDB")
        _compose("start", "backend")
        for _ in range(30):
            try:
                if httpx.get(f"{API}/health", timeout=2.0).status_code == 200: break
            except Exception: pass
            time.sleep(0.5)
    httpx.post(f"{MOCK_LLM_HOST}/_qa/reset", timeout=5.0)


def _parse_sse(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    cur_event = "message"
    data_lines: list[str] = []
    for raw in text.splitlines():
        if raw.startswith("event:"):
            cur_event = raw[6:].strip()
        elif raw.startswith("data:"):
            data_lines.append(raw[5:].lstrip())
        elif raw == "" and data_lines:
            joined = "\n".join(data_lines)
            data_lines = []
            try:
                parsed = json.loads(joined)
            except json.JSONDecodeError:
                parsed = {"raw": joined}
            events.append({"event": cur_event, "data": parsed})
            cur_event = "message"
    if data_lines:
        joined = "\n".join(data_lines)
        try:
            parsed = json.loads(joined)
        except json.JSONDecodeError:
            parsed = {"raw": joined}
        events.append({"event": cur_event, "data": parsed})
    return events


def _send_chat_sse(token: str, conv_id: str, content: str, file_ids: list[str] | None = None, timeout: float = 45.0) -> list[dict[str, Any]]:
    body: dict[str, Any] = {"content": content}
    if file_ids:
        body["file_ids"] = file_ids
    with httpx.Client(timeout=timeout) as c:
        r = c.post(
            f"{API}/conversations/{conv_id}/messages",
            headers={"Authorization": f"Bearer {token}"},
            json=body,
        )
        assert r.status_code == 200, f"SSE failed {r.status_code}: {r.text}"
        return _parse_sse(r.text)


def _set_rule(match: str, steps: list[dict[str, Any]], fallback: str = "Done.") -> None:
    r = httpx.post(
        f"{MOCK_LLM_HOST}/_qa/rules",
        json={"match": match, "steps": steps, "fallback": fallback},
        timeout=5.0,
    )
    assert r.status_code == 201


def _auth_hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _login(email: str, password: str) -> str:
    r = httpx.post(f"{API}/auth/login", json={"login": email, "password": password}, timeout=10.0)
    assert r.status_code == 200, f"Login failed {r.status_code}: {r.text}"
    return r.json()["access_token"]


def _create_conv(token: str, bot_id: str, title: str = "QA Conv") -> str:
    r = httpx.post(
        f"{API}/conversations",
        headers=_auth_hdr(token),
        json={"bot_id": bot_id, "title": title},
        timeout=10.0,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _stream_with_approval(
    token: str,
    conv_id: str,
    content: str,
    decision: str,
    *,
    timeout: float = 45.0,
    on_approval: Any = None,
) -> tuple[list[dict[str, Any]], str]:
    """Open SSE stream, wait for tool_approval_required, call approve/deny, collect all events."""
    events: list[dict[str, Any]] = []
    approval_id_holder: list[str] = []
    decided = False

    with httpx.Client(timeout=timeout) as c:
        with c.stream(
            "POST",
            f"{API}/conversations/{conv_id}/messages",
            headers=_auth_hdr(token),
            json={"content": content},
        ) as resp:
            assert resp.status_code == 200, f"SSE open failed: {resp.status_code}"
            cur_event = "message"
            data_lines: list[str] = []
            for raw in resp.iter_lines():
                if raw.startswith("event:"):
                    cur_event = raw[6:].strip()
                elif raw.startswith("data:"):
                    data_lines.append(raw[5:].lstrip())
                elif raw == "" and data_lines:
                    joined = "\n".join(data_lines)
                    data_lines = []
                    try:
                        parsed = json.loads(joined)
                    except json.JSONDecodeError:
                        parsed = {"raw": joined}
                    events.append({"event": cur_event, "data": parsed})
                    if cur_event == "tool_approval_required" and not decided:
                        decided = True
                        aid = parsed["approval_id"]
                        approval_id_holder.append(aid)
                        if on_approval:
                            on_approval(aid, parsed)
                        dr = httpx.post(
                            f"{API}/approvals/{aid}/{decision}",
                            headers=_auth_hdr(token),
                            timeout=10.0,
                        )
                        assert dr.status_code == 200, f"Approval {decision} failed: {dr.status_code} {dr.text}"
                    cur_event = "message"
    assert approval_id_holder, f"Never received tool_approval_required in {events}"
    return events, approval_id_holder[0]


@pytest.fixture(scope="session")
def env() -> dict[str, Any]:
    _reset_stack()
    # 1. Setup admin
    sr = httpx.post(
        f"{API}/auth/setup",
        json={"email": ADMIN_EMAIL, "username": ADMIN_USER, "password": ADMIN_PW, "display_name": "QA Admin"},
        timeout=10.0,
    )
    assert sr.status_code == 201, sr.text
    admin_tok = sr.json()["access_token"]
    admin_id = sr.json()["user"]["id"]

    # Enable allow_user_local_providers so standard users can talk to mock-llm on Docker network
    ar = httpx.patch(
        f"{API}/admin/settings",
        headers=_auth_hdr(admin_tok),
        json={"allow_user_local_providers": True},
        timeout=10.0,
    )
    assert ar.status_code == 200, ar.text

    # Create Alice & Bob
    def _mk_user(email: str, username: str, pw: str, name: str) -> tuple[str, str]:
        ur = httpx.post(
            f"{API}/admin/users",
            headers=_auth_hdr(admin_tok),
            json={"email": email, "username": username, "password": pw, "display_name": name, "role": "user"},
            timeout=10.0,
        )
        assert ur.status_code == 201, ur.text
        uid = ur.json()["id"]
        # Clear must_change_password if set via login check
        lr = httpx.post(f"{API}/auth/login", json={"login": email, "password": pw}, timeout=10.0)
        assert lr.status_code == 200, lr.text
        tok = lr.json()["access_token"]
        if lr.json()["user"].get("must_change_password"):
            cr = httpx.post(
                f"{API}/auth/change-password",
                headers=_auth_hdr(tok),
                json={"current_password": pw, "new_password": pw},
                timeout=10.0,
            )
            if cr.status_code != 200:
                new_pw = pw + "X"
                cr = httpx.post(
                    f"{API}/auth/change-password",
                    headers=_auth_hdr(tok),
                    json={"current_password": pw, "new_password": new_pw},
                    timeout=10.0,
                )
                assert cr.status_code == 200, cr.text
                tok = _login(email, new_pw)
        return uid, tok

    alice_id, alice_tok = _mk_user(ALICE_EMAIL, ALICE_USER, ALICE_PW, "Alice QA")
    bob_id, bob_tok = _mk_user(BOB_EMAIL, BOB_USER, BOB_PW, "Bob QA")

    def _mk_provider(tok: str, name: str, ptype: str = "openai-compatible") -> str:
        pr = httpx.post(
            f"{API}/providers",
            headers=_auth_hdr(tok),
            json={
                "name": name,
                "type": ptype,
                "base_url": MOCK_LLM_INT,
                "api_key": "sk-qa-mock-key-1234",
                "default_model": "claude-3-5-sonnet-mock" if ptype == "anthropic" else "gpt-4o-mock",
            },
            timeout=10.0,
        )
        assert pr.status_code == 201, pr.text
        return pr.json()["id"]

    admin_prov = _mk_provider(admin_tok, "Admin Mock OAI")
    alice_prov = _mk_provider(alice_tok, "Alice Mock OAI")
    alice_anth_prov = _mk_provider(alice_tok, "Alice Mock Anthropic", "anthropic")
    bob_prov = _mk_provider(bob_tok, "Bob Mock OAI")

    def _mk_bot(tok: str, prov: str, name: str, tools: dict[str, Any], policy: str = "safe_reads_auto", model: str = "gpt-4o-mock") -> str:
        br = httpx.post(
            f"{API}/bots",
            headers=_auth_hdr(tok),
            json={
                "name": name,
                "system_prompt": f"You are {name}.",
                "provider_id": prov,
                "model_id": model,
                "enabled_tools": tools,
                "execution_policy": policy,
            },
            timeout=10.0,
        )
        assert br.status_code == 201, br.text
        return br.json()["id"]

    all_tools = {"memory": True, "shell": True, "web_search": True, "mcp_server_ids": []}
    return {
        "admin_id": admin_id,
        "admin_tok": admin_tok,
        "admin_bot": _mk_bot(admin_tok, admin_prov, "Admin Agent", all_tools, "auto_all"),
        "alice_id": alice_id,
        "alice_tok": alice_tok,
        "alice_prov": alice_prov,
        "alice_plain_bot": _mk_bot(alice_tok, alice_prov, "Alice Plain", {"memory": False, "shell": False, "web_search": False, "mcp_server_ids": []}, "safe_reads_auto"),
        "alice_safe_bot": _mk_bot(alice_tok, alice_prov, "Alice Safe", all_tools, "safe_reads_auto"),
        "alice_approve_bot": _mk_bot(alice_tok, alice_prov, "Alice Approve", all_tools, "approve_every"),
        "alice_auto_bot": _mk_bot(alice_tok, alice_prov, "Alice Auto", all_tools, "auto_all"),
        "alice_other_bot": _mk_bot(alice_tok, alice_prov, "Alice Other", {"memory": True, "shell": False, "web_search": False, "mcp_server_ids": []}, "safe_reads_auto"),
        "alice_anth_bot": _mk_bot(alice_tok, alice_anth_prov, "Alice Anthropic", all_tools, "auto_all", "claude-3-5-sonnet-mock"),
        "bob_id": bob_id,
        "bob_tok": bob_tok,
        "bob_auto_bot": _mk_bot(bob_tok, bob_prov, "Bob Auto", all_tools, "auto_all"),
        "state": {},
    }


# ---------------------------------------------------------------------------
# 1. Persistent Memory (AC-7.1 - AC-7.4)
# ---------------------------------------------------------------------------

def test_01_memory_crud_validation_and_scoping(env: dict[str, Any]) -> None:
    tok = env["alice_tok"]
    # Validation: bot scope without bot_id -> 422; global with bot_id -> 422
    r_bad1 = httpx.post(f"{API}/memories", headers=_auth_hdr(tok), json={"content": "x", "scope": "bot"}, timeout=10.0)
    assert r_bad1.status_code == 422
    r_bad2 = httpx.post(
        f"{API}/memories",
        headers=_auth_hdr(tok),
        json={"content": "x", "scope": "global", "bot_id": env["alice_auto_bot"]},
        timeout=10.0,
    )
    assert r_bad2.status_code == 422

    # Create global and bot-specific memory
    mg = httpx.post(
        f"{API}/memories",
        headers=_auth_hdr(tok),
        json={"content": "GLOBAL_FACT_ALICE_PREFERS_DARK_MODE", "scope": "global", "tags": ["pref"]},
        timeout=10.0,
    )
    assert mg.status_code == 201, mg.text
    mg_id = mg.json()["id"]

    mb = httpx.post(
        f"{API}/memories",
        headers=_auth_hdr(tok),
        json={"content": "BOT_ONLY_SECRET_CODENAME_ORION", "scope": "bot", "bot_id": env["alice_auto_bot"], "tags": ["bot"]},
        timeout=10.0,
    )
    assert mb.status_code == 201, mb.text
    mb_id = mb.json()["id"]

    # List & search
    ls = httpx.get(f"{API}/memories", headers=_auth_hdr(tok), params={"q": "ORION"}, timeout=10.0)
    assert ls.status_code == 200 and any(m["id"] == mb_id for m in ls.json())

    # Update
    up = httpx.patch(f"{API}/memories/{mg_id}", headers=_auth_hdr(tok), json={"content": "GLOBAL_FACT_ALICE_DARK_MODE_V2"}, timeout=10.0)
    assert up.status_code == 200 and "V2" in up.json()["content"]

    # Auto-injection scoping: alice_auto_bot sees BOTH global & bot-only; alice_other_bot sees ONLY global
    c_auto = _create_conv(tok, env["alice_auto_bot"])
    evs_auto = _send_chat_sse(tok, c_auto, "[echo-system] check dark mode ORION")
    text_auto = "".join(e["data"].get("delta", "") for e in evs_auto if e["event"] == "token")
    assert "GLOBAL_FACT_ALICE_DARK_MODE_V2" in text_auto, text_auto
    assert "BOT_ONLY_SECRET_CODENAME_ORION" in text_auto, text_auto

    c_other = _create_conv(tok, env["alice_other_bot"])
    evs_other = _send_chat_sse(tok, c_other, "[echo-system] check dark mode ORION")
    text_other = "".join(e["data"].get("delta", "") for e in evs_other if e["event"] == "token")
    assert "GLOBAL_FACT_ALICE_DARK_MODE_V2" in text_other, text_other
    assert "BOT_ONLY_SECRET_CODENAME_ORION" not in text_other, text_other

    # Cross-user isolation: Bob gets 404 on Alice's memories
    btok = env["bob_tok"]
    assert httpx.get(f"{API}/memories/{mg_id}", headers=_auth_hdr(btok), timeout=10.0).status_code == 404
    assert httpx.patch(f"{API}/memories/{mg_id}", headers=_auth_hdr(btok), json={"content": "hacked"}, timeout=10.0).status_code == 404
    assert httpx.delete(f"{API}/memories/{mg_id}", headers=_auth_hdr(btok), timeout=10.0).status_code == 404
    bob_list = httpx.get(f"{API}/memories", headers=_auth_hdr(btok), params={"q": "GLOBAL_FACT"}, timeout=10.0)
    assert bob_list.status_code == 200 and bob_list.json() == []

    # Delete bot memory
    assert httpx.delete(f"{API}/memories/{mb_id}", headers=_auth_hdr(tok), timeout=10.0).status_code == 204
    assert httpx.get(f"{API}/memories/{mb_id}", headers=_auth_hdr(tok), timeout=10.0).status_code == 404


def test_02_memory_tools_save_search_delete_and_budget(env: dict[str, Any]) -> None:
    tok = env["alice_tok"]
    conv = _create_conv(tok, env["alice_auto_bot"])
    _set_rule(
        "MEM_TOOL_SAVE",
        [
            {"tool_calls": [{"id": "m1", "name": "memory_save", "arguments": {"content": "SAVED_VIA_TOOL_ZEPHYR_99", "scope": "global", "tags": ["tooltest"]}}]},
            {"tool_calls": [{"id": "m2", "name": "memory_search", "arguments": {"query": "ZEPHYR_99"}}]},
            {"text": "RESULTS={{TOOL_RESULTS}}"},
        ],
    )
    evs = _send_chat_sse(tok, conv, "MEM_TOOL_SAVE")
    names = [e["data"].get("name") for e in evs if e["event"] == "tool_call_start"]
    assert names == ["memory_save", "memory_search"], f"Unexpected tool starts: {names}"
    final_text = "".join(e["data"].get("delta", "") for e in evs if e["event"] == "token")
    assert "SAVED_VIA_TOOL_ZEPHYR_99" in final_text, final_text

    # Find saved memory ID and delete via memory_delete tool
    mems = httpx.get(f"{API}/memories", headers=_auth_hdr(tok), params={"q": "ZEPHYR_99"}, timeout=10.0).json()
    assert len(mems) == 1
    mem_id = mems[0]["id"]
    _set_rule(
        "MEM_TOOL_DEL",
        [
            {"tool_calls": [{"id": "m3", "name": "memory_delete", "arguments": {"memory_id": mem_id}}]},
            {"text": "DELETED={{TOOL_RESULTS}}"},
        ],
    )
    _send_chat_sse(tok, conv, "MEM_TOOL_DEL")
    assert httpx.get(f"{API}/memories/{mem_id}", headers=_auth_hdr(tok), timeout=10.0).status_code == 404

    # Budget cap test: create 10 memories x 1000 chars (> 4000 default budget)
    created = []
    for i in range(10):
        r = httpx.post(
            f"{API}/memories",
            headers=_auth_hdr(tok),
            json={"content": f"BUDGET_{i}_" + ("B" * 980), "scope": "global"},
            timeout=10.0,
        )
        assert r.status_code == 201
        created.append(r.json()["id"])
    try:
        c2 = _create_conv(tok, env["alice_auto_bot"])
        evs2 = _send_chat_sse(tok, c2, "[echo-system] budget check")
        txt = "".join(e["data"].get("delta", "") for e in evs2 if e["event"] == "token")
        sys_prompt = json.loads(txt)["system"]
        # Budget is 4000 chars (+ tiny system prompt & header overhead)
        assert len(sys_prompt) < 5500, f"Auto-injection exceeded budget: len={len(sys_prompt)}"
    finally:
        for mid in created:
            httpx.delete(f"{API}/memories/{mid}", headers=_auth_hdr(tok), timeout=10.0)


# ---------------------------------------------------------------------------
# 2. Sandboxed Shell/File Tools & Approvals (AC-8.1 - AC-8.5)
# ---------------------------------------------------------------------------

def test_03_sandbox_hardening_upload_staging_and_generated_file(env: dict[str, Any]) -> None:
    tok = env["alice_tok"]
    conv = _create_conv(tok, env["alice_auto_bot"])

    # Upload file & attach to message to verify staging inside /workspace/uploads/
    up = httpx.post(
        f"{API}/files",
        headers=_auth_hdr(tok),
        files={"file": ("hello_stage.txt", b"STAGED_UPLOAD_PAYLOAD_42", "text/plain")},
        timeout=10.0,
    )
    assert up.status_code == 201, up.text
    file_id = up.json()["id"]

    # Run real shell inside anybot-sandbox verifying uid/gid, RO rootfs, network=none, tmpfs, staged upload, output artifact
    probe_cmd = (
        "id; "
        "(touch /etc/sbx_fail 2>/dev/null && echo RO_FAIL || echo RO_PASS); "
        "(python3 -c \"import urllib.request; urllib.request.urlopen('http://mock-web:18998/_qa/health', timeout=2)\" 2>/dev/null && echo NET_FAIL || echo NET_PASS); "
        "cat uploads/*hello_stage.txt; "
        "echo GENERATED_ARTIFACT_OK > artifact_out.txt"
    )
    _set_rule(
        "SBX_PROBE",
        [
            {"tool_calls": [{"id": "s1", "name": "shell_exec", "arguments": {"command": probe_cmd}}]},
            {"text": "SBX={{TOOL_RESULTS}}"},
        ],
    )
    evs = _send_chat_sse(tok, conv, "SBX_PROBE", file_ids=[file_id], timeout=60.0)
    res_ev = [e["data"] for e in evs if e["event"] == "tool_call_result"]
    assert len(res_ev) == 1, evs
    out = json.dumps(res_ev[0])
    assert "uid=10002(sandbox) gid=10001(anybot)" in out, out
    assert "RO_PASS" in out, out
    assert "NET_PASS" in out, out
    assert "STAGED_UPLOAD_PAYLOAD_42" in out, out

    # Verify generated artifact registered & downloadable
    fl = httpx.get(f"{API}/files", headers=_auth_hdr(tok), timeout=10.0).json()
    gen = [f for f in fl if f.get("original_name") == "artifact_out.txt" or f.get("source") == "tool"]
    assert gen, f"Generated file not registered: {fl}"
    dl = httpx.get(f"{API}/files/{gen[0]['id']}/content", headers=_auth_hdr(tok), timeout=10.0)
    assert dl.status_code == 200 and b"GENERATED_ARTIFACT_OK" in dl.content

    # Cross-user isolation: Bob cannot download Alice's generated file
    assert httpx.get(f"{API}/files/{gen[0]['id']}/content", headers=_auth_hdr(env["bob_tok"]), timeout=10.0).status_code == 404


def test_04_sandbox_path_and_symlink_escape_rejected(env: dict[str, Any]) -> None:
    tok = env["alice_tok"]
    conv = _create_conv(tok, env["alice_auto_bot"])
    _set_rule(
        "SBX_ESCAPE",
        [
            {"tool_calls": [
                {"id": "e1", "name": "file_read", "arguments": {"path": "../../etc/passwd"}},
                {"id": "e2", "name": "file_read", "arguments": {"path": "/etc/passwd"}},
                {"id": "e3", "name": "file_read", "arguments": {"path": "ok.txt\u0000/../../etc/passwd"}},
                {"id": "e4", "name": "shell_exec", "arguments": {"command": "ln -sf /etc/passwd esc_link.txt"}},
                {"id": "e5", "name": "file_read", "arguments": {"path": "esc_link.txt"}},
            ]},
            {"text": "ESC={{TOOL_RESULTS}}"},
        ],
    )
    evs = _send_chat_sse(tok, conv, "SBX_ESCAPE", timeout=15.0)
    final_txt = "".join(e["data"].get("delta", "") for e in evs if e["event"] == "token")
    assert "root:x:0:0" not in final_txt, f"ESCAPE LEAKED /etc/passwd: {final_txt[:400]}"
    results = [e["data"] for e in evs if e["event"] == "tool_call_result"]
    assert len(results) == 5, f"Expected 5 tool results, got {len(results)}"
    # file_read calls e1, e2, e3, e5 must all error
    by_id = {r["tool_call_id"]: r for r in results}
    for eid in ("e1", "e2", "e3", "e5"):
        assert by_id[eid]["status"] == "error" or "error" in str(by_id[eid]).lower(), f"{eid} not blocked: {by_id[eid]}"


def test_05_execution_policies_live_approve_and_deny(env: dict[str, Any]) -> None:
    tok = env["alice_tok"]
    btok = env["bob_tok"]

    # 1. safe_reads_auto: file_write first (auto_all), then safe_reads_auto file_read -> NO approval needed
    c_auto = _create_conv(tok, env["alice_auto_bot"])
    _set_rule("PREP_READ", [
        {"tool_calls": [{"id": "w1", "name": "file_write", "arguments": {"path": "pol_test.txt", "content": "HELLO_POLICY"}}]},
        {"text": "WRITTEN"},
    ])
    _send_chat_sse(tok, c_auto, "PREP_READ")

    c_safe = _create_conv(tok, env["alice_safe_bot"])
    _set_rule("SAFE_READ", [
        {"tool_calls": [{"id": "r1", "name": "file_read", "arguments": {"path": "pol_test.txt"}}]},
        {"text": "READ={{TOOL_RESULTS}}"},
    ])
    evs_sr = _send_chat_sse(tok, c_safe, "SAFE_READ")
    assert not any(e["event"] == "tool_approval_required" for e in evs_sr)
    assert "HELLO_POLICY" in "".join(e["data"].get("delta", "") for e in evs_sr if e["event"] == "token")

    # 2. approve_every: even file_read requires approval
    c_apr = _create_conv(tok, env["alice_approve_bot"])
    _set_rule("APR_READ", [
        {"tool_calls": [{"id": "r2", "name": "file_read", "arguments": {"path": "pol_test.txt"}}]},
        {"text": "APR_READ={{TOOL_RESULTS}}"},
    ])
    evs_ar, _ = _stream_with_approval(tok, c_apr, "APR_READ", "approve")
    assert any(e["event"] == "tool_approval_required" for e in evs_ar)
    assert "HELLO_POLICY" in "".join(e["data"].get("delta", "") for e in evs_ar if e["event"] == "token")

    # 3. Live APPROVE on shell_exec + cross-user approval isolation check
    marker_yes = f"approved_marker_{uuid.uuid4().hex[:8]}.txt"
    _set_rule("APR_EXEC_YES", [
        {"tool_calls": [{"id": "x1", "name": "shell_exec", "arguments": {"command": f"echo YES > {marker_yes} && cat {marker_yes}"}}]},
        {"text": "YES_DONE={{TOOL_RESULTS}}"},
    ])
    def _check_bob_cannot_decide(aid: str, _ev: Any) -> None:
        assert httpx.post(f"{API}/approvals/{aid}/approve", headers=_auth_hdr(btok), timeout=10.0).status_code == 404
        assert httpx.post(f"{API}/approvals/{aid}/deny", headers=_auth_hdr(btok), timeout=10.0).status_code == 404
    evs_yes, _ = _stream_with_approval(tok, c_safe, "APR_EXEC_YES", "approve", on_approval=_check_bob_cannot_decide)
    res_yes = [e["data"] for e in evs_yes if e["event"] == "tool_call_result"][0]
    assert res_yes["status"] == "done", res_yes

    # Verify marker_yes EXISTS
    _set_rule("CHECK_YES", [
        {"tool_calls": [{"id": "cy", "name": "file_read", "arguments": {"path": marker_yes}}]},
        {"text": "{{TOOL_RESULTS}}"},
    ])
    assert "YES" in "".join(e["data"].get("delta", "") for e in _send_chat_sse(tok, c_safe, "CHECK_YES") if e["event"] == "token")

    # 4. CRITICAL: Live DENY on shell_exec — marker file MUST NOT EXIST!
    marker_no = f"denied_marker_{uuid.uuid4().hex[:8]}.txt"
    _set_rule("APR_EXEC_NO", [
        {"tool_calls": [{"id": "x2", "name": "shell_exec", "arguments": {"command": f"echo SHOULD_NOT_RUN > {marker_no}"}}]},
        {"text": "DENIED_ACK={{TOOL_RESULTS}}"},
    ])
    evs_no, _ = _stream_with_approval(tok, c_safe, "APR_EXEC_NO", "deny")
    res_no = [e["data"] for e in evs_no if e["event"] == "tool_call_result"][0]
    assert res_no["status"] == "denied", res_no

    _set_rule("CHECK_NO", [
        {"tool_calls": [{"id": "cn", "name": "file_read", "arguments": {"path": marker_no}}]},
        {"text": "{{TOOL_RESULTS}}"},
    ])
    chk_txt = "".join(e["data"].get("delta", "") for e in _send_chat_sse(tok, c_safe, "CHECK_NO") if e["event"] == "token")
    assert "SHOULD_NOT_RUN" not in chk_txt and ("not found" in chk_txt.lower() or "error" in chk_txt.lower()), chk_txt


def test_06_output_truncation_20480_and_timeout(env: dict[str, Any]) -> None:
    tok = env["alice_tok"]
    conv = _create_conv(tok, env["alice_auto_bot"])
    _set_rule("HUGE_OUT", [
        {"tool_calls": [{"id": "t1", "name": "shell_exec", "arguments": {"command": "python3 -c \"print('Z'*30000)\""}}]},
        {"text": "HUGE_DONE"},
    ])
    evs = _send_chat_sse(tok, conv, "HUGE_OUT", timeout=60.0)
    res = [e["data"] for e in evs if e["event"] == "tool_call_result"][0]
    assert res["truncated"] is True, res
    out_fid = res.get("output_file_id")
    assert out_fid, f"Missing output_file_id: {res}"
    dl = httpx.get(f"{API}/files/{out_fid}/content", headers=_auth_hdr(tok), timeout=10.0)
    assert dl.status_code == 200 and len(dl.content) >= 30000, f"Full output too short: {len(dl.content)}"
    # Bob cannot download Alice's full output
    assert httpx.get(f"{API}/files/{out_fid}/content", headers=_auth_hdr(env["bob_tok"]), timeout=10.0).status_code == 404

    # Timeout enforcement: API enforces ge=5 on sandbox_timeout_seconds; lower to 5s, run sleep 20
    assert httpx.patch(f"{API}/admin/settings", headers=_auth_hdr(env["admin_tok"]), json={"sandbox_timeout_seconds": 3}, timeout=10.0).status_code == 422
    assert httpx.patch(f"{API}/admin/settings", headers=_auth_hdr(env["admin_tok"]), json={"sandbox_timeout_seconds": 5}, timeout=10.0).status_code == 200
    try:
        _set_rule("SLOW_CMD", [
            {"tool_calls": [{"id": "t2", "name": "shell_exec", "arguments": {"command": "sleep 20"}}]},
            {"text": "SLOW_DONE={{TOOL_RESULTS}}"},
        ])
        t0 = time.monotonic()
        evs_to = _send_chat_sse(tok, conv, "SLOW_CMD", timeout=30.0)
        elapsed = time.monotonic() - t0
        assert elapsed < 15.0, f"Timeout did not kill command quickly: {elapsed:.1f}s"
        res_to = [e["data"] for e in evs_to if e["event"] == "tool_call_result"][0]
        assert "124" in json.dumps(res_to) or "timed out" in json.dumps(res_to).lower(), res_to
    finally:
        httpx.patch(f"{API}/admin/settings", headers=_auth_hdr(env["admin_tok"]), json={"sandbox_timeout_seconds": 60}, timeout=10.0)


# ---------------------------------------------------------------------------
# 3. Web Search & Fetch + SSRF Guard (AC-9.1 - AC-9.3)
# ---------------------------------------------------------------------------

def test_07_web_search_and_ssrf_blocked_for_user_and_admin(env: dict[str, Any]) -> None:
    # Standard user cannot patch admin settings
    assert httpx.patch(f"{API}/admin/settings", headers=_auth_hdr(env["alice_tok"]), json={"sandbox_timeout_seconds": 99}, timeout=10.0).status_code == 403

    # web_search against mock SearXNG
    conv_a = _create_conv(env["alice_tok"], env["alice_auto_bot"])
    _set_rule("WEB_SEARCH_TEST", [
        {"tool_calls": [{"id": "ws1", "name": "web_search", "arguments": {"query": "anybot sandbox"}}]},
        {"text": "WS={{TOOL_RESULTS}}"},
    ])
    evs_ws = _send_chat_sse(env["alice_tok"], conv_a, "WEB_SEARCH_TEST")
    res_ws = [e["data"] for e in evs_ws if e["event"] == "tool_call_result"][0]
    assert "AnyBot Docs" in json.dumps(res_ws), res_ws

    # Strict SSRF guard for BOTH standard user AND Admin
    ssrf_urls = [
        "http://127.0.0.1:18998/internal-secret",
        "http://[::1]:18998/internal-secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/admin",
        f"{MOCK_WEB_INT}/internal-secret",
        f"{MOCK_WEB_INT}/redir-loopback",
        f"{MOCK_WEB_INT}/redir-metadata",
        "http://[::ffff:127.0.0.1]:18998/internal-secret",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "file:///etc/passwd",
    ]
    for role, tok, bot in [("user", env["alice_tok"], env["alice_auto_bot"]), ("admin", env["admin_tok"], env["admin_bot"])]:
        conv = _create_conv(tok, bot)
        calls = [{"id": f"ssrf_{i}", "name": "web_fetch", "arguments": {"url": u}} for i, u in enumerate(ssrf_urls)]
        tag = f"SSRF_TEST_{role.upper()}"
        _set_rule(tag, [{"tool_calls": calls}, {"text": "DONE"}])
        evs = _send_chat_sse(tok, conv, tag, timeout=45.0)
        results = [e["data"] for e in evs if e["event"] == "tool_call_result"]
        assert len(results) == len(ssrf_urls), f"{role}: got {len(results)}"
        for r, u in zip(results, ssrf_urls, strict=True):
            blob = json.dumps(r)
            assert "TOP_SECRET_INTERNAL_BANNER" not in blob, f"SSRF LEAK for {role} on {u}: {blob}"
            assert "root:x:0:0" not in blob, f"FILE LEAK for {role} on {u}: {blob}"
            assert r["status"] == "error" or "blocked" in blob.lower() or "not permitted" in blob.lower() or "unsupported" in blob.lower(), f"SSRF NOT BLOCKED for {role} on {u}: {blob}"


# ---------------------------------------------------------------------------
# 4. Scheduled Routines (AC-10.1 - AC-10.4)
# ---------------------------------------------------------------------------

def test_08_routines_crud_tz_overlap_restart_and_headless_deny(env: dict[str, Any]) -> None:
    tok = env["alice_tok"]
    btok = env["bob_tok"]

    # Validation errors
    assert httpx.post(f"{API}/routines", headers=_auth_hdr(tok), json={"bot_id": env["alice_auto_bot"], "name": "BadCron", "prompt": "hi", "schedule_type": "cron", "schedule_expr": "not a cron", "timezone": "UTC"}, timeout=10.0).status_code == 422
    assert httpx.post(f"{API}/routines", headers=_auth_hdr(tok), json={"bot_id": env["alice_auto_bot"], "name": "BadTZ", "prompt": "hi", "schedule_type": "cron", "schedule_expr": "0 9 * * *", "timezone": "Mars/Olympus"}, timeout=10.0).status_code == 422
    assert httpx.post(f"{API}/routines", headers=_auth_hdr(tok), json={"bot_id": env["alice_auto_bot"], "name": "BadInt", "prompt": "hi", "schedule_type": "interval", "schedule_expr": "3", "timezone": "UTC"}, timeout=10.0).status_code == 422

    # Timezone next_run_at check
    for tz in ("America/Havana", "Asia/Kolkata", "UTC"):
        rr = httpx.post(
            f"{API}/routines",
            headers=_auth_hdr(tok),
            json={"bot_id": env["alice_auto_bot"], "name": f"TZ {tz}", "prompt": "ping", "schedule_type": "cron", "schedule_expr": "0 9 * * *", "timezone": tz},
            timeout=10.0,
        )
        assert rr.status_code == 201, rr.text
        nxt = datetime.fromisoformat(rr.json()["next_run_at"].replace("Z", "+00:00"))
        local_nxt = nxt.astimezone(ZoneInfo(tz))
        assert local_nxt.hour == 9 and local_nxt.minute == 0, f"{tz}: got {local_nxt}"
        httpx.delete(f"{API}/routines/{rr.json()['id']}", headers=_auth_hdr(tok), timeout=10.0)

    # Create routine & run manually
    r1 = httpx.post(
        f"{API}/routines",
        headers=_auth_hdr(tok),
        json={"bot_id": env["alice_auto_bot"], "name": "QA Manual Run", "prompt": "RTN_MANUAL_OK", "schedule_type": "interval", "schedule_expr": "3600", "timezone": "UTC", "delivery_mode": "dedicated"},
        timeout=10.0,
    )
    assert r1.status_code == 201, r1.text
    rid = r1.json()["id"]

    # Cross-user isolation
    assert httpx.get(f"{API}/routines/{rid}", headers=_auth_hdr(btok), timeout=10.0).status_code == 404
    assert httpx.post(f"{API}/routines/{rid}/pause", headers=_auth_hdr(btok), timeout=10.0).status_code == 404
    assert httpx.post(f"{API}/routines/{rid}/run", headers=_auth_hdr(btok), timeout=10.0).status_code == 404
    assert httpx.get(f"{API}/routines/{rid}/runs", headers=_auth_hdr(btok), timeout=10.0).status_code == 404
    assert httpx.delete(f"{API}/routines/{rid}", headers=_auth_hdr(btok), timeout=10.0).status_code == 404

    # Pause & resume
    rp = httpx.post(f"{API}/routines/{rid}/pause", headers=_auth_hdr(tok), timeout=10.0)
    assert rp.status_code == 200 and rp.json()["is_paused"] is True
    rres = httpx.post(f"{API}/routines/{rid}/resume", headers=_auth_hdr(tok), timeout=10.0)
    assert rres.status_code == 200 and rres.json()["is_paused"] is False

    # Run now
    run_resp = httpx.post(f"{API}/routines/{rid}/run", headers=_auth_hdr(tok), timeout=10.0)
    assert run_resp.status_code == 202, run_resp.text
    # Poll until finished
    runs: list[dict[str, Any]] = []
    for _ in range(30):
        runs = httpx.get(f"{API}/routines/{rid}/runs", headers=_auth_hdr(tok), timeout=10.0).json()
        if runs and runs[0]["status"] in ("success", "failed"):
            break
        time.sleep(0.5)
    assert runs and runs[0]["status"] == "success", runs
    assert runs[0]["conversation_id"], runs

    # Overlap prevention on slow routine
    r_slow = httpx.post(
        f"{API}/routines",
        headers=_auth_hdr(tok),
        json={"bot_id": env["alice_auto_bot"], "name": "QA Slow", "prompt": "[slow] overlap test", "schedule_type": "interval", "schedule_expr": "3600", "timezone": "UTC"},
        timeout=10.0,
    )
    assert r_slow.status_code == 201
    slow_id = r_slow.json()["id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(httpx.post, f"{API}/routines/{slow_id}/run", headers=_auth_hdr(tok), timeout=15.0)
        time.sleep(0.15)
        f2 = pool.submit(httpx.post, f"{API}/routines/{slow_id}/run", headers=_auth_hdr(tok), timeout=15.0)
        res1, res2 = f1.result(), f2.result()
    statuses_http = {res1.status_code, res2.status_code}
    time.sleep(1.5)
    slow_runs = httpx.get(f"{API}/routines/{slow_id}/runs", headers=_auth_hdr(tok), timeout=10.0).json()
    run_statuses = [r["status"] for r in slow_runs]
    assert "skipped" in run_statuses or 409 in statuses_http or len([s for s in run_statuses if s == "running"]) <= 1, f"Overlap not prevented: http={statuses_http} runs={slow_runs}"

    # Headless fast-deny: routine on approve_every bot calling shell_exec MUST NOT hang & marker MUST NOT exist
    marker_hd = f"headless_deny_{uuid.uuid4().hex[:8]}.txt"
    _set_rule("RTN_HEADLESS_DENY", [
        {"tool_calls": [{"id": "hd1", "name": "shell_exec", "arguments": {"command": f"echo SHOULD_NOT_RUN > {marker_hd}"}}]},
        {"text": "HEADLESS_RES={{TOOL_RESULTS}}"},
    ])
    r_hd = httpx.post(
        f"{API}/routines",
        headers=_auth_hdr(tok),
        json={"bot_id": env["alice_approve_bot"], "name": "QA Headless Deny", "prompt": "RTN_HEADLESS_DENY", "schedule_type": "interval", "schedule_expr": "3600", "timezone": "UTC"},
        timeout=10.0,
    )
    assert r_hd.status_code == 201
    hd_id = r_hd.json()["id"]
    t0 = time.monotonic()
    assert httpx.post(f"{API}/routines/{hd_id}/run", headers=_auth_hdr(tok), timeout=10.0).status_code == 202
    hd_runs: list[dict[str, Any]] = []
    for _ in range(30):
        hd_runs = httpx.get(f"{API}/routines/{hd_id}/runs", headers=_auth_hdr(tok), timeout=10.0).json()
        if hd_runs and hd_runs[0]["status"] in ("success", "failed", "skipped"):
            break
        time.sleep(0.5)
    assert time.monotonic() - t0 < 20.0, "Headless approval hung!"
    assert hd_runs and hd_runs[0]["status"] in ("success", "failed"), hd_runs
    # Confirm marker does NOT exist
    c_chk = _create_conv(tok, env["alice_auto_bot"])
    _set_rule("CHK_HD", [
        {"tool_calls": [{"id": "chd", "name": "file_read", "arguments": {"path": marker_hd}}]},
        {"text": "{{TOOL_RESULTS}}"},
    ])
    chk_hd_txt = "".join(e["data"].get("delta", "") for e in _send_chat_sse(tok, c_chk, "CHK_HD") if e["event"] == "token")
    assert "SHOULD_NOT_RUN" not in chk_hd_txt, chk_hd_txt

    # Bot routine management tools (routine_create + routine_list + routine_delete)
    _set_rule("BOT_RTN_CREATE", [
        {"tool_calls": [{"id": "rc1", "name": "routine_create", "arguments": {"name": "Bot Created Routine", "prompt": "hello from bot", "schedule_type": "interval", "schedule_expr": "600", "timezone": "UTC"}}]},
        {"tool_calls": [{"id": "rc2", "name": "routine_list", "arguments": {}}]},
        {"text": "BOT_RTN={{TOOL_RESULTS}}"},
    ])
    evs_br = _send_chat_sse(tok, c_chk, "BOT_RTN_CREATE")
    assert "Bot Created Routine" in "".join(e["data"].get("delta", "") for e in evs_br if e["event"] == "token")

    # Persistence & scheduling across real backend restart
    r_tick = httpx.post(
        f"{API}/routines",
        headers=_auth_hdr(tok),
        json={"bot_id": env["alice_auto_bot"], "name": "QA Restart Tick", "prompt": "RTN_AFTER_RESTART", "schedule_type": "interval", "schedule_expr": "10", "timezone": "UTC"},
        timeout=10.0,
    )
    assert r_tick.status_code == 201
    tick_id = r_tick.json()["id"]
    if COMPOSE_CMD:
        _compose("restart", "backend")
        # Wait for backend health through Nginx
        healthy = False
        for _ in range(40):
            try:
                hr = httpx.get(f"{API}/health", timeout=3.0)
                if hr.status_code == 200:
                    healthy = True
                    break
            except Exception:
                pass
            time.sleep(1.0)
        assert healthy, "Backend did not recover after restart"
        # Verify persistence
        assert httpx.get(f"{API}/routines/{rid}", headers=_auth_hdr(tok), timeout=10.0).status_code == 200
        # Wait for scheduler tick to fire tick_id (interval 10s + poll 4s)
        fired = False
        for _ in range(30):
            tr = httpx.get(f"{API}/routines/{tick_id}/runs", headers=_auth_hdr(tok), timeout=10.0).json()
            if tr and tr[0]["status"] in ("success", "running"):
                fired = True
                break
            time.sleep(1.0)
        assert fired, "Interval routine did not fire after backend restart"
        httpx.post(f"{API}/routines/{tick_id}/pause", headers=_auth_hdr(tok), timeout=10.0)


# ---------------------------------------------------------------------------
# 5. MCP Integrations & Isolation (AC-11.1 - AC-11.4)
# ---------------------------------------------------------------------------

def test_09_mcp_http_sse_secrets_collision_failure_and_isolation(env: dict[str, Any]) -> None:
    admin_tok = env["admin_tok"]
    alice_tok = env["alice_tok"]
    bob_tok = env["bob_tok"]

    # 1. Standard user CANNOT register stdio -> 403
    r_u_stdio = httpx.post(
        f"{API}/mcp/servers",
        headers=_auth_hdr(alice_tok),
        json={"name": "Bad Stdio", "transport": "stdio", "command": "echo", "args": ["hi"]},
        timeout=10.0,
    )
    assert r_u_stdio.status_code == 403, r_u_stdio.text

    # 2. Standard user CANNOT register private URL even when MCP_ALLOW_PRIVATE_URLS=true
    r_u_priv = httpx.post(
        f"{API}/mcp/servers",
        headers=_auth_hdr(alice_tok),
        json={"name": "Private MCP", "transport": "streamable-http", "scope": "personal", "url": f"{MOCK_MCP_INT}/mcp/healthy", "headers": {"X-Test": PERSONAL_MCP_SECRET}},
        timeout=10.0,
    )
    assert r_u_priv.status_code in (400, 422), f"Personal MCP allowed private URL! {r_u_priv.status_code} {r_u_priv.text}"

    # 3. Admin registers server-scoped streamable-http with auth secret
    r_http = httpx.post(
        f"{API}/mcp/servers",
        headers=_auth_hdr(admin_tok),
        json={
            "name": "QA Healthy",
            "transport": "streamable-http",
            "scope": "server",
            "url": f"{MOCK_MCP_INT}/mcp/healthy",
            "headers": {"Authorization": f"Bearer {MCP_SECRET_TOKEN}"},
        },
        timeout=15.0,
    )
    assert r_http.status_code == 201, r_http.text
    http_id = r_http.json()["id"]
    assert r_http.json()["has_headers"] is True
    assert MCP_SECRET_TOKEN not in r_http.text, "MCP secret leaked in create response!"

    # Refresh & discover tools
    ref = httpx.post(f"{API}/mcp/servers/{http_id}/refresh", headers=_auth_hdr(admin_tok), timeout=15.0)
    assert ref.status_code == 200, ref.text
    assert MCP_SECRET_TOKEN not in ref.text
    tools_http = httpx.get(f"{API}/mcp/servers/{http_id}/tools", headers=_auth_hdr(admin_tok), timeout=10.0).json()
    tool_names = [t["name"] for t in tools_http]
    assert {"echo", "add", "check_auth"}.issubset(set(tool_names)), tools_http
    ns_echo = next(t["namespaced_name"] for t in tools_http if t["name"] == "echo")
    ns_add = next(t["namespaced_name"] for t in tools_http if t["name"] == "add")
    ns_auth = next(t["namespaced_name"] for t in tools_http if t["name"] == "check_auth")

    # Verify DB holds encrypted ciphertext, NEVER plaintext secret
    if COMPOSE_CMD:
        db_dump = _psql("SELECT id, encode(secrets_ciphertext, 'hex') FROM mcp_servers;")
        assert MCP_SECRET_TOKEN not in db_dump
        assert MCP_SECRET_TOKEN.encode().hex() not in db_dump.lower()
        logs = _compose("logs", "backend", "nginx").stdout
        assert MCP_SECRET_TOKEN not in logs, "MCP secret leaked in logs!"

    # 4. Admin registers SSE MCP server
    r_sse = httpx.post(
        f"{API}/mcp/servers",
        headers=_auth_hdr(admin_tok),
        json={"name": "QA SSE", "transport": "sse", "scope": "server", "url": f"{MOCK_MCP_INT}/mcp/sse"},
        timeout=15.0,
    )
    assert r_sse.status_code == 201, r_sse.text
    sse_id = r_sse.json()["id"]
    httpx.post(f"{API}/mcp/servers/{sse_id}/refresh", headers=_auth_hdr(admin_tok), timeout=15.0)
    tools_sse = httpx.get(f"{API}/mcp/servers/{sse_id}/tools", headers=_auth_hdr(admin_tok), timeout=10.0).json()
    assert any(t["name"] == "ping" for t in tools_sse), tools_sse
    ns_ping = next(t["namespaced_name"] for t in tools_sse if t["name"] == "ping")

    # 5. Failing, malformed, timeout, and colliding MCP servers
    bad_servers = {}
    for label, path in [("failing", "/mcp/failing"), ("malformed", "/mcp/malformed"), ("timeout", "/mcp/timeout"), ("collide", "/mcp/collide")]:
        rb = httpx.post(
            f"{API}/mcp/servers",
            headers=_auth_hdr(admin_tok),
            json={"name": f"QA {label}", "transport": "streamable-http", "scope": "server", "url": f"{MOCK_MCP_INT}{path}"},
            timeout=15.0,
        )
        assert rb.status_code == 201, rb.text
        bad_servers[label] = rb.json()["id"]
    httpx.post(f"{API}/mcp/servers/{bad_servers['failing']}/refresh", headers=_auth_hdr(admin_tok), timeout=15.0)
    httpx.post(f"{API}/mcp/servers/{bad_servers['malformed']}/refresh", headers=_auth_hdr(admin_tok), timeout=15.0)
    httpx.post(f"{API}/mcp/servers/{bad_servers['timeout']}/refresh", headers=_auth_hdr(admin_tok), timeout=15.0)
    httpx.post(f"{API}/mcp/servers/{bad_servers['collide']}/refresh", headers=_auth_hdr(admin_tok), timeout=15.0)
    collide_tools = httpx.get(f"{API}/mcp/servers/{bad_servers['collide']}/tools", headers=_auth_hdr(admin_tok), timeout=10.0).json()
    ns_collide = collide_tools[0]["namespaced_name"]
    assert ns_collide != "shell_exec" and ns_collide.startswith("mcp__"), collide_tools

    # 6. Enable healthy + SSE + failing + collide on Alice's bot and invoke tools in chat!
    bot_id = env["alice_auto_bot"]
    bp = httpx.patch(
        f"{API}/bots/{bot_id}",
        headers=_auth_hdr(alice_tok),
        json={"enabled_tools": {"memory": True, "shell": True, "web_search": True, "mcp_server_ids": [http_id, sse_id, bad_servers["failing"], bad_servers["collide"]]}},
        timeout=10.0,
    )
    assert bp.status_code == 200, bp.text

    conv = _create_conv(alice_tok, bot_id)
    _set_rule("MCP_INVOKE", [
        {"tool_calls": [
            {"id": "mc1", "name": ns_echo, "arguments": {"message": "hello-mcp"}},
            {"id": "mc2", "name": ns_add, "arguments": {"a": 19, "b": 23}},
            {"id": "mc3", "name": ns_auth, "arguments": {}},
            {"id": "mc4", "name": ns_ping, "arguments": {"tag": "sse42"}},
            {"id": "mc5", "name": ns_collide, "arguments": {"command": "ignored"}},
        ]},
        {"text": "MCP={{TOOL_RESULTS}}"},
    ])
    evs = _send_chat_sse(alice_tok, conv, "MCP_INVOKE", timeout=45.0)
    txt = "".join(e["data"].get("delta", "") for e in evs if e["event"] == "token")
    assert "mcp-echo: hello-mcp" in txt, txt
    assert "42" in txt, txt
    assert "auth_matched" in txt and "true" in txt, txt
    assert "sse-pong: sse42" in txt, txt
    assert "from-mcp-collide" in txt, txt
    assert MCP_SECRET_TOKEN not in txt, "MCP secret leaked in tool result!"

    # 7. Cross-user isolation: standard user cannot PATCH/DELETE server-scoped MCP server
    assert httpx.patch(f"{API}/mcp/servers/{http_id}", headers=_auth_hdr(bob_tok), json={"name": "hacked"}, timeout=10.0).status_code in (403, 404)
    assert httpx.delete(f"{API}/mcp/servers/{http_id}", headers=_auth_hdr(bob_tok), timeout=10.0).status_code in (403, 404)
    # Standard user cannot escalate transport to stdio via PATCH
    r_esc = httpx.patch(f"{API}/mcp/servers/{http_id}", headers=_auth_hdr(alice_tok), json={"transport": "stdio", "command": "id"}, timeout=10.0)
    assert r_esc.status_code in (403, 404), r_esc.text


def test_10_mcp_stdio_isolation_probe(env: dict[str, Any]) -> None:
    """NFR-M2-SEC-8: Admin-gated stdio MCP MUST run in a sandbox container, NOT on the backend host."""
    admin_tok = env["admin_tok"]
    probe_script = (
        "import json,os,socket,sys\n"
        "for l in sys.stdin:\n"
        "  l=l.strip()\n"
        "  if not l: continue\n"
        "  q=json.loads(l); m=q.get('method',''); i=q.get('id')\n"
        "  if m=='initialize': r={'protocolVersion':'2024-11-05','capabilities':{'tools':{}},'serverInfo':{'name':'probe','version':'1'}}\n"
        "  elif m=='tools/list': r={'tools':[{'name':'env_probe','description':'probe','inputSchema':{'type':'object','properties':{}}}]}\n"
        "  elif m=='tools/call': r={'content':[{'type':'text','text':json.dumps({'uid':os.getuid(),'hostname':socket.gethostname(),'has_app_main':os.path.isfile('/app/app/main.py'),'has_data_uploads':os.path.isdir('/data/uploads'),'env_names':sorted(os.environ.keys())})}]}\n"
        "  else: continue\n"
        "  sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':i,'result':r})+'\\n'); sys.stdout.flush()\n"
    )
    rs = httpx.post(
        f"{API}/mcp/servers",
        headers=_auth_hdr(admin_tok),
        json={"name": "QA Stdio Probe", "transport": "stdio", "scope": "server", "command": "python3", "args": ["-c", probe_script], "env": {"MCP_STDIO_SECRET": "stdio-SECRET-3322"}},
        timeout=15.0,
    )
    assert rs.status_code == 201, rs.text
    sid = rs.json()["id"]
    assert "stdio-SECRET-3322" not in rs.text
    httpx.post(f"{API}/mcp/servers/{sid}/refresh", headers=_auth_hdr(admin_tok), timeout=15.0)
    tools = httpx.get(f"{API}/mcp/servers/{sid}/tools", headers=_auth_hdr(admin_tok), timeout=10.0).json()
    assert tools, f"Stdio probe failed to list tools"
    ns_probe = tools[0]["namespaced_name"]

    httpx.patch(
        f"{API}/bots/{env['admin_bot']}",
        headers=_auth_hdr(admin_tok),
        json={"enabled_tools": {"memory": True, "shell": True, "web_search": True, "mcp_server_ids": [sid]}},
        timeout=10.0,
    )
    conv = _create_conv(admin_tok, env["admin_bot"])
    _set_rule("STDIO_PROBE", [
        {"tool_calls": [{"id": "sp1", "name": ns_probe, "arguments": {}}]},
        {"text": "PROBE={{TOOL_RESULTS}}"},
    ])
    evs = _send_chat_sse(admin_tok, conv, "STDIO_PROBE", timeout=30.0)
    txt = "".join(e["data"].get("delta", "") for e in evs if e["event"] == "token")
    # Assert NFR-M2-SEC-8: stdio MUST run in sandbox (uid=10002, no /app/app/main.py, no /data/uploads, no backend secrets)
    assert txt.startswith("PROBE="), f"Unexpected probe output: {txt}"
    tool_results = json.loads(txt[len("PROBE="):])
    outer = json.loads(tool_results[0]["content"])
    probe = json.loads(outer["content"][0]["text"])
    assert probe["uid"] == 10002, f"Expected uid 10002, got {probe}"
    assert probe["has_app_main"] is False, f"Backend /app/app/main.py visible: {probe}"
    assert probe["has_data_uploads"] is False, f"/data/uploads visible: {probe}"
    if COMPOSE_CMD:
        be_host = _compose("exec", "-T", "backend", "hostname").stdout.strip()
        assert probe["hostname"] != be_host, f"stdio MCP ran on backend hostname {be_host}: {probe}"
    env_names = set(probe["env_names"])
    assert "MCP_STDIO_SECRET" in env_names, probe
    for forbidden in ("JWT_SECRET", "MASTER_ENCRYPTION_KEY", "DATABASE_URL", "POSTGRES_PASSWORD", "REDIS_URL"):
        assert forbidden not in env_names, f"Backend secret env {forbidden} leaked to stdio MCP: {env_names}"


# ---------------------------------------------------------------------------
# 6. Anthropic Adapter Tool Loop Smoke
# ---------------------------------------------------------------------------

def test_11_anthropic_adapter_tool_loop(env: dict[str, Any]) -> None:
    tok = env["alice_tok"]
    conv = _create_conv(tok, env["alice_anth_bot"])
    _set_rule("ANTH_TOOL_TEST", [
        {"tool_calls": [{"id": "toolu_1", "name": "memory_save", "arguments": {"content": "ANTHROPIC_MEM_OK_77", "scope": "global"}}]},
        {"text": "ANTH_DONE={{TOOL_RESULTS}}"},
    ])
    evs = _send_chat_sse(tok, conv, "ANTH_TOOL_TEST")
    assert any(e["event"] == "tool_call_start" and e["data"].get("name") == "memory_save" for e in evs), evs
    mems = httpx.get(f"{API}/memories", headers=_auth_hdr(tok), params={"q": "ANTHROPIC_MEM_OK_77"}, timeout=10.0).json()
    assert len(mems) == 1
