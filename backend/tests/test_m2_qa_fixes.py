"""Regression tests for M2 QA fixes: BUG-M2-001, BUG-M2-002, BUG-M2-003, OBS-M2-01."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import event, func, insert, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import Memory, Message, User
from app.services import chat as chat_service
from app.services import routines as routines_service
from app.services.approvals import create_approval
from app.services.mcp_client import (
    McpClientError,
    build_stdio_mcp_container_payload,
    call_mcp_tool,
    list_mcp_tools,
    set_mcp_stdio_attach_override,
)
from app.services.providers import set_transport_override
from app.services.sandbox import set_docker_transport_override
from app.services.tools import contains_null_byte, serialize_tool_output, strip_null_bytes
from tests.conftest import create_and_login_user, setup_admin


def _docker_frame(stream_type: int, payload: bytes) -> bytes:
    return bytes([stream_type, 0, 0, 0]) + len(payload).to_bytes(4, "big") + payload


def _openai_sse(chunks: list[dict[str, Any]]) -> httpx.Response:
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=body.encode("utf-8"),
    )


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    ev_type = ""
    data_lines: list[str] = []
    for line in raw.splitlines():
        if line.startswith("event:"):
            ev_type = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif not line.strip() and ev_type and data_lines:
            events.append((ev_type, json.loads("\n".join(data_lines))))
            ev_type = ""
            data_lines = []
    if ev_type and data_lines:
        events.append((ev_type, json.loads("\n".join(data_lines))))
    return events


# ---- BUG-M2-001: Admin stdio MCP runs in hardened anybot-sandbox container ----


def test_bug_m2_001_stdio_container_payload_hardening():
    settings = Settings(
        sandbox_mode="docker",
        sandbox_image="anybot-sandbox:latest",
        sandbox_shared_gid=10001,
        sandbox_tmpfs_size="128m",
        sandbox_pids_limit=128,
        sandbox_cpu_limit=1.5,
        sandbox_memory_mb=512,
    )
    payload = build_stdio_mcp_container_payload(
        command="python3",
        args=["-c", "print('ok')"],
        env={
            "MCP_STDIO_SECRET": "super-secret-value",
            "BAD=KEY": "skip-me",
            "NULL\x00KEY": "skip-me",
        },
        settings=settings,
    )

    assert payload["Image"] == "anybot-sandbox:latest"
    assert payload["Cmd"] == ["python3", "-c", "print('ok')"]
    assert payload["WorkingDir"] == "/tmp"  # noqa: S108 - isolated container tmpfs
    assert payload["User"] == "10002:10001"
    assert payload["OpenStdin"] is True
    assert payload["AttachStdin"] is True
    assert payload["AttachStdout"] is True
    assert payload["AttachStderr"] is True
    assert payload["StdinOnce"] is True
    assert payload["Tty"] is False
    assert payload["NetworkDisabled"] is True

    hc = payload["HostConfig"]
    assert hc["NetworkMode"] == "none"
    assert hc["ReadonlyRootfs"] is True
    assert hc["CapDrop"] == ["ALL"]
    assert hc["SecurityOpt"] == ["no-new-privileges:true"]
    assert hc["PidsLimit"] == 128
    assert hc["NanoCpus"] == 1_500_000_000
    assert hc["Memory"] == 512 * 1024 * 1024
    assert hc["MemorySwap"] == 512 * 1024 * 1024
    assert hc["AutoRemove"] is False
    assert "Mounts" not in hc
    assert "Binds" not in hc
    tmpfs_opts = hc["Tmpfs"]["/tmp"]  # noqa: S108 - isolated container tmpfs
    assert "noexec" in tmpfs_opts and "nosuid" in tmpfs_opts and "nodev" in tmpfs_opts

    assert "MCP_STDIO_SECRET=super-secret-value" in payload["Env"]
    assert all(not item.startswith("BAD=KEY=") for item in payload["Env"])
    assert all("\x00" not in item for item in payload["Env"])


@pytest.mark.asyncio
async def test_bug_m2_001_stdio_docker_attach_demux_and_cleanup():
    """Verify raw HTTP/1.1 101 attach, leftover buffered frame demux, RPC, and kill+remove."""
    events_order: list[str] = []
    created_payloads: list[dict[str, Any]] = []
    container_id = "abc123def4567890"
    server_ready = asyncio.Event()

    async def _handle_attach(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        raw_hdr = await reader.readuntil(b"\r\n\r\n")
        assert b"POST /containers/" in raw_hdr
        assert b"/attach?stream=1&stdin=1&stdout=1&stderr=1 HTTP/1.1" in raw_hdr
        assert b"Upgrade: tcp" in raw_hdr
        assert b"Connection: Upgrade" in raw_hdr
        events_order.append("attach")

        # Include a stderr frame right after \r\n\r\n to test trailing buffered bytes handling.
        initial_stderr = _docker_frame(2, b"startup-stderr-noise\n")
        writer.write(
            b"HTTP/1.1 101 UPGRADED\r\n"
            b"Content-Type: application/vnd.docker.multiplexed-stream\r\n"
            b"Connection: Upgrade\r\n"
            b"Upgrade: tcp\r\n\r\n" + initial_stderr
        )
        await writer.drain()
        await server_ready.wait()

        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                msg = json.loads(line.decode("utf-8"))
                method = msg.get("method")
                mid = msg.get("id")
                if method == "initialize":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "result": {"protocolVersion": "2024-11-05", "capabilities": {}},
                    }
                    writer.write(_docker_frame(1, (json.dumps(resp) + "\n").encode("utf-8")))
                    await writer.drain()
                elif method == "tools/list":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "result": {
                            "tools": [
                                {
                                    "name": "env_probe",
                                    "description": "sandbox probe",
                                    "inputSchema": {"type": "object"},
                                }
                            ]
                        },
                    }
                    # Send stderr interleaved with stdout to verify demuxing.
                    writer.write(_docker_frame(2, b"warn: stderr line\n"))
                    writer.write(_docker_frame(1, (json.dumps(resp) + "\n").encode("utf-8")))
                    await writer.drain()
                elif method == "tools/call":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "result": {"content": [{"type": "text", "text": "uid=10002"}]},
                    }
                    writer.write(_docker_frame(1, (json.dumps(resp) + "\n").encode("utf-8")))
                    await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(_handle_attach, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    async def _docker_api(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/containers/create":
            events_order.append("create")
            created_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(201, json={"Id": container_id})
        if request.method == "POST" and path == f"/containers/{container_id}/start":
            events_order.append("start")
            server_ready.set()
            return httpx.Response(204)
        if request.method == "POST" and path == f"/containers/{container_id}/kill":
            events_order.append("kill")
            return httpx.Response(204)
        if request.method == "DELETE" and path == f"/containers/{container_id}":
            assert request.url.params.get("force") == "1"
            events_order.append("delete")
            return httpx.Response(204)
        return httpx.Response(404)

    settings = Settings(
        sandbox_mode="docker",
        docker_host=f"tcp://127.0.0.1:{port}",
        sandbox_image="anybot-sandbox:latest",
    )
    set_docker_transport_override(httpx.MockTransport(_docker_api))

    try:
        async with server:
            with patch(
                "app.services.mcp_client.asyncio.create_subprocess_exec",
                side_effect=AssertionError("Host subprocess MUST NOT be called in docker mode"),
            ):
                tools = await list_mcp_tools(
                    transport="stdio",
                    url=None,
                    command="python3",
                    args=["-c", "probe"],
                    headers={},
                    env={"MCP_STDIO_SECRET": "secret-val-999"},
                    timeout_seconds=5.0,
                    settings=settings,
                )
                assert [t["name"] for t in tools] == ["env_probe"]
                assert events_order == ["create", "attach", "start", "kill", "delete"]

                events_order.clear()
                server_ready.clear()
                result, is_err = await call_mcp_tool(
                    transport="stdio",
                    url=None,
                    command="python3",
                    args=["-c", "probe"],
                    headers={},
                    env={"MCP_STDIO_SECRET": "secret-val-999"},
                    timeout_seconds=5.0,
                    tool_name="env_probe",
                    arguments={},
                    settings=settings,
                )
                assert not is_err
                assert result["content"][0]["text"] == "uid=10002"
                assert events_order == ["create", "attach", "start", "kill", "delete"]
                assert created_payloads[0]["User"] == "10002:10001"
                assert created_payloads[0]["HostConfig"]["NetworkMode"] == "none"
    finally:
        set_docker_transport_override(None)


@pytest.mark.asyncio
async def test_bug_m2_001_stdio_docker_timeout_cleans_up_container():
    """Timeout in docker stdio MCP must raise McpClientError and still kill+force-remove."""
    docker_ops: list[str] = []
    container_id = "timeout-container-1234"

    async def _hanging_attach(docker_host: str, cid: str, _timeout_s: float):
        reader = asyncio.StreamReader()  # never receives data
        writer = AsyncMock()
        writer.write = lambda _data: None
        writer.drain = AsyncMock()
        writer.close = lambda: None
        writer.wait_closed = AsyncMock()
        return reader, writer, b""

    async def _docker_api(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/containers/create":
            docker_ops.append("create")
            return httpx.Response(201, json={"Id": container_id})
        if request.method == "POST" and path == f"/containers/{container_id}/start":
            docker_ops.append("start")
            return httpx.Response(204)
        if request.method == "POST" and path == f"/containers/{container_id}/kill":
            docker_ops.append("kill")
            return httpx.Response(204)
        if request.method == "DELETE" and path == f"/containers/{container_id}":
            docker_ops.append("delete")
            return httpx.Response(204)
        return httpx.Response(404)

    settings = Settings(sandbox_mode="docker", docker_host="tcp://docker-proxy:2375")
    set_docker_transport_override(httpx.MockTransport(_docker_api))
    set_mcp_stdio_attach_override(_hanging_attach)
    try:
        with pytest.raises(McpClientError, match="timed out"):
            await list_mcp_tools(
                transport="stdio",
                url=None,
                command="python3",
                args=["-c", "import time; time.sleep(60)"],
                headers={},
                env={"API_SECRET": "never-leak-this-value"},
                timeout_seconds=0.15,
                settings=settings,
            )
        assert docker_ops == ["create", "start", "kill", "delete"]
    finally:
        set_mcp_stdio_attach_override(None)
        set_docker_transport_override(None)


# ---- BUG-M2-002: Memory.content_tsv excluded from PG INSERT / UPDATE --------


def test_bug_m2_002_memory_content_tsv_excluded_from_pg_writes():
    pg = postgresql.dialect()
    uid = uuid.uuid4()
    mid = uuid.uuid4()

    ins_sql = str(
        insert(Memory)
        .values(
            id=mid,
            user_id=uid,
            bot_id=None,
            scope="global",
            content="postgres generated tsvector test",
            tags=["pg"],
            source="manual",
        )
        .compile(dialect=pg)
    )
    assert "content_tsv" not in ins_sql

    upd_sql = str(
        update(Memory).where(Memory.id == mid).values(content="updated content").compile(dialect=pg)
    )
    assert "content_tsv" not in upd_sql

    ts_query = func.plainto_tsquery("english", "postgres")
    fts_sql = str(
        select(Memory.id, func.ts_rank_cd(Memory.content_tsv, ts_query))
        .where(Memory.content_tsv.op("@@")(ts_query))
        .compile(dialect=pg)
    )
    assert "memories.content_tsv" in fts_sql
    assert "@@" in fts_sql


@pytest.mark.asyncio
async def test_bug_m2_002_orm_flush_and_api_exclude_content_tsv(
    client: AsyncClient, db_session: AsyncSession
):
    captured_sql: list[str] = []

    def _capture(_conn, _cursor, statement, _params, _ctx, _many):
        if "memories" in statement.lower():
            captured_sql.append(statement)

    sync_engine = db_session.bind.sync_engine
    event.listen(sync_engine, "before_cursor_execute", _capture)
    try:
        admin = await setup_admin(client)
        alice = await create_and_login_user(
            client, admin["access_token"], email="alice-tsv@example.com", username="alicetsv"
        )
        headers = {"Authorization": f"Bearer {alice['access_token']}"}
        resp = await client.post(
            "/api/v1/memories",
            headers=headers,
            json={"content": "Remember pytest PG fix", "scope": "global", "tags": ["qa"]},
        )
        assert resp.status_code == 201, resp.text
        mem_id = resp.json()["id"]

        patch_resp = await client.patch(
            f"/api/v1/memories/{mem_id}",
            headers=headers,
            json={"content": "Remember pytest PG fix updated"},
        )
        assert patch_resp.status_code == 200, patch_resp.text

        insert_stmts = [
            s for s in captured_sql if s.lstrip().upper().startswith("INSERT INTO MEMORIES")
        ]
        update_stmts = [s for s in captured_sql if s.lstrip().upper().startswith("UPDATE MEMORIES")]
        assert insert_stmts, "Expected at least one INSERT INTO memories"
        assert update_stmts, "Expected at least one UPDATE memories"
        for stmt in insert_stmts:
            col_list = stmt.split("(", 1)[1].split(")", 1)[0]
            assert "content_tsv" not in col_list, f"INSERT wrote content_tsv: {stmt}"
        for stmt in update_stmts:
            set_clause = stmt.split("SET", 1)[1].split("WHERE", 1)[0]
            assert "content_tsv" not in set_clause, f"UPDATE wrote content_tsv: {stmt}"

        search_resp = await client.get("/api/v1/memories", headers=headers, params={"q": "updated"})
        assert search_resp.status_code == 200
        assert len(search_resp.json()) == 1

        # Also exercise the memory_save tool handler directly.
        from app.core.config import Settings
        from app.services.tools import ToolContext, _handle_memory_save

        user_row = (
            await db_session.execute(select(User).where(User.email == "alice-tsv@example.com"))
        ).scalar_one()
        out = await _handle_memory_save(
            ToolContext(
                db=db_session,
                settings=Settings(sandbox_mode="mock"),
                user_id=user_row.id,
                bot_id=None,
                conversation_id=uuid.uuid4(),
                message_id=uuid.uuid4(),
            ),
            {"content": "Saved via memory_save tool", "scope": "global", "tags": ["tool"]},
        )
        assert out.status == "done"
        assert "content_tsv" not in captured_sql[-1].split("(", 1)[1].split(")", 1)[0]
    finally:
        event.remove(sync_engine, "before_cursor_execute", _capture)


# ---- BUG-M2-003: Null bytes in tool args & SSE stream hang prevention -------


def test_bug_m2_003_null_byte_helpers():
    nested = {"a": ["ok", {"k\x00": "bad\x00val"}], "b": ("x\x00y", 123)}
    assert contains_null_byte(nested) is True
    cleaned = strip_null_bytes(nested)
    assert contains_null_byte(cleaned) is False
    assert cleaned == {"a": ["ok", {"k": "badval"}], "b": ("xy", 123)}
    assert "\x00" not in serialize_tool_output({"out": "hi\x00there"})


@pytest.mark.asyncio
async def test_bug_m2_003_null_byte_tool_args_rejected_and_sse_closes(
    client: AsyncClient, db_session: AsyncSession
):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice-nul@example.com", username="alicenul"
    )
    headers = {"Authorization": f"Bearer {alice['access_token']}"}

    prov_resp = await client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "Nul Mock",
            "type": "openai",
            "scope": "personal",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test-nul-1234",
        },
    )
    assert prov_resp.status_code == 201
    provider_id = prov_resp.json()["id"]

    bot_resp = await client.post(
        "/api/v1/bots",
        headers=headers,
        json={
            "name": "Nul Bot",
            "provider_id": provider_id,
            "model_id": "gpt-4o-mini",
            "execution_policy": "auto_all",
            "enabled_tools": {"shell": True, "memory": False, "web_search": False},
        },
    )
    assert bot_resp.status_code == 201
    bot_id = bot_resp.json()["id"]

    conv_resp = await client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"bot_id": bot_id, "title": "Null Byte Test"},
    )
    assert conv_resp.status_code == 201
    conv_id = conv_resp.json()["id"]

    turn = 0

    async def _llm_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal turn
        turn += 1
        if turn == 1:
            return _openai_sse(
                [
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "e3",
                                            "function": {
                                                "name": "file_read",
                                                "arguments": json.dumps(
                                                    {"path": "ok.txt\u0000/../../etc/passwd"}
                                                ),
                                            },
                                        }
                                    ]
                                },
                                "finish_reason": None,
                            }
                        ]
                    },
                    {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
                ]
            )
        return _openai_sse(
            [
                {"choices": [{"delta": {"content": "handled"}, "finish_reason": None}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            ]
        )

    set_transport_override(httpx.MockTransport(_llm_handler))

    resp = await asyncio.wait_for(
        client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers=headers,
            json={"content": "try null byte"},
        ),
        timeout=5.0,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    ev_names = [e[0] for e in events]
    assert "tool_call_start" in ev_names
    assert "tool_call_result" in ev_names
    assert "message_end" in ev_names

    result_ev = next(data for name, data in events if name == "tool_call_result")
    assert result_ev["tool_call_id"] == "e3"
    assert result_ev["status"] == "error"
    assert "null" in (result_ev["error"] or "").lower()

    # Persisted tool_calls JSON must contain zero null bytes.
    msg_res = await db_session.execute(
        select(Message).where(
            Message.conversation_id == uuid.UUID(conv_id),
            Message.role == "assistant",
        )
    )
    msg = msg_res.scalar_one()
    assert not contains_null_byte(msg.tool_calls)

    # create_approval must also strip null bytes before JSONB insert.
    user_res = await db_session.execute(select(User).where(User.email == "alice-nul@example.com"))
    user = user_res.scalar_one()
    approval = await create_approval(
        db_session,
        user_id=user.id,
        conversation_id=uuid.UUID(conv_id),
        message_id=msg.id,
        tool_call_id="tc\x001",
        tool_name="file_read\x00",
        arguments={"path": "ok.txt\x00bad"},
    )
    assert not contains_null_byte(approval.arguments)
    assert "\x00" not in approval.tool_name
    assert "\x00" not in approval.tool_call_id


@pytest.mark.asyncio
async def test_bug_m2_003_persist_failure_in_finally_still_emits_error_and_closes_stream(
    client: AsyncClient,
):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice-hang@example.com", username="alicehang"
    )
    headers = {"Authorization": f"Bearer {alice['access_token']}"}
    prov_resp = await client.post(
        "/api/v1/providers",
        headers=headers,
        json={
            "name": "Hang Mock",
            "type": "openai",
            "scope": "personal",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test-hang-1234",
        },
    )
    provider_id = prov_resp.json()["id"]
    bot_resp = await client.post(
        "/api/v1/bots",
        headers=headers,
        json={
            "name": "Hang Bot",
            "provider_id": provider_id,
            "model_id": "gpt-4o-mini",
        },
    )
    assert bot_resp.status_code == 201
    conv_resp = await client.post(
        "/api/v1/conversations",
        headers=headers,
        json={"bot_id": bot_resp.json()["id"], "title": "Persist Crash"},
    )
    assert conv_resp.status_code == 201
    conv_id = uuid.UUID(conv_resp.json()["id"])

    async def _llm_handler(_request: httpx.Request) -> httpx.Response:
        return _openai_sse(
            [
                {"choices": [{"delta": {"content": "hello"}, "finish_reason": None}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            ]
        )

    set_transport_override(httpx.MockTransport(_llm_handler))

    with patch.object(
        chat_service,
        "_persist_message_state",
        new=AsyncMock(side_effect=RuntimeError("simulated asyncpg DataError")),
    ):
        resp = await asyncio.wait_for(
            client.post(
                f"/api/v1/conversations/{conv_id}/messages",
                headers=headers,
                json={"content": "trigger persist error"},
            ),
            timeout=5.0,
        )

    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    ev_names = [e[0] for e in events]
    assert "error" in ev_names
    assert "message_end" in ev_names
    end_ev = next(data for name, data in events if name == "message_end")
    assert end_ev["finish_reason"] == "error"
    assert chat_service.get_active_stream_for_conversation(conv_id) is None


# ---- OBS-M2-01: Scheduler & routine advisory locks use AUTOCOMMIT -----------


class _FakeResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar(self) -> Any:
        return self._value


class _FakePgConn:
    def __init__(self) -> None:
        self.isolation_levels: list[str] = []
        self.executed: list[str] = []
        self.closed = False

    async def execution_options(self, *, isolation_level: str) -> _FakePgConn:
        self.isolation_levels.append(isolation_level)
        return self

    async def execute(self, stmt: Any, _params: dict[str, Any] | None = None) -> _FakeResult:
        self.executed.append(str(stmt))
        return _FakeResult(True)

    async def close(self) -> None:
        self.closed = True


class _FakePgDialect:
    name = "postgresql"


class _FakePgEngine:
    dialect = _FakePgDialect()

    def __init__(self, conn: _FakePgConn) -> None:
        self._conn = conn

    async def connect(self) -> _FakePgConn:
        return self._conn


@pytest.mark.asyncio
async def test_obs_m2_01_advisory_locks_use_autocommit_connection():
    # 1. Per-routine lock
    routine_conn = _FakePgConn()
    routine_id = uuid.uuid4()
    with patch.object(routines_service, "get_engine", return_value=_FakePgEngine(routine_conn)):
        acquired, handle = await routines_service._try_acquire_routine_lock(routine_id)
        assert acquired is True
        assert handle is not None
        assert routine_conn.isolation_levels == ["AUTOCOMMIT"]
        assert any("pg_try_advisory_lock" in sql for sql in routine_conn.executed)
        await routines_service._release_routine_lock(routine_id, handle)
        assert any("pg_advisory_unlock" in sql for sql in routine_conn.executed)
        assert routine_conn.closed is True

    # 2. Scheduler leader lock (two ticks must acquire only once, then unlock on cancel)
    leader_conn = _FakePgConn()
    ticks = 0

    async def _fake_tick(_settings: Settings) -> int:
        nonlocal ticks
        ticks += 1
        return 0

    settings = Settings(scheduler_enabled=True, scheduler_poll_seconds=1.0)
    with (
        patch.object(routines_service, "get_engine", return_value=_FakePgEngine(leader_conn)),
        patch.object(routines_service, "run_scheduler_tick", side_effect=_fake_tick),
        patch.object(
            routines_service.asyncio,
            "sleep",
            new=AsyncMock(side_effect=[None, asyncio.CancelledError()]),
        ),
    ):
        with pytest.raises(asyncio.CancelledError):
            await routines_service._scheduler_loop(settings)

    assert ticks == 2
    assert leader_conn.isolation_levels == ["AUTOCOMMIT"]
    lock_calls = [sql for sql in leader_conn.executed if "pg_try_advisory_lock" in sql]
    unlock_calls = [sql for sql in leader_conn.executed if "pg_advisory_unlock" in sql]
    assert len(lock_calls) == 1
    assert len(unlock_calls) == 1
    assert leader_conn.closed is True
