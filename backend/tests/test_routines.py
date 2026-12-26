"""Scheduled Routines tests: CRUD, bare arrays, schedules, overlap, headless deny, bot tools."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.base import utcnow
from app.db.models import Bot, Routine, RoutineRun, User
from app.services.providers import set_transport_override
from app.services.routines import (
    _running_routines,
    compute_next_run_at,
    parse_schedule_expr,
    run_scheduler_tick,
    wait_for_all_routine_runs,
)
from app.services.tools import BUILTIN_TOOLS, ToolContext
from tests.conftest import create_and_login_user, setup_admin


def _openai_sse(chunks: list[dict]) -> httpx.Response:
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
    lines.append("data: [DONE]\n\n")
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content="".join(lines).encode("utf-8"),
    )


async def _create_mock_provider(client: AsyncClient, token: str, model_id: str = "gpt-test") -> str:
    resp = await client.post(
        "/api/v1/providers",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Mock OpenAI",
            "type": "openai",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test-routine-1234567890",
            "scope": "server",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _create_bot(
    client: AsyncClient,
    token: str,
    provider_id: str,
    *,
    name: str = "RoutineBot",
    model_id: str = "gpt-test",
    enabled_tools: dict | None = None,
    execution_policy: str = "safe_reads_auto",
) -> dict:
    resp = await client.post(
        "/api/v1/bots",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": name,
            "provider_id": provider_id,
            "model_id": model_id,
            "enabled_tools": enabled_tools
            or {"memory": False, "shell": False, "web_search": False, "mcp_server_ids": []},
            "execution_policy": execution_policy,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_schedule_parsing_and_timezone_calculation():
    # Valid 5-field cron evaluated in America/Havana
    cron_expr, interval_s, run_at = parse_schedule_expr("cron", "0 9 * * *", "America/Havana")
    assert cron_expr == "0 9 * * *"
    assert interval_s is None and run_at is None
    base = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)  # 07:00 EST (UTC-5) in Havana
    nxt = compute_next_run_at(
        schedule_type="cron",
        cron_expr=cron_expr,
        interval_seconds=None,
        run_at=None,
        timezone_name="America/Havana",
        after=base,
        initial=True,
    )
    assert nxt is not None
    assert nxt == datetime(2026, 12, 26, 13, 0, tzinfo=UTC)  # 09:00 America/Havana (UTC-4)

    # Interval durations normalized to seconds
    _, sec1, _ = parse_schedule_expr("interval", "15m", "UTC")
    assert sec1 == 900
    _, sec2, _ = parse_schedule_expr("interval", "120", "UTC")
    assert sec2 == 120

    # Once schedule
    _, _, dt_once = parse_schedule_expr("once", "2026-12-31T15:30:00Z", "UTC")
    assert dt_once == datetime(2026, 12, 31, 15, 30, tzinfo=UTC)
    assert (
        compute_next_run_at(
            schedule_type="once",
            cron_expr=None,
            interval_seconds=None,
            run_at=dt_once,
            timezone_name="UTC",
            after=dt_once,
            initial=False,
        )
        is None
    )


@pytest.mark.asyncio
async def test_routines_crud_bare_array_validation_and_isolation(client: AsyncClient):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice@example.test", username="alice"
    )
    bob = await create_and_login_user(
        client, admin["access_token"], email="bob@example.test", username="bob"
    )
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
    bob_h = {"Authorization": f"Bearer {bob['access_token']}"}
    admin_h = {"Authorization": f"Bearer {admin['access_token']}"}

    provider_id = await _create_mock_provider(client, admin["access_token"])
    bot = await _create_bot(client, alice["access_token"], provider_id)

    # Validation rejects 6-field cron & bad timezone
    bad_cron = await client.post(
        "/api/v1/routines",
        headers=alice_h,
        json={
            "bot_id": bot["id"],
            "name": "Bad",
            "prompt": "hi",
            "schedule_type": "cron",
            "schedule_expr": "0 0 9 * * *",
            "timezone": "UTC",
            "delivery_mode": "dedicated",
        },
    )
    assert bad_cron.status_code == 422

    bad_tz = await client.post(
        "/api/v1/routines",
        headers=alice_h,
        json={
            "bot_id": bot["id"],
            "name": "Bad TZ",
            "prompt": "hi",
            "schedule_type": "cron",
            "schedule_expr": "0 9 * * *",
            "timezone": "Mars/Olympus_Mons",
            "delivery_mode": "dedicated",
        },
    )
    assert bad_tz.status_code == 422

    # Create valid routine
    create_resp = await client.post(
        "/api/v1/routines",
        headers=alice_h,
        json={
            "bot_id": bot["id"],
            "name": "Morning Briefing",
            "prompt": "Give me a briefing.",
            "schedule_type": "cron",
            "schedule_expr": "0 8 * * *",
            "timezone": "America/Havana",
            "delivery_mode": "dedicated",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    r = create_resp.json()
    rid = r["id"]
    assert r["schedule_expr"] == "0 8 * * *"
    assert r["delivery_mode"] == "dedicated"
    assert r["is_paused"] is False
    assert r["next_run_at"] is not None

    # List returns bare JSON array
    list_resp = await client.get("/api/v1/routines", headers=alice_h)
    assert list_resp.status_code == 200
    assert isinstance(list_resp.json(), list)
    assert len(list_resp.json()) == 1

    # Strict 404 tenant isolation even for Admins
    for foreign_h in (bob_h, admin_h):
        assert (await client.get(f"/api/v1/routines/{rid}", headers=foreign_h)).status_code == 404
        assert (
            await client.patch(f"/api/v1/routines/{rid}", headers=foreign_h, json={"name": "hack"})
        ).status_code == 404
        assert (
            await client.delete(f"/api/v1/routines/{rid}", headers=foreign_h)
        ).status_code == 404
        assert (
            await client.post(f"/api/v1/routines/{rid}/run", headers=foreign_h)
        ).status_code == 404
        assert (
            await client.get(f"/api/v1/routines/{rid}/runs", headers=foreign_h)
        ).status_code == 404

    # Pause / resume / update / delete
    p_resp = await client.post(f"/api/v1/routines/{rid}/pause", headers=alice_h)
    assert p_resp.status_code == 200 and p_resp.json()["is_paused"] is True

    paused_list = await client.get("/api/v1/routines?status=paused", headers=alice_h)
    assert len(paused_list.json()) == 1

    res_resp = await client.post(f"/api/v1/routines/{rid}/resume", headers=alice_h)
    assert res_resp.status_code == 200 and res_resp.json()["is_paused"] is False

    upd_resp = await client.patch(
        f"/api/v1/routines/{rid}",
        headers=alice_h,
        json={"name": "Evening Briefing", "schedule_type": "interval", "schedule_expr": "1h"},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["name"] == "Evening Briefing"
    assert upd_resp.json()["schedule_expr"] == "3600"

    del_resp = await client.delete(f"/api/v1/routines/{rid}", headers=alice_h)
    assert del_resp.status_code == 204
    assert (await client.get(f"/api/v1/routines/{rid}", headers=alice_h)).status_code == 404


@pytest.mark.asyncio
async def test_manual_run_on_paused_routine_keeps_paused_and_existing_thread(client: AsyncClient):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="alice2@example.test", username="alice2"
    )
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
    provider_id = await _create_mock_provider(client, admin["access_token"])
    bot = await _create_bot(client, alice["access_token"], provider_id)

    conv_resp = await client.post(
        "/api/v1/conversations",
        headers=alice_h,
        json={"bot_id": bot["id"], "title": "Routine Thread"},
    )
    conv_id = conv_resp.json()["id"]

    async def _mock_handler(request: httpx.Request) -> httpx.Response:
        return _openai_sse(
            [
                {"choices": [{"delta": {"content": "Hello from routine!"}, "finish_reason": None}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            ]
        )

    set_transport_override(httpx.MockTransport(_mock_handler))

    r_resp = await client.post(
        "/api/v1/routines",
        headers=alice_h,
        json={
            "bot_id": bot["id"],
            "name": "Paused Manual Test",
            "prompt": "Report status",
            "schedule_type": "interval",
            "schedule_expr": "3600",
            "timezone": "UTC",
            "delivery_mode": "existing",
            "conversation_id": conv_id,
        },
    )
    rid = r_resp.json()["id"]
    await client.post(f"/api/v1/routines/{rid}/pause", headers=alice_h)

    run_resp = await client.post(f"/api/v1/routines/{rid}/run", headers=alice_h)
    assert run_resp.status_code == 202, run_resp.text
    await wait_for_all_routine_runs()

    # Still paused after manual run
    r_after = (await client.get(f"/api/v1/routines/{rid}", headers=alice_h)).json()
    assert r_after["is_paused"] is True
    assert r_after["last_status"] == "success"
    assert r_after["last_run_at"] is not None

    runs = (await client.get(f"/api/v1/routines/{rid}/runs", headers=alice_h)).json()
    assert isinstance(runs, list) and len(runs) == 1
    assert runs[0]["status"] == "success"
    assert runs[0]["conversation_id"] == conv_id
    assert runs[0]["output_summary"] == "Hello from routine!"


@pytest.mark.asyncio
async def test_scheduler_no_catchup_overlap_skip_and_inactive_user_skip(
    client: AsyncClient, db_session: AsyncSession, test_settings: Settings
):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="sched@example.test", username="scheduser"
    )
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
    provider_id = await _create_mock_provider(client, admin["access_token"])
    bot = await _create_bot(client, alice["access_token"], provider_id)

    calls = 0

    async def _mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _openai_sse(
            [
                {"choices": [{"delta": {"content": "Tick OK"}, "finish_reason": None}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            ]
        )

    set_transport_override(httpx.MockTransport(_mock_handler))

    r_resp = await client.post(
        "/api/v1/routines",
        headers=alice_h,
        json={
            "bot_id": bot["id"],
            "name": "Hourly Check",
            "prompt": "Check",
            "schedule_type": "interval",
            "schedule_expr": "3600",
            "timezone": "UTC",
            "delivery_mode": "dedicated",
        },
    )
    rid = uuid.UUID(r_resp.json()["id"])

    # Simulate 5 hours of downtime: next_run_at far in the past
    now = utcnow()
    r_row = (await db_session.execute(select(Routine).where(Routine.id == rid))).scalar_one()
    r_row.next_run_at = now - timedelta(hours=5)
    await db_session.commit()

    started = await run_scheduler_tick(test_settings, now=now)
    assert started == 1
    await wait_for_all_routine_runs()
    assert calls == 1  # single run, NO catch-up storm

    # Second tick immediately should run 0 times because next_run_at jumped into the future
    started2 = await run_scheduler_tick(test_settings, now=now + timedelta(seconds=30))
    assert started2 == 0
    await db_session.refresh(r_row)
    nxt = r_row.next_run_at
    if nxt.tzinfo is None:
        nxt = nxt.replace(tzinfo=UTC)
    assert nxt > now + timedelta(minutes=50)

    # Overlap prevention records a 'skipped' run
    _running_routines.add(rid)
    try:
        skip_resp = await client.post(f"/api/v1/routines/{rid}/run", headers=alice_h)
        assert skip_resp.status_code == 202
        assert skip_resp.json()["status"] == "skipped"
    finally:
        _running_routines.discard(rid)

    # Inactive owner is skipped by scheduler
    user_row = (
        await db_session.execute(select(User).where(User.id == uuid.UUID(alice["user"]["id"])))
    ).scalar_one()
    user_row.is_active = False
    r_row.next_run_at = now - timedelta(minutes=5)
    await db_session.commit()

    started3 = await run_scheduler_tick(test_settings, now=now)
    assert started3 == 0
    runs = (
        (
            await db_session.execute(
                select(RoutineRun).where(
                    RoutineRun.routine_id == rid, RoutineRun.status == "skipped"
                )
            )
        )
        .scalars()
        .all()
    )
    assert any("inactive" in (x.error or "").lower() for x in runs)


@pytest.mark.asyncio
async def test_headless_routine_fast_denies_approval_required_tools(
    client: AsyncClient, db_session: AsyncSession
):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="head@example.test", username="headuser"
    )
    alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
    provider_id = await _create_mock_provider(client, admin["access_token"])
    bot = await _create_bot(
        client,
        alice["access_token"],
        provider_id,
        enabled_tools={"memory": False, "shell": True, "web_search": False, "mcp_server_ids": []},
        execution_policy="safe_reads_auto",
    )

    seen_tool_messages: list[dict] = []
    turn = 0

    async def _mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn
        body = json.loads(request.content.decode("utf-8"))
        for m in body.get("messages", []):
            if m.get("role") == "tool":
                seen_tool_messages.append(m)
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
                                            "id": "call_shell_1",
                                            "function": {
                                                "name": "shell_exec",
                                                "arguments": '{"command": "echo hi"}',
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
                {"choices": [{"delta": {"content": "Handled denial."}, "finish_reason": None}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            ]
        )

    set_transport_override(httpx.MockTransport(_mock_handler))

    r_resp = await client.post(
        "/api/v1/routines",
        headers=alice_h,
        json={
            "bot_id": bot["id"],
            "name": "Shell Attempt",
            "prompt": "Try running shell",
            "schedule_type": "interval",
            "schedule_expr": "3600",
            "timezone": "UTC",
            "delivery_mode": "dedicated",
        },
    )
    rid = r_resp.json()["id"]
    run_resp = await client.post(f"/api/v1/routines/{rid}/run", headers=alice_h)
    assert run_resp.status_code == 202
    await asyncio.wait_for(wait_for_all_routine_runs(), timeout=5.0)

    assert seen_tool_messages, "Expected tool denial message sent back to model"
    payload = json.loads(seen_tool_messages[0]["content"])
    assert payload["status"] == "denied"
    assert payload["reason"] == "approval_required_in_headless_routine"


@pytest.mark.asyncio
async def test_routine_bot_tools_crud(
    client: AsyncClient, db_session: AsyncSession, test_settings: Settings
):
    admin = await setup_admin(client)
    alice = await create_and_login_user(
        client, admin["access_token"], email="rtool@example.test", username="rtooluser"
    )
    user_id = uuid.UUID(alice["user"]["id"])
    bot_row = (await db_session.execute(select(Bot).where(Bot.user_id == user_id))).scalar_one()

    ctx = ToolContext(
        db=db_session,
        settings=test_settings,
        user_id=user_id,
        bot_id=bot_row.id,
        conversation_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
    )

    created = await BUILTIN_TOOLS["routine_create"].handler(
        ctx,
        {
            "name": "Tool Routine",
            "prompt": "Ping",
            "schedule_type": "interval",
            "schedule_expr": "30m",
        },
    )
    assert created.status == "done", created.error
    rid = created.output["id"]

    listed = await BUILTIN_TOOLS["routine_list"].handler(ctx, {})
    assert listed.status == "done"
    assert any(r["id"] == rid for r in listed.output["routines"])

    updated = await BUILTIN_TOOLS["routine_update"].handler(
        ctx, {"routine_id": rid, "is_paused": True, "name": "Renamed"}
    )
    assert updated.status == "done"
    assert updated.output["is_paused"] is True
    assert updated.output["name"] == "Renamed"

    deleted = await BUILTIN_TOOLS["routine_delete"].handler(ctx, {"routine_id": rid})
    assert deleted.status == "done"
    assert deleted.output["deleted"] is True
