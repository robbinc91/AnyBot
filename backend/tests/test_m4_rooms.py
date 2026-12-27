"""Milestone 4 tests: multi-bot group rooms (§16.3, §16.4, AC-13.6..AC-13.10)."""

import asyncio
import json
import uuid
from collections.abc import Callable
from typing import Any

import httpx
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.rate_limit import get_redis_client
from app.schemas.conversations import RoomParticipantOut
from app.services.providers import set_transport_override
from app.services.rooms import parse_bot_mentions, room_events_redis_key, wait_for_all_room_runs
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
    return ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode()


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
    return ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode()


def _make_mock_llm(handler: Callable[[dict[str, Any]], Any]) -> httpx.MockTransport:
    async def _dispatch(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            res = handler(body)
            if asyncio.iscoroutine(res):
                res = await res
            if isinstance(res, httpx.Response):
                return res
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=res)
        return httpx.Response(404, json={"error": "unexpected"})

    return httpx.MockTransport(_dispatch)


async def _setup_room_fixture(client: AsyncClient):
    admin_headers, admin_tok = await _setup_admin_headers(client)
    prov_id = (
        await client.post(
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
    ).json()["id"]

    async def make_bot(name: str, prompt: str, **extra: Any) -> dict[str, Any]:
        payload = {
            "name": name,
            "system_prompt": prompt,
            "provider_id": prov_id,
            "model_id": "gpt-4o-mini",
            **extra,
        }
        r = await client.post("/api/v1/bots", headers=admin_headers, json=payload)
        assert r.status_code == 201, r.text
        return r.json()

    alpha = await make_bot("Alpha", "ROLE:ALPHA")
    beta = await make_bot("Beta", "ROLE:BETA", enabled_tools={"shell": True})
    gamma = await make_bot("Backend Engineer", "ROLE:GAMMA")
    return admin_headers, admin_tok, prov_id, alpha, beta, gamma


def test_parse_bot_mentions_longest_match_code_spans_and_boundaries():
    p_alpha = RoomParticipantOut(bot_id=uuid.uuid4(), name="Alpha", position=0)
    p_alpha_dup = RoomParticipantOut(bot_id=uuid.uuid4(), name="Alpha", position=1)
    p_backend = RoomParticipantOut(bot_id=uuid.uuid4(), name="Backend Engineer", position=2)
    p_back = RoomParticipantOut(bot_id=uuid.uuid4(), name="Backend", position=3)
    parts = [p_alpha, p_alpha_dup, p_backend, p_back]

    text = (
        "Ignore `@Alpha` and ```\n@Backend Engineer\n``` "
        "and bob@Alpha.com and @Alphabet. "
        'Please ask @"Backend Engineer" then @alpha then @Backend and @alpha again.'
    )
    hits = parse_bot_mentions(text, parts)
    assert [h.bot_id for h in hits] == [p_backend.bot_id, p_alpha.bot_id, p_back.bot_id]

    hits_no_self = parse_bot_mentions("@Alpha ask @Backend", parts, exclude_bot_id=p_alpha.bot_id)
    assert [h.bot_id for h in hits_no_self] == [p_back.bot_id]


async def test_room_crud_invariants_tenant_isolation_and_legacy_conversations(client: AsyncClient):
    admin_headers, admin_tok, prov_id, alpha, beta, gamma = await _setup_room_fixture(client)
    other_headers = await _create_user_headers(client, admin_tok, "eve")
    eve_bot = (
        await client.post(
            "/api/v1/bots",
            headers=other_headers,
            json={"name": "EveBot", "provider_id": prov_id, "model_id": "gpt-4o-mini"},
        )
    ).json()

    assert (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={"title": "Bad", "bot_ids": [alpha["id"], alpha["id"]]},
        )
    ).status_code == 422

    assert (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={"title": "Bad", "bot_ids": [alpha["id"], eve_bot["id"]]},
        )
    ).status_code == 404

    assert (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={"title": "Bad", "bot_ids": [alpha["id"], beta["id"]], "max_bot_turns": 11},
        )
    ).status_code == 422

    assert (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={
                "title": "Bad",
                "bot_ids": [alpha["id"], beta["id"]],
                "routing_mode": "coordinator",
                "coordinator_bot_id": gamma["id"],
            },
        )
    ).status_code == 422

    room = (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={
                "title": "War Room",
                "bot_ids": [alpha["id"], beta["id"]],
                "routing_mode": "coordinator",
                "coordinator_bot_id": alpha["id"],
                "max_bot_turns": 4,
            },
        )
    ).json()
    assert room["kind"] == "room"
    assert len(room["participants"]) == 2

    default_convs = (await client.get("/api/v1/conversations", headers=admin_headers)).json()
    assert all(c["id"] != room["id"] for c in default_convs)
    room_convs = (await client.get("/api/v1/conversations?kind=room", headers=admin_headers)).json()
    assert [c["id"] for c in room_convs] == [room["id"]]

    bad_send = await client.post(
        f"/api/v1/conversations/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "wrong endpoint"},
    )
    assert bad_send.status_code == 400
    assert f"/api/v1/rooms/{room['id']}/messages" in bad_send.text

    assert (
        await client.get(f"/api/v1/rooms/{room['id']}", headers=other_headers)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/rooms/{room['id']}", headers=other_headers, json={"title": "Hacked"}
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/rooms/{room['id']}", headers=other_headers)
    ).status_code == 404

    added = await client.post(
        f"/api/v1/rooms/{room['id']}/participants",
        headers=admin_headers,
        json={"bot_id": gamma["id"]},
    )
    assert added.status_code == 200
    assert len(added.json()["participants"]) == 3

    dup_add = await client.post(
        f"/api/v1/rooms/{room['id']}/participants",
        headers=admin_headers,
        json={"bot_id": gamma["id"]},
    )
    assert dup_add.status_code == 409

    removed_coord = await client.delete(
        f"/api/v1/rooms/{room['id']}/participants/{alpha['id']}",
        headers=admin_headers,
    )
    assert removed_coord.status_code == 200
    assert removed_coord.json()["coordinator_bot_id"] == beta["id"]

    too_few = await client.delete(
        f"/api/v1/rooms/{room['id']}/participants/{gamma['id']}",
        headers=admin_headers,
    )
    assert too_few.status_code == 422

    del_bot = await client.delete(f"/api/v1/bots/{gamma['id']}", headers=admin_headers)
    assert del_bot.status_code == 204
    after_del = (await client.get(f"/api/v1/rooms/{room['id']}", headers=admin_headers)).json()
    assert len(after_del["participants"]) == 1
    assert after_del["coordinator_bot_id"] == beta["id"]
    blocked_send = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "hello"},
    )
    assert blocked_send.status_code == 400

    # Deleting the coordinator itself clears coordinator_bot_id when < 2 remain (§16.4 #8).
    del_coord = await client.delete(f"/api/v1/bots/{beta['id']}", headers=admin_headers)
    assert del_coord.status_code == 204
    after_coord_del = (
        await client.get(f"/api/v1/rooms/{room['id']}", headers=admin_headers)
    ).json()
    assert after_coord_del["participants"] == []
    assert after_coord_del["coordinator_bot_id"] is None


async def test_room_routing_mentions_turn_cap_and_partial_error(client: AsyncClient):
    """M5 leader routing: leader receives message, assigns member, writes answer (AC-14.15)."""
    admin_headers, _, _, alpha, beta, gamma = await _setup_room_fixture(client)

    room = (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={
                "title": "Design Review",
                "bot_ids": [alpha["id"], beta["id"], gamma["id"]],
                "routing_mode": "round_robin",
                "max_bot_turns": 3,
            },
        )
    ).json()
    assert room["routing_mode"] == "leader"
    assert room["leader_bot_id"] == alpha["id"]

    alpha_calls = 0

    def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal alpha_calls
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        has_tool_res = any(m["role"] == "tool" for m in body["messages"])
        if "ROLE:ALPHA" in sys_txt:
            alpha_calls += 1
            if alpha_calls == 1 and not has_tool_res:
                assert "Beta" in sys_txt
                return _openai_tool_call_sse(
                    "asgn_1", "assign_to_member", {"bot": "Beta", "task": "Give design feedback"}
                )
            if alpha_calls == 2:
                return _openai_text_sse("Assigned to Beta.")
            return _openai_text_sse("Alpha final answer incorporating Beta.")
        if "ROLE:BETA" in sys_txt:
            return _openai_text_sse("Beta feedback here.")
        return _openai_text_sse("Gamma direct answer.")

    set_transport_override(_make_mock_llm(llm_handler))

    r1 = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "Hey @Beta start discussion"},
    )
    assert r1.status_code == 200
    evs = _parse_sse(r1.text)
    turns = [data for _, ev, data in evs if ev == "turn_start"]
    assert [t["bot_name"] for t in turns] == ["Alpha", "Beta", "Alpha"]
    assert [t["team_role"] for t in turns] == ["leader_plan", "member", "final_answer"]
    end_ev = [data for _, ev, data in evs if ev == "room_run_end"][0]
    assert end_ev["turns_executed"] == 3
    assert end_ev["status"] == "completed"
    assert end_ev["stopped"] is False

    for _, ev, data in evs:
        if ev in ("message_start", "token", "message_end"):
            assert data.get("bot_id")
            assert data.get("bot_name")

    msgs = (await client.get(f"/api/v1/rooms/{room['id']}/messages", headers=admin_headers)).json()
    assistant_msgs = [m for m in msgs if m["role"] == "assistant"]
    assert [m["sender_bot_name"] for m in assistant_msgs] == ["Alpha", "Beta", "Alpha"]
    assert [m["team_role"] for m in assistant_msgs] == ["leader_plan", "member", "final_answer"]

    await client.patch(
        f"/api/v1/rooms/{room['id']}",
        headers=admin_headers,
        json={"leader_bot_id": gamma["id"]},
    )
    r2 = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "No mentions here"},
    )
    evs2 = _parse_sse(r2.text)
    assert [d["bot_name"] for _, e, d in evs2 if e == "turn_start"] == ["Backend Engineer"]
    assert any(e == "team_role_update" and d["team_role"] == "final_answer" for _, e, d in evs2)

    # Partial error: leader assigns Alpha, Alpha errors, leader reports failure in final_answer.
    gamma_step = 0

    def partial_err_handler(body: dict[str, Any]) -> bytes | httpx.Response:
        nonlocal gamma_step
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        has_tool_res = any(m["role"] == "tool" for m in body["messages"])
        if "ROLE:ALPHA" in sys_txt:
            return httpx.Response(500, json={"error": {"message": "boom"}})
        gamma_step += 1
        if gamma_step == 1 and not has_tool_res:
            return _openai_tool_call_sse(
                "asgn_err", "assign_to_member", {"bot": "Alpha", "task": "Try this"}
            )
        if gamma_step == 2:
            return _openai_text_sse("Delegating to Alpha.")
        return _openai_text_sse("Alpha failed, reporting back.")

    set_transport_override(_make_mock_llm(partial_err_handler))
    r3 = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "Trigger partial error"},
    )
    evs3 = _parse_sse(r3.text)
    end3 = [d for _, e, d in evs3 if e == "room_run_end"][0]
    assert end3["status"] == "partial_error"
    assert end3["turns_executed"] == 3


async def test_room_stop_concurrency_409_and_reattach(client: AsyncClient):
    admin_headers, _, _, alpha, beta, _ = await _setup_room_fixture(client)
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={"title": "Stop Test", "bot_ids": [alpha["id"], beta["id"]]},
        )
    ).json()

    async def slow_handler(body: dict[str, Any]) -> bytes:
        await asyncio.sleep(0.35)
        return _openai_text_sse("finished")

    set_transport_override(_make_mock_llm(slow_handler))

    async def _send_first() -> httpx.Response:
        return await client.post(
            f"/api/v1/rooms/{room['id']}/messages",
            headers=admin_headers,
            json={"content": "Go slow"},
        )

    first_task = asyncio.create_task(_send_first())
    await asyncio.sleep(0.08)

    conflict = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "Too soon"},
    )
    assert conflict.status_code == 409

    stop_res = await client.post(f"/api/v1/rooms/{room['id']}/stop", headers=admin_headers)
    assert stop_res.status_code == 200
    stop_body = stop_res.json()
    assert stop_body["stopped"] is True
    assert stop_body["room_id"] == room["id"]
    assert "active_message_id" in stop_body

    first_resp = await first_task
    evs = _parse_sse(first_resp.text)
    end_ev = [d for _, e, d in evs if e == "room_run_end"][0]
    assert end_ev["stopped"] is True
    assert end_ev["status"] == "stopped"

    set_transport_override(_make_mock_llm(lambda _b: _openai_text_sse("Back online!")))
    second = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "New run"},
    )
    assert second.status_code == 200
    evs2 = _parse_sse(second.text)
    assert [d for _, e, d in evs2 if e == "room_run_end"][0]["status"] == "completed"

    all_ids = [eid for eid, _, _ in evs2 if eid is not None]
    assert all_ids == sorted(all_ids)
    mid_seq = all_ids[len(all_ids) // 2]
    replay = await client.get(
        f"/api/v1/rooms/{room['id']}/stream?after_seq={mid_seq}",
        headers=admin_headers,
    )
    assert replay.status_code == 200
    replay_evs = _parse_sse(replay.text)
    assert replay_evs
    assert all((eid or 0) > mid_seq for eid, _, _ in replay_evs)
    assert replay_evs[-1][1] == "room_run_end"

    await wait_for_all_room_runs()


async def test_room_files_and_bot_attributed_tool_approval(client: AsyncClient):
    admin_headers, _, _, alpha, beta, _ = await _setup_room_fixture(client)
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={"title": "Files & Tools", "bot_ids": [alpha["id"], beta["id"]]},
        )
    ).json()

    up = await client.post(
        "/api/v1/files",
        headers=admin_headers,
        files={"file": ("notes.txt", b"Secret project note XYZ", "text/plain")},
    )
    assert up.status_code == 201
    file_id = up.json()["id"]

    alpha_step = 0
    beta_step = 0

    def llm_handler(body: dict[str, Any]) -> bytes:
        nonlocal alpha_step, beta_step
        sys_txt = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
        has_tool_res = any(m["role"] == "tool" for m in body["messages"])
        joined = json.dumps(body["messages"])
        assert "Secret project note XYZ" in joined
        if "ROLE:BETA" in sys_txt:
            beta_step += 1
            if beta_step == 1:
                return _openai_tool_call_sse("rsh_1", "shell_exec", {"command": "echo room-ok"})
            return _openai_text_sse("Beta finished tool call.")
        alpha_step += 1
        if alpha_step == 1 and not has_tool_res:
            return _openai_tool_call_sse(
                "asgn_b", "assign_to_member", {"bot": "Beta", "task": "Run shell command"}
            )
        if alpha_step == 2:
            return _openai_text_sse("Alpha assigned Beta.")
        return _openai_text_sse("Alpha final answer.")

    set_transport_override(_make_mock_llm(llm_handler))

    async def _approve_beta() -> None:
        for _ in range(50):
            r = await client.get("/api/v1/approvals?status=pending", headers=admin_headers)
            rows = r.json()
            if rows:
                assert rows[0]["bot_id"] == beta["id"]
                assert rows[0]["bot_name"] == "Beta"
                ok = await client.post(
                    f"/api/v1/approvals/{rows[0]['id']}/approve", headers=admin_headers
                )
                assert ok.status_code == 200
                return
            await asyncio.sleep(0.05)
        raise AssertionError("Room pending approval never appeared")

    approver = asyncio.create_task(_approve_beta())
    resp = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "Review file and run @Beta shell", "file_ids": [file_id]},
    )
    await approver
    assert resp.status_code == 200
    evs = _parse_sse(resp.text)
    app_evs = [d for _, e, d in evs if e == "tool_approval_required"]
    assert len(app_evs) == 1
    assert app_evs[0]["bot_id"] == beta["id"]
    assert app_evs[0]["bot_name"] == "Beta"

    msgs = (await client.get(f"/api/v1/rooms/{room['id']}/messages", headers=admin_headers)).json()
    assert msgs[0]["files"][0]["id"] == file_id


async def test_room_message_start_carries_persisted_user_message_id(client: AsyncClient):
    """BUG-M4-02 regression: message_start.user_message_id is the persisted user message."""
    admin_headers, _, prov_id, alpha, beta, _ = await _setup_room_fixture(client)
    room = (
        await client.post(
            "/api/v1/rooms",
            headers=admin_headers,
            json={
                "title": "SSE IDs",
                "bot_ids": [alpha["id"], beta["id"]],
                "routing_mode": "round_robin",
                "max_bot_turns": 2,
            },
        )
    ).json()

    set_transport_override(_make_mock_llm(lambda _b: _openai_text_sse("Bot reply.")))

    async def _persisted_ids() -> tuple[list[str], set[str]]:
        msgs = (
            await client.get(f"/api/v1/rooms/{room['id']}/messages", headers=admin_headers)
        ).json()
        users = [m["id"] for m in msgs if m["role"] == "user"]
        assistants = {m["id"] for m in msgs if m["role"] == "assistant"}
        return users, assistants

    def _assert_starts(
        events: list[tuple[int | None, str, dict[str, Any]]],
        expected_user_id: str,
        assistant_ids: set[str],
        *,
        min_starts: int,
    ) -> None:
        starts = [d for _, e, d in events if e == "message_start"]
        assert len(starts) >= min_starts
        for start in starts:
            assert start["user_message_id"] == expected_user_id
            assert start["user_message_id"] != start["message_id"]
            assert start["message_id"] in assistant_ids

    # Initial user message: leader replies directly (1 turn relabeled final_answer).
    r1 = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "Hello room"},
    )
    assert r1.status_code == 200
    await wait_for_all_room_runs()
    users, assistants = await _persisted_ids()
    assert len(users) == 1
    _assert_starts(_parse_sse(r1.text), users[0], assistants, min_starts=1)

    # Second user message in the same room must reference the new user message only.
    r2 = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "Second message @Alpha"},
    )
    assert r2.status_code == 200
    await wait_for_all_room_runs()
    users2, assistants2 = await _persisted_ids()
    assert len(users2) == 2 and users2[1] != users[0]
    _assert_starts(_parse_sse(r2.text), users2[-1], assistants2, min_starts=1)

    # Redis replay of the finished run keeps the same IDs.
    redis_replay = await client.get(
        f"/api/v1/rooms/{room['id']}/stream?after_seq=0", headers=admin_headers
    )
    assert redis_replay.status_code == 200
    redis_evs = _parse_sse(redis_replay.text)
    assert any(e == "turn_start" for _, e, _ in redis_evs)
    _assert_starts(redis_evs, users2[-1], assistants2, min_starts=1)

    # DB fallback replay (Redis event log expired/cleared) also carries user_message_id.
    redis = await get_redis_client(get_settings())
    await redis.delete(room_events_redis_key(uuid.UUID(room["id"])))
    db_replay = await client.get(f"/api/v1/rooms/{room['id']}/stream", headers=admin_headers)
    assert db_replay.status_code == 200
    db_evs = _parse_sse(db_replay.text)
    db_starts = [d for _, e, d in db_evs if e == "message_start"]
    assert db_starts
    db_turns = [d for _, e, d in db_evs if e == "turn_start"]
    assert len(db_turns) == len(db_starts)
    for turn in db_turns:
        assert turn["room_id"] == room["id"]
        assert "avatar_icon" in turn
        assert turn["turn_index"] >= 1
        assert turn["max_turns"] >= 1
    user_seq_ids = set(users2)
    for start in db_starts:
        assert start["user_message_id"] in user_seq_ids
        assert start["user_message_id"] != start["message_id"]
    assert db_starts[-1]["user_message_id"] == users2[-1]

    # Error-path message_start (no provider configured) also carries the user message ID.
    dis = await client.patch(
        f"/api/v1/providers/{prov_id}", headers=admin_headers, json={"is_enabled": False}
    )
    assert dis.status_code == 200, dis.text
    r3 = await client.post(
        f"/api/v1/rooms/{room['id']}/messages",
        headers=admin_headers,
        json={"content": "No provider now"},
    )
    assert r3.status_code == 200
    await wait_for_all_room_runs()
    users3, assistants3 = await _persisted_ids()
    assert len(users3) == 3
    evs3 = _parse_sse(r3.text)
    assert any(e == "error" and d.get("code") == "no_provider_configured" for _, e, d in evs3)
    _assert_starts(evs3, users3[-1], assistants3, min_starts=1)
