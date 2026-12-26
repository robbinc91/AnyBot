"""Unit, security, Docker payload, and end-to-end tests for app.services.sandbox."""

from __future__ import annotations

import asyncio
import json
import stat
import uuid
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import FileRecord, ToolApproval
from app.services.providers import set_transport_override
from app.services.sandbox import (
    WorkspaceEscapeError,
    build_container_create_payload,
    demux_docker_logs,
    file_list_tool,
    file_read_tool,
    file_write_tool,
    get_user_workspace,
    register_tool_file,
    resolve_workspace_path,
    run_shell_command,
    set_docker_transport_override,
    stage_uploaded_files_in_workspace,
    truncate_utf8_bytes,
)
from app.services.tools import BUILTIN_TOOLS, ToolContext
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


def _docker_frame(stream_type: int, payload: bytes) -> bytes:
    return bytes([stream_type, 0, 0, 0]) + len(payload).to_bytes(4, "big") + payload


def test_workspace_creation_mode_and_isolation(test_settings: Settings):
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    ws_a = get_user_workspace(user_a, test_settings)
    ws_b = get_user_workspace(user_b, test_settings)

    assert ws_a.is_dir()
    assert ws_b.is_dir()
    assert ws_a != ws_b
    mode = stat.S_IMODE(ws_a.stat().st_mode)
    assert mode == 0o2770

    file_write_tool(ws_a, "secret.txt", "alice-only")
    assert file_read_tool(ws_a, "secret.txt")["content"] == "alice-only"
    assert "error" in file_read_tool(ws_b, "secret.txt")
    with pytest.raises(WorkspaceEscapeError):
        file_read_tool(ws_b, f"../{user_a}/secret.txt")


def test_path_confinement_blocks_traversal_absolute_null_and_symlinks(
    test_settings: Settings, tmp_path: Path
):
    ws = get_user_workspace(uuid.uuid4(), test_settings)
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("TOP-SECRET", encoding="utf-8")

    # Good relative and /workspace-prefixed paths
    assert resolve_workspace_path(ws, "notes/hello.txt") == ws / "notes" / "hello.txt"
    assert resolve_workspace_path(ws, "/workspace/notes/hello.txt") == ws / "notes" / "hello.txt"
    assert resolve_workspace_path(ws, ".", allow_root=True) == ws

    bad_paths = [
        "../etc/passwd",
        "../../etc/passwd",
        "/etc/passwd",
        "/data/workspaces/other/secret.txt",
        "a/../../outside.txt",
        "ok.txt\x00/../../etc/passwd",
        "x" * 5000,
        "",
    ]
    for bad in bad_paths:
        with pytest.raises(WorkspaceEscapeError):
            file_read_tool(ws, bad)
        with pytest.raises(WorkspaceEscapeError):
            file_write_tool(ws, bad, "pwn")
        with pytest.raises(WorkspaceEscapeError):
            file_list_tool(ws, bad)

    # Symlink escaping workspace (direct file link and directory link)
    sym_file = ws / "leak.txt"
    sym_dir = ws / "ext_dir"
    sym_file.symlink_to(outside_file)
    sym_dir.symlink_to(tmp_path)

    with pytest.raises(WorkspaceEscapeError):
        file_read_tool(ws, "leak.txt")
    with pytest.raises(WorkspaceEscapeError):
        file_write_tool(ws, "leak.txt", "overwrite")
    with pytest.raises(WorkspaceEscapeError):
        file_read_tool(ws, "ext_dir/outside.txt")
    with pytest.raises(WorkspaceEscapeError):
        file_write_tool(ws, "ext_dir/new.txt", "escape-write")
    with pytest.raises(WorkspaceEscapeError):
        file_list_tool(ws, "ext_dir")

    # file_list on workspace root skips escaped symlinks rather than leaking them
    file_write_tool(ws, "safe.txt", "ok")
    listing = file_list_tool(ws, ".")
    names = [e["name"] for e in listing["entries"]]
    assert "safe.txt" in names
    assert "leak.txt" not in names
    assert "ext_dir" not in names


def test_file_read_handles_missing_dir_binary_and_truncation(test_settings: Settings):
    ws = get_user_workspace(uuid.uuid4(), test_settings)
    assert "error" in file_read_tool(ws, "missing.txt")
    file_write_tool(ws, "sub/a.txt", "hello")
    assert "error" in file_read_tool(ws, "sub")

    (ws / "bin.dat").write_bytes(b"\x89PNG\x00\x01\x02")
    assert "error" in file_read_tool(ws, "bin.dat")

    big_text = "é" * 500  # 1000 UTF-8 bytes
    file_write_tool(ws, "big.txt", big_text)
    res = file_read_tool(ws, "big.txt", max_bytes=201)
    assert res["truncated"] is True
    assert len(res["content"].encode("utf-8")) <= 201
    assert res["content"] == "é" * 100


def test_truncate_utf8_bytes_respects_multibyte_boundary():
    sample = "héllo 🌍 world"
    out, cut = truncate_utf8_bytes(sample, 100)
    assert cut is False
    assert out == sample

    # Emoji is 4 bytes; slicing into the middle must drop it cleanly
    emoji_text = "ab" + ("🚀" * 6000)  # 24002 bytes
    trunc, was_cut = truncate_utf8_bytes(emoji_text, 20480)
    assert was_cut is True
    raw = trunc.encode("utf-8")
    assert len(raw) <= 20480
    assert raw.decode("utf-8") == trunc  # strictly valid UTF-8
    assert trunc.startswith("ab🚀")


@pytest.mark.asyncio
async def test_stage_uploaded_files_sanitized_idempotent_and_isolated(
    test_settings: Settings, db_session: AsyncSession
):
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()

    # Stage a file belonging to user A via register_tool_file helper (writes to uploads_dir)
    from app.db.models import User

    u_a = User(
        id=user_a,
        email="stagea@example.test",
        username="stagea",
        password_hash="x",
        role="user",
    )
    u_b = User(
        id=user_b,
        email="stageb@example.test",
        username="stageb",
        password_hash="x",
        role="user",
    )
    db_session.add_all([u_a, u_b])
    await db_session.flush()

    rec_a = await register_tool_file(
        db_session,
        user_id=user_a,
        conversation_id=None,
        message_id=None,
        bot_id=None,
        original_name="../../hostile report (v1).csv",
        data=b"col1,col2\n1,2\n",
        settings=test_settings,
        mime_type="text/csv",
    )
    rec_b = await register_tool_file(
        db_session,
        user_id=user_b,
        conversation_id=None,
        message_id=None,
        bot_id=None,
        original_name="victim.txt",
        data=b"SECRET-B",
        settings=test_settings,
        mime_type="text/plain",
    )
    await db_session.commit()

    staged = stage_uploaded_files_in_workspace(
        [rec_a, rec_b], user_id=user_a, settings=test_settings
    )
    assert len(staged) == 1
    assert staged[0].startswith(f"/workspace/uploads/{rec_a.id}_")
    assert ".." not in staged[0]

    ws_a = get_user_workspace(user_a, test_settings)
    expected_name = f"uploads/{rec_a.id}_{rec_a.sanitized_name}"
    assert file_read_tool(ws_a, expected_name)["content"] == "col1,col2\n1,2\n"
    assert not any(str(rec_b.id) in p.name for p in (ws_a / "uploads").iterdir())

    # Second call is idempotent (no duplicate copy reported)
    staged_again = stage_uploaded_files_in_workspace(
        [rec_a], user_id=user_a, settings=test_settings
    )
    assert staged_again == []


@pytest.mark.asyncio
async def test_file_write_creates_downloadable_file_with_isolation(
    client: AsyncClient, db_session: AsyncSession, test_settings: Settings
):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="fwalice@example.test", username="fwalice"
    )
    bob = await create_and_login_user(
        client, admin["access_token"], email="fwbob@example.test", username="fwbob"
    )
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
    bob_h = {"Authorization": f"Bearer {bob['access_token']}"}

    bot = (await client.get("/api/v1/bots", headers=alice_h)).json()[0]
    conv = (
        await client.post("/api/v1/conversations", headers=alice_h, json={"bot_id": bot["id"]})
    ).json()

    ctx = ToolContext(
        db=db_session,
        settings=test_settings,
        user_id=uuid.UUID(alice["user"]["id"]),
        bot_id=uuid.UUID(bot["id"]),
        conversation_id=uuid.UUID(conv["id"]),
        message_id=uuid.uuid4(),
    )
    out = await BUILTIN_TOOLS["file_write"].handler(
        ctx, {"path": "reports/summary.txt", "content": "Hello sandbox!"}
    )
    assert out.status == "done"
    assert out.output_file_id is not None

    # DB record metadata
    rec = (
        await db_session.execute(
            select(FileRecord).where(FileRecord.id == uuid.UUID(out.output_file_id))
        )
    ).scalar_one()
    assert rec.source == "tool"
    assert rec.kind == "generated"

    # Owner downloads exact bytes
    dl_ok = await client.get(f"/api/v1/files/{out.output_file_id}/content", headers=alice_h)
    assert dl_ok.status_code == 200
    assert dl_ok.content == b"Hello sandbox!"

    # Another user receives 404
    dl_denied = await client.get(f"/api/v1/files/{out.output_file_id}/content", headers=bob_h)
    assert dl_denied.status_code == 404


@pytest.mark.asyncio
async def test_shell_exec_mock_exit_timeout_artifact_and_truncation(
    client: AsyncClient, db_session: AsyncSession, test_settings: Settings
):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="shuser@example.test", username="shuser"
    )
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
    user_id = uuid.UUID(alice["user"]["id"])
    ws = get_user_workspace(user_id, test_settings)

    # Normal mock execution
    ok = await run_shell_command(
        "pwd",
        workspace_root=ws,
        cpu_limit=1.0,
        memory_mb=512,
        timeout_seconds=5,
        settings=test_settings,
    )
    assert ok.exit_code == 0
    assert ok.stdout.strip() == "/workspace"
    assert ok.timed_out is False

    # Non-zero exit code
    nz = await run_shell_command(
        "exit 3",
        workspace_root=ws,
        cpu_limit=1.0,
        memory_mb=512,
        timeout_seconds=5,
        settings=test_settings,
    )
    assert nz.exit_code == 3
    assert nz.timed_out is False

    # Timeout
    to = await run_shell_command(
        "sleep 5",
        workspace_root=ws,
        cpu_limit=1.0,
        memory_mb=512,
        timeout_seconds=0.1,
        settings=test_settings,
    )
    assert to.timed_out is True
    assert to.exit_code == 124

    # Redirect creates a downloadable artifact registered by shell_exec tool handler
    ctx = ToolContext(
        db=db_session,
        settings=test_settings,
        user_id=user_id,
        bot_id=None,
        conversation_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
    )
    art_out = await BUILTIN_TOOLS["shell_exec"].handler(ctx, {"command": "echo hi > out.txt"})
    assert art_out.status == "done"
    assert art_out.output["created_file_ids"]
    art_id = art_out.output["created_file_ids"][0]
    dl_art = await client.get(f"/api/v1/files/{art_id}/content", headers=alice_h)
    assert dl_art.status_code == 200
    assert dl_art.content == b"hi\n"

    # Large multibyte output truncates at 20480 UTF-8 bytes and saves full output file
    big_out = await BUILTIN_TOOLS["shell_exec"].handler(ctx, {"command": "echo_bytes 30000 é"})
    assert big_out.status == "done"
    assert big_out.truncated is True
    assert big_out.output["truncated"] is True
    assert big_out.output_file_id is not None
    assert len(big_out.output["stdout"].encode("utf-8")) <= 20480
    big_out.output["stdout"].encode("utf-8").decode("utf-8")

    dl_full = await client.get(f"/api/v1/files/{big_out.output_file_id}/content", headers=alice_h)
    assert dl_full.status_code == 200
    assert len(dl_full.content) > 30000
    rec = (
        await db_session.execute(
            select(FileRecord).where(FileRecord.id == uuid.UUID(big_out.output_file_id))
        )
    ).scalar_one()
    assert rec.source == "tool"
    assert rec.mime_type == "text/plain"


def test_docker_container_create_payload_hardening(test_settings: Settings):
    docker_cfg = test_settings.model_copy(
        update={
            "sandbox_mode": "docker",
            "docker_host": "tcp://docker-proxy:2375",
            "sandbox_workspaces_volume": "anybot_workspaces",
            "sandbox_image": "anybot-sandbox:latest",
            "sandbox_pids_limit": 128,
            "sandbox_tmpfs_size": "128m",
            "jwt_secret": "super-secret-must-not-leak",
        }
    )
    user_id = uuid.uuid4()
    ws = get_user_workspace(user_id, docker_cfg)
    payload = build_container_create_payload(
        "echo hello",
        workspace_root=ws,
        cpu_limit=1.5,
        memory_mb=512,
        settings=docker_cfg,
    )

    assert payload["Image"] == "anybot-sandbox:latest"
    assert payload["User"] == "10002:10001"
    assert payload["WorkingDir"] == "/workspace"
    assert payload["NetworkDisabled"] is True
    assert payload["Tty"] is False
    assert all("super-secret" not in e for e in payload["Env"])

    hc = payload["HostConfig"]
    assert hc["NetworkMode"] == "none"
    assert hc["ReadonlyRootfs"] is True
    assert hc["Tmpfs"] == {"/tmp": "rw,noexec,nosuid,nodev,size=128m"}  # noqa: S108
    assert hc["CapDrop"] == ["ALL"]
    assert "no-new-privileges:true" in hc["SecurityOpt"]
    assert hc["PidsLimit"] == 128
    assert hc["NanoCpus"] == 1_500_000_000
    assert hc["Memory"] == 512 * 1024 * 1024
    assert hc["MemorySwap"] == 512 * 1024 * 1024
    assert hc["AutoRemove"] is False
    assert hc["Mounts"] == [
        {
            "Type": "volume",
            "Source": "anybot_workspaces",
            "Target": "/workspace",
            "ReadOnly": False,
            "VolumeOptions": {"Subpath": str(user_id)},
        }
    ]

    # Bind fallback when named volume is disabled
    bind_cfg = docker_cfg.model_copy(update={"sandbox_workspaces_volume": ""})
    bind_payload = build_container_create_payload(
        "echo ok", workspace_root=ws, cpu_limit=1.0, memory_mb=256, settings=bind_cfg
    )
    assert bind_payload["HostConfig"]["Mounts"][0]["Type"] == "bind"
    assert bind_payload["HostConfig"]["Mounts"][0]["Source"] == str(ws)


def test_demux_docker_logs():
    raw = _docker_frame(1, b"out-1\n") + _docker_frame(2, b"err-1\n") + _docker_frame(1, b"out-2")
    out, err = demux_docker_logs(raw)
    assert out == "out-1\nout-2"
    assert err == "err-1\n"


@pytest.mark.asyncio
async def test_docker_mode_lifecycle_and_timeout_cleanup(test_settings: Settings):
    docker_cfg = test_settings.model_copy(
        update={
            "sandbox_mode": "docker",
            "docker_host": "tcp://docker-proxy:2375",
            "sandbox_workspaces_volume": "anybot_workspaces",
        }
    )
    ws = get_user_workspace(uuid.uuid4(), docker_cfg)
    calls: list[tuple[str, str]] = []
    cid = "deadbeef123456"

    # Case 1: normal execution
    def ok_handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/containers/create":
            return httpx.Response(201, json={"Id": cid})
        if request.url.path == f"/containers/{cid}/start":
            return httpx.Response(204)
        if request.url.path == f"/containers/{cid}/wait":
            return httpx.Response(200, json={"StatusCode": 0})
        if request.url.path == f"/containers/{cid}/logs":
            return httpx.Response(200, content=_docker_frame(1, b"hi\n") + _docker_frame(2, b"w\n"))
        if request.method == "DELETE" and request.url.path == f"/containers/{cid}":
            assert request.url.params.get("force") == "1"
            return httpx.Response(204)
        raise AssertionError(f"Unexpected Docker proxy call: {request.method} {request.url}")

    set_docker_transport_override(httpx.MockTransport(ok_handler))
    res = await run_shell_command(
        "echo hi",
        workspace_root=ws,
        cpu_limit=1.0,
        memory_mb=512,
        timeout_seconds=5,
        settings=docker_cfg,
    )
    assert res.exit_code == 0
    assert res.stdout == "hi\n"
    assert res.stderr == "w\n"
    assert res.timed_out is False
    assert ("DELETE", f"/containers/{cid}") in calls

    # Case 2: timeout triggers kill + force DELETE cleanup
    calls.clear()

    async def timeout_handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/containers/create":
            return httpx.Response(201, json={"Id": cid})
        if request.url.path == f"/containers/{cid}/start":
            return httpx.Response(204)
        if request.url.path == f"/containers/{cid}/wait":
            await asyncio.sleep(5)
            return httpx.Response(200, json={"StatusCode": 0})
        if request.url.path == f"/containers/{cid}/kill":
            return httpx.Response(204)
        if request.url.path == f"/containers/{cid}/logs":
            return httpx.Response(200, content=_docker_frame(1, b"partial\n"))
        if request.method == "DELETE" and request.url.path == f"/containers/{cid}":
            return httpx.Response(204)
        raise AssertionError(f"Unexpected Docker proxy call: {request.method} {request.url}")

    set_docker_transport_override(httpx.MockTransport(timeout_handler))
    res_to = await run_shell_command(
        "sleep 60",
        workspace_root=ws,
        cpu_limit=1.0,
        memory_mb=512,
        timeout_seconds=0.1,
        settings=docker_cfg,
    )
    set_docker_transport_override(None)
    assert res_to.timed_out is True
    assert res_to.exit_code == 124
    assert res_to.stdout == "partial\n"
    assert ("POST", f"/containers/{cid}/kill") in calls
    assert ("DELETE", f"/containers/{cid}") in calls


@pytest.mark.asyncio
async def test_e2e_safe_reads_auto_approves_reads_and_pauses_shell_and_write(
    client: AsyncClient, db_session: AsyncSession, test_settings: Settings
):
    admin = await setup_admin(client)
    headers = {"Authorization": f"Bearer {admin['access_token']}"}
    user_id = uuid.UUID(admin["user"]["id"])

    # Pre-seed a file in admin's workspace
    ws = get_user_workspace(user_id, test_settings)
    file_write_tool(ws, "hello.txt", "workspace-marker-123")

    prov = (
        await client.post(
            "/api/v1/providers",
            headers=headers,
            json={
                "name": "MockOA-SBX",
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

    seen_turns: list[dict] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen_turns.append(body)
        turn = len(seen_turns)
        if turn == 1:
            # file_read + file_list should auto-approve under safe_reads_auto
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
                                            "id": "c_read",
                                            "function": {
                                                "name": "file_read",
                                                "arguments": '{"path":"hello.txt"}',
                                            },
                                        },
                                        {
                                            "index": 1,
                                            "id": "c_list",
                                            "function": {
                                                "name": "file_list",
                                                "arguments": '{"path":"."}',
                                            },
                                        },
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
        elif turn == 2:
            # shell_exec must pause for approval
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
                                            "id": "c_shell",
                                            "function": {
                                                "name": "shell_exec",
                                                "arguments": '{"command":"echo blocked"}',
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
                'data: {"choices":[{"delta":{"content":"Done checking workspace."}}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)

    set_transport_override(httpx.MockTransport(llm_handler))

    async def _deny_pending_shell() -> None:
        for _ in range(50):
            await asyncio.sleep(0.05)
            pending = (await client.get("/api/v1/approvals?status=pending", headers=headers)).json()
            if pending:
                apr_id = pending[0]["id"]
                assert pending[0]["tool_name"] == "shell_exec"
                d = await client.post(
                    f"/api/v1/approvals/{apr_id}/deny",
                    headers=headers,
                    json={"reason": "Not needed"},
                )
                assert d.status_code == 200
                return
        raise AssertionError("No pending approval appeared for shell_exec")

    deny_task = asyncio.create_task(_deny_pending_shell())
    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=headers,
        json={"content": "Inspect workspace and run echo"},
    )
    await deny_task
    assert resp.status_code == 200

    events = _parse_sse(resp.text)
    ev_names = [e[0] for e in events]
    assert "tool_approval_required" in ev_names
    results_by_id = {d["tool_call_id"]: d for t, d in events if t == "tool_call_result"}
    assert results_by_id["c_read"]["status"] == "done"
    assert "workspace-marker-123" in str(results_by_id["c_read"]["output"])
    assert results_by_id["c_list"]["status"] == "done"
    assert results_by_id["c_shell"]["status"] == "denied"

    # Confirm approval row persisted as denied
    apr_rows = (await db_session.execute(select(ToolApproval))).scalars().all()
    assert len(apr_rows) == 1
    assert apr_rows[0].status == "denied"
