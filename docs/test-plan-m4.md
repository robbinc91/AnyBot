# AnyBot — Milestone 4 Test Plan

**Project:** `anybot` (AnyBot)
**Task:** M4-QA-1 (Phase 1 — test plan; Phase 2 — execution & verdict)
**Owner:** QA Engineer
**Branch:** `qa/m4-test-plan` (from `main` @ `f11132b`)
**Sources:** [`docs/requirements.md`](requirements.md) §4.13 (`AC-13.1` – `AC-13.13`), §5 NFRs; [`docs/architecture.md`](architecture.md) §4 (schema), §6 (API contract), §6.3 (SSE schema), §6.4 (streaming/cancellation), §13 (M1 rulings), §14 (M2 rulings), §15 (M3 rulings), §16 (M4 architecture); [`docs/status.md`](status.md) (M4 task breakdown `M4-BE-1`, `M4-FE-1`, `M4-FE-2`, `M4-QA-1`); [`docs/test-plan-m3.md`](test-plan-m3.md) (structure & conventions); backend/PWA/Flutter source on `main` @ `f11132b` (`backend/app/db/models.py`, `backend/app/schemas/{bots,conversations}.py`, `backend/app/services/{bots,conversations,chat,approvals,tools,routines}.py`, `backend/app/api/v1/{bots,conversations,files,approvals}.py`, `backend/alembic/versions/`, `frontend/src/`, `clients/anybot_app/lib/`)
**Status:** Ready for Tech Lead review

---

## 1. Purpose & Scope

This plan defines how Milestone 4 (Multi-Bot Collaboration — direct 1:1 bot-to-bot delegation and multi-bot group rooms) is verified before it is declared done. It maps **every** M4 acceptance criterion (`AC-13.1` … `AC-13.13`, 13 criteria) and the M4-relevant security, concurrency, reliability and regression requirements to concrete, executable test cases across five layers, and gates the release on full Milestone 1–3 regression runs (backend, PWA, Flutter and live API/E2E suites), since M4 changes the shared backend schema and contract consumed by all clients.

| Layer | Tooling | Target |
| :--- | :--- | :--- |
| **L1 — Backend unit, DB/migration & static** | backend `pytest` (service/unit tests with scripted fake LLM adapters), `ruff check`, Alembic `upgrade`/`downgrade` on Postgres 16, `psql` catalog inspection, `grep`/`git ls-files` scans | Alembic `0004_m4_multibot` schema, `EnabledTools` delegation fields, `delegate_to_bot` / `list_collaborator_bots` resolution & guardrails (depth, cycle, timeout, approvals), `@BotName` mention parser, routing/turn-cap orchestrator, room SSE event shapes, tenant-scoped queries |
| **L2 — Backend live-API & security integration (Postgres 16 Docker Compose)** | `qa/api/test_m4_live.py` (pytest + `httpx`/SSE client) and `curl` probes against the QA Compose stack with the QA mock LLM (`qa/mock_llm/server.py`), `psql` and `redis-cli` assertions | Real `/api/v1` contract: bot collaboration settings, sync/async delegation, audit trail & `GET /conversations/{id}/delegations`, room CRUD/participants, mention/round-robin/coordinator routing, turn caps, Stop, attributed SSE + re-attach, files/vision, tool/approval cards, cross-user isolation, concurrency, restart recovery |
| **L3 — PWA frontend unit/Vitest & Playwright E2E** | `npm run typecheck`, `npm run lint`, `npm test` (Vitest + Testing Library), `npm run build`, Playwright (`qa/e2e/m4_e2e.mjs`) at desktop `1280×800` and mobile `390×844` viewports against the QA stack | `AC-13.11`: room CRUD & settings UI, participant management, `@` mention autocomplete, bot-attributed bubbles, Stop, room files/approvals, delegation cards, Bot editor collaboration settings |
| **L4 — Flutter client unit/widget/live-API & Android APK / Windows layout parity** | `flutter analyze`, `flutter test` (unit + widget at `< 840dp` and `>= 840dp`, keyboard shortcuts), Dart live-API tests against the QA stack, `make build-android-apk` + `aapt2`/unzip manifest inspection, Windows CI workflow audit (`AC-12.14` artifacts still produced) | `AC-13.12`: full M4 parity on Android (adaptive mobile) and Windows (multi-pane + shortcuts): rooms, participants/routing, mention picker, attributed streaming & re-attach, Stop, files/approvals, delegation cards, collaboration settings |
| **L5 — M1–M3 regression gate** | backend `pytest` + `ruff`, PWA typecheck/lint/Vitest/build, Flutter `analyze`/`test`, `qa/api/test_m1_live.py`, `qa/api/test_m2_live.py`, `qa/e2e/m1_e2e.mjs`, `qa/e2e/m2_e2e.mjs`, M3 Flutter live-API suite, migration upgrade from an M3 database, Compose smoke | `AC-13.13`: existing 1:1 chats, routines, memories, files, MCP and M1–M3 API/client behaviours remain backward-compatible with zero regressions |

**In scope:** backend multi-bot schema, delegation tools and guardrails, group-room REST/SSE contract and orchestrator; PWA (`frontend/`) M4 UI; Flutter (`clients/anybot_app/`) M4 UI on Android and Windows layouts; tenant isolation and approval safety for delegated/room runs; M1–M3 regression.
**Out of scope:** multi-user rooms (rooms contain only bots owned by one user), bot-to-bot voice, push notifications, real paid LLM keys (QA mock LLM only unless the user provides keys), performance/load targets (none defined), iOS/macOS/Linux/web Flutter targets, pushing to remote or running CI without user approval.

### 1.1 Test case ID convention

`<LAYER>-<AREA>-<nn>`, extending the M1–M3 convention. Numbers are contiguous from `01` within each `<LAYER>-<AREA>` group.

- Layer prefix: `UT` (L1 backend unit/DB/migration/static), `IT` (L2 live-API & security integration), `PW` (L3 PWA Vitest/Playwright), `FL` (L4 Flutter unit/widget/live-API/APK/Windows), `REG` (L5 regression).
- Area: `MIG` (migration/schema), `BOT` (bot collaboration settings), `DEL` (delegation tool, guardrails, audit, approvals), `ROOM` (room CRUD/participants), `MEN` (`@BotName` mentions), `RTE` (default routing), `TURN` (turn caps/loop prevention), `STOP` (Stop control), `SSE` (attributed streaming/re-attach), `FILE` (files/vision), `TOOL` (tool-call/approval cards), `SEC` (isolation/security), `CON` (concurrency/reliability), `UI` (layout/shortcuts), `APK` (Android build), `WIN` (Windows layout/CI), `M1`, `M2`, `M3`, `M4` (regression).
- Priority: **P0** = blocking for M4 release; **P1** = should pass, non-blocking if documented and accepted by the Tech Lead; **P2** = informational.
- Cases whose expected result depends on an open ruling say "per ruling (§13 #n)"; they are executed against the ruling once recorded, and until then the observed behaviour is recorded without a pass/fail.

### 1.2 Contract facts & assumptions used by this plan

Facts are verified in backend/client source on `main` @ `f11132b`; M4 contract items come from architecture §16. Where §16 is silent or conflicts with existing code, the plan states the assumption and lists it in §13 for a Tech Lead ruling.

| Topic | Fact / assumption | Source |
| :--- | :--- | :--- |
| Existing `conversations.kind` | Column already exists: `TEXT NOT NULL DEFAULT 'chat'`; values in use are `'chat'` (1:1 chats) and `'routine'` (dedicated routine conversations). §16.1 says `kind VARCHAR(16) NOT NULL DEFAULT 'direct'` (`'direct'` \| `'room'`). | `backend/app/db/models.py` `Conversation.kind`; `0001_m1_initial_schema.py`; `services/conversations.py` (`kind="chat"`); `services/routines.py` (`kind="routine"`); §16.1 #3 |
| Client use of `kind` | `ConversationOut.kind: str` is returned by the API; Flutter `Conversation.kind` defaults to `'chat'`; PWA type `kind: string`. | `schemas/conversations.py`; `clients/anybot_app/lib/features/chat/models/conversation.dart` |
| Bot names | `bots.name` is `TEXT`, 1–120 chars, trimmed, **not unique** per user; duplicate creates `"<name> (copy)"`. §16.2 resolves `target_bot` "by UUID or case-insensitive exact name". | `models.py` `Bot`; `services/bots.py` |
| `EnabledTools` | `memory`, `shell`, `web_search`, `mcp_server_ids`; Pydantic v2 ignores unknown keys by default. `PATCH /bots/{id}` replaces the whole `enabled_tools` object when present. Routine tools are always registered. | `schemas/bots.py`; `services/bots.py` `update_bot`; `services/tools.py` `get_enabled_tools_for_bot` |
| Bot deletion | `DELETE /bots/{id}?conversations=archive\|delete`: archive sets `bot_id=NULL, is_archived=true` on conversations with that `bot_id`; delete removes conversations with that `bot_id`. §16.1 makes `conversation_participants.bot_id` `ON DELETE CASCADE` and `coordinator_bot_id` `ON DELETE SET NULL`. | `services/bots.py` `delete_bot`; `api/v1/bots.py` |
| Conversation endpoints | `GET/PATCH/DELETE /conversations/{id}`, `GET/POST /conversations/{id}/messages`, `POST /conversations/{id}/messages/{message_id}/stop`, `GET /conversations/{id}/stream` operate on any owned conversation regardless of `kind`. Archived conversations reject sends with `409 conversation_archived`. | `api/v1/conversations.py`; `services/chat.py` `start_chat_stream` |
| Stop (1:1) | Redis key per **message** (`cancel_redis_key(message_id)`, TTL 300 s) + pub/sub + in-process `cancel_event`; Stop during `awaiting_approval` cancels the wait and ends `stopped`. `StopGenerationOut = {ok, message_id, status}`. | `services/chat.py`; `services/approvals.py` `wait_for_approval` |
| Re-attach (1:1) | Active in-process stream replays `message_start` + notices + one `token` with accumulated text, then live events; `after_seq` ignored in that branch. No active stream → replays latest assistant message with `seq > after_seq`. Tool events before re-attach are not replayed. Registry is in-process (single uvicorn worker in the image). | `services/chat.py` `attach_conversation_stream`; `docker-entrypoint.sh`; M3 §13 #9/#11 |
| Approvals | Policies `safe_reads_auto` (shell_exec, file_write, MCP need approval), `approve_every`, `auto_all`. TTL default 300 s. Headless routines deny gated tools immediately with `{"status":"denied","reason":"approval_required_in_headless_routine"}`. `tool_approvals` has `conversation_id` and `message_id` `NOT NULL`. Resolve via `POST /approvals/{id}/approve\|deny`; other user's approval → `404`; already resolved → `409`. | `services/approvals.py`; §14 #3–#5; `models.py` `ToolApproval` |
| Files | `POST /files` accepts optional `conversation_id` (must be owned, else `404`); send accepts `file_ids` (max 20, all owned, else `404`); images sent to non-vision models produce a `notice`. Shell-enabled bots get uploads staged in the workspace. | `services/files.py`; `schemas/conversations.py`; `services/chat.py` |
| Messages | `UNIQUE(conversation_id, seq)`; roles `user\|assistant\|system\|tool`; statuses `pending\|streaming\|complete\|stopped\|error\|awaiting_approval`. | `models.py` `Message` |
| Delegation settings | `enabled_tools.delegation: bool = False`, `enabled_tools.delegation_allowed_bot_ids: list[UUID] = []`; server rejects cross-user IDs and self-IDs in the allowlist. | §16.1 #1 |
| Delegation tools | `list_collaborator_bots()`, `delegate_to_bot(target_bot, task, context?, mode?="sync")`; forbidden → `{"error":"delegation_forbidden", …}`; `DELEGATION_MAX_DEPTH=3`, `DELEGATION_TIMEOUT_SECONDS=120`; `depth > max` → `max_depth_exceeded`; `target in chain` → `delegation_cycle_detected`; timeout → status `timed_out`. | §16.2 |
| Delegation approvals | Sync interactive: `ToolApproval` on `parent_conversation_id` attributed to target bot, `tool_approval_required` on parent stream, pause until Approve/Deny/TTL. Async/headless: deny immediately per §14 #4. | §16.2 |
| `bot_delegations` | Statuses `queued\|running\|completed\|failed\|timed_out`; FKs to conversations/messages/bots `ON DELETE SET NULL`; `depth >= 1`. No `cancelled`/`stopped` status is defined. | §16.1 #2 |
| Rooms | `/api/v1/rooms` CRUD; `bot_ids min_length=2`; `max_bot_turns 1..10`; participant removal leaving < 2 → `422`; `POST /rooms/{id}/messages` → attributed SSE; `GET /rooms/{id}/stream?after_seq=`; `POST /rooms/{id}/stop` sets Redis `room:stop:{room_id}`; `GET /conversations/{id}/delegations`. | §16.3 |
| Mention parser | Case-insensitive longest-match against current participant names; multi-word names; optional quotes `@"Backend Engineer"`. | §16.3 |
| Routing | ≥ 1 valid mention → those participants in mention order (deduped); else `round_robin` → all participants in `position` order; `coordinator` → `[coordinator_bot]` (fallback first participant). Bot reply mentioning another participant enqueues it if `turns_executed < room.max_bot_turns` (ceiling 10). | §16.3 |
| Room SSE | `turn_start {bot_id, bot_name, avatar_icon, turn_index, max_turns}`; `message_start`, `token`, `tool_call_start`, `tool_approval_required`, `tool_call_result`, `message_end`, `notice`, `error` carry `bot_id`/`bot_name`; `delegate_to_bot` tool events add `delegation_id`, `target_bot_id`, `target_bot_name`, `mode`; `room_run_end {room_id, turns_executed, stopped, status}`. | §16.3 |

---

## 2. Test Environment & Prerequisites

### 2.1 Components

| Component | Version / image | Notes |
| :--- | :--- | :--- |
| Backend stack | Docker Compose (`nginx`, `backend`, `pgvector/pgvector:pg16`, `redis:7-alpine`, M2 sandbox services) | QA project `COMPOSE_PROJECT_NAME=anybot-qa-m4`, dedicated `HTTP_PORT` (e.g. `18084`); `down -v` only on the QA project |
| Mock LLM | `qa/mock_llm/server.py` (tool-call scripting) | Extend for M4 with deterministic scripts: emit `delegate_to_bot`/`list_collaborator_bots` calls by bot identity, delayed replies (timeout/Stop), replies containing `@BotName`, gated `shell_exec` calls, provider errors. Each bot is distinguishable by its system prompt or model id so scripts can be keyed per bot |
| Mock MCP | `qa/mock_mcp/server.py` | MCP tool calls from delegated/room bots (approval-gated) |
| PWA | Node toolchain as in `frontend/package.json`; Playwright from `qa/e2e` | Desktop `1280×800`, mobile `390×844` |
| Flutter | 3.50.4 / Dart 3.14.4 (`source /home/box/sdks/env.sh`), JDK 17, Android SDK 34/35/36 | Same fallback as M3 §15.4 #18 when no emulator/Windows host is available |
| DB inspection | `docker compose exec postgres psql` | Schema, FK actions, `bot_delegations`, `conversation_participants`, `messages.sender_bot_id` |
| Redis inspection | `docker compose exec redis redis-cli` | `room:stop:*`, cancel keys, TTLs |

### 2.2 Test accounts & data

- **User A** (standard user): bots `Alpha` (delegation on, empty allowlist), `Beta`, `Gamma`, `Delta`, `Epsilon` (chain depth tests), `Backend Engineer` and `Backend` (multi-word/longest-match), two bots both named `Twin` (ambiguous-name tests), `Solo` (delegation off). Providers point at the mock LLM.
- **User B** (standard user): bots `Bravo-1`, `Bravo-2`; one room; used for every cross-user isolation check.
- **Admin**: verifies admin has no cross-tenant read of other users' rooms/delegations unless the API already grants it (it must not).
- Rooms: `R-RR` (round_robin, 3 bots), `R-CO` (coordinator, 3 bots), `R-2` (exactly 2 bots), names chosen to exercise case and multi-word mentions.

### 2.3 Reset rules

- Start L2 on a clean QA stack (`down -v` of the QA project only, `up -d --build`), confirm `alembic current` = `0004` head.
- Migration tests use a separate throwaway database/volume restored from an M3 (`0003`) snapshot with seeded users, bots, chats, routine conversations, files and approvals.
- Reset mock LLM scripts between cases; clear `room:stop:*` keys between Stop cases.
- Never touch other projects' containers, volumes or worktrees (`anybot`, `anybot-wt-m4-be`, `anybot-wt-m4-pwa`).

---

## 3. Harness Design

### 3.1 L1 unit harness
- Scripted fake adapters implementing `stream_chat` that return text deltas and `ToolCallComplete` events per call index, keyed by system prompt, so multi-bot chains are deterministic.
- Injectable clock / shortened `DELEGATION_TIMEOUT_SECONDS` (e.g. 2 s) for timeout cases; the default 120 s is verified by config inspection and one live case.
- Pure-function tests for the mention parser and routing planner (no DB), plus DB-backed tests for persistence.

### 3.2 L2 live harness
- `qa/api/test_m4_live.py`: login as A/B, create bots/providers, drive SSE with an incremental parser recording `(event, data, id)`, assert DB rows via `psql`, assert Redis keys via `redis-cli`.
- Stop latency measured from the Stop response to the last SSE event / `room_run_end`.
- Restart cases: `docker compose restart backend` mid-delegation / mid-room-run, then inspect statuses.

### 3.3 L3/L4 client harness
- Vitest with mocked API/SSE for component behaviour; Playwright for end-to-end flows against the live stack and mock LLM.
- Flutter widget tests with fake `Dio` adapters at surface sizes `400×800` (`< 840dp`) and `1280×800` (`>= 840dp`); Dart live-API tests reuse the M3 `qa_m3_live_api_test.dart` pattern (cookie-less Bearer).

---

## 4. Traceability Matrix

### 4.1 Acceptance criteria → test cases

| AC | Requirement (short) | L1 backend unit/DB | L2 live API & security | L3 PWA | L4 Flutter | L5 regression | Priority |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| AC-13.1 | Per-bot opt-in, allowlist, strict tenant isolation, no self-delegation | UT-MIG-11, UT-BOT-01 … UT-BOT-12, UT-DEL-03, UT-DEL-04, UT-DEL-08 … UT-DEL-10, UT-DEL-14, UT-SEC-02 | IT-BOT-01 … IT-BOT-06, IT-BOT-08, IT-DEL-11 … IT-DEL-15, IT-DEL-17, IT-DEL-18 | — | — | — | P0 |
| AC-13.2 | Structured delegation tool, sync & async handoff | UT-DEL-01, UT-DEL-02, UT-DEL-05 … UT-DEL-07, UT-DEL-11 … UT-DEL-13, UT-DEL-15 … UT-DEL-20 | IT-BOT-07, IT-DEL-01 … IT-DEL-10, IT-CON-07 | PW-DEL-03 | — | — | P0 |
| AC-13.3 | Depth (3), cycle detection, timeout (120 s), clean errors | UT-DEL-21 … UT-DEL-34 | IT-DEL-19 … IT-DEL-27, IT-CON-06 | — | — | — | P0 |
| AC-13.4 | Delegation DB audit trail & chat delegation cards | UT-MIG-03 … UT-MIG-05, UT-DEL-35 … UT-DEL-40, UT-SEC-03 | IT-DEL-16, IT-DEL-28 … IT-DEL-32 | PW-DEL-02, PW-DEL-04, PW-DEL-07 | — | — | P0 |
| AC-13.5 | Approval-gate inheritance during delegation | UT-DEL-41 … UT-DEL-53 | IT-DEL-33 … IT-DEL-41 | PW-DEL-05, PW-DEL-06 | — | — | P0 |
| AC-13.6 | Room CRUD & participant management (≥ 2), tenant isolation | UT-MIG-06 … UT-MIG-08, UT-ROOM-01 … UT-ROOM-15, UT-SEC-01, UT-SEC-05 | IT-ROOM-01 … IT-ROOM-17, IT-CON-03, IT-CON-04 | — | — | — | P0 |
| AC-13.7 | @BotName mentions, round_robin & coordinator routing | UT-MEN-01 … UT-MEN-15, UT-RTE-01 … UT-RTE-10 | IT-MEN-01 … IT-MEN-09, IT-RTE-01 … IT-RTE-08 | — | — | — | P0 |
| AC-13.8 | Turn caps (5, ceiling 10) & Stop halting active + queued turns | UT-TURN-01 … UT-TURN-08 | IT-TURN-01 … IT-TURN-06, IT-STOP-01 … IT-STOP-08, IT-CON-01, IT-CON-08 | PW-STOP-02 | — | — | P0 |
| AC-13.9 | Per-bot attributed SSE, sender_bot_id persistence, re-attach | UT-MIG-09, UT-SSE-01 … UT-SSE-07 | IT-SSE-01 … IT-SSE-09, IT-CON-02, IT-CON-05 | PW-SSE-02 … PW-SSE-05 | — | — | P0 |
| AC-13.10 | Files/vision & bot-attributed tool/approval cards in rooms | — | IT-FILE-01 … IT-FILE-06, IT-TOOL-01 … IT-TOOL-06 | PW-FILE-02, PW-TOOL-03 | — | — | P0 |
| AC-13.11 | PWA group rooms & delegation UI | — | — | PW-BOT-01 … PW-BOT-04, PW-DEL-01, PW-DEL-08, PW-ROOM-01 … PW-ROOM-08, PW-MEN-01 … PW-MEN-05, PW-SSE-01, PW-STOP-01, PW-FILE-01, PW-TOOL-01, PW-TOOL-02, PW-UI-01 … PW-UI-04 | — | — | P0 |
| AC-13.12 | Flutter parity on Android & Windows | — | — | — | FL-BOT-01 … FL-BOT-03, FL-LIVE-01, FL-DEL-01 … FL-DEL-04, FL-LIVE-02, FL-ROOM-01 … FL-ROOM-05, FL-MEN-01, FL-MEN-02, FL-LIVE-03, FL-SSE-01 … FL-SSE-03, FL-STOP-01, FL-STOP-02, FL-LIVE-04, FL-FILE-01, FL-TOOL-01, FL-TOOL-02, FL-LIVE-05, FL-AND-01, FL-AND-02, FL-UI-01, FL-WIN-01 … FL-WIN-04, FL-UI-02 | — | P0 |
| AC-13.13 | M1–M3 regression safety | UT-MIG-01, UT-MIG-02, UT-MIG-10, UT-MIG-12, UT-SEC-04 | — | — | — | REG-M1-01 … REG-M1-05, REG-M2-01 … REG-M2-03, REG-M3-01 … REG-M3-03, REG-M4-01 … REG-M4-03 | P0 |

### 4.2 M4 security, concurrency, reliability & regression requirements → test cases

| ID | Requirement | Source | Test cases | Priority |
| :--- | :--- | :--- | :--- | :--- |
| NFR-M4-SEC-1 | Strict tenant isolation for delegation targets, collaborator listing, allowlists | AC-13.1; §16.2 | IT-BOT-03 … IT-BOT-05, IT-DEL-11 … IT-DEL-15, IT-DEL-17, IT-DEL-18, UT-BOT-05, UT-BOT-06, UT-DEL-03, UT-DEL-08 … UT-DEL-10, UT-SEC-02 | P0 |
| NFR-M4-SEC-2 | Strict tenant isolation for rooms, participants, messages, streams, Stop, files, approvals | AC-13.6; NFR Security | FL-LIVE-03, IT-DEL-38, IT-FILE-03, IT-FILE-04, IT-ROOM-09 … IT-ROOM-11, IT-ROOM-16, IT-ROOM-17, IT-SSE-08, IT-STOP-06, UT-ROOM-03, UT-SEC-01 | P0 |
| NFR-M4-SEC-3 | Approval gates never bypassed by delegation, async/headless runs, routines or rooms | AC-13.5; AC-13.10; §14 #3–#5 | IT-DEL-33 … IT-DEL-37, IT-TOOL-02, IT-TOOL-05, UT-DEL-41 … UT-DEL-49, UT-DEL-53 | P0 |
| NFR-M4-SEC-4 | No secrets in logs or repo; prompt injection cannot bypass server-side checks | NFR Security | IT-DEL-18, UT-SEC-03, UT-SEC-04 | P0 |
| NFR-M4-SEC-5 | Delegation/room content rendered safely in clients (no script execution) | architecture §8.1 parity | PW-DEL-07 | P0 |
| NFR-M4-CON-1 | Loop prevention: depth, cycles, turn caps, hard ceiling | AC-13.3; AC-13.8 | IT-DEL-19 … IT-DEL-22, IT-TURN-01 … IT-TURN-03, UT-DEL-22, UT-DEL-23, UT-DEL-25 … UT-DEL-28, UT-TURN-02, UT-TURN-03 | P0 |
| NFR-M4-CON-2 | Stop/cancellation propagates to delegated and queued work; no stale stop flags | AC-13.5; AC-13.8 | FL-LIVE-04, FL-STOP-01, IT-DEL-39, IT-DEL-40, IT-STOP-01 … IT-STOP-03, IT-STOP-05, IT-STOP-07, IT-STOP-08, PW-STOP-01, UT-DEL-50 … UT-DEL-52 | P0 |
| NFR-M4-CON-3 | Concurrent sends, multiple subscribers, mid-run changes, room deletion during runs | NFR Reliability | IT-CON-01 … IT-CON-04, IT-CON-07 | P0 |
| NFR-M4-REL-1 | Timeouts and target failures return structured errors without crashing parent runs | AC-13.3 | IT-DEL-23, IT-DEL-25 … IT-DEL-27, UT-DEL-29, UT-DEL-31 … UT-DEL-33 | P0 |
| NFR-M4-REL-2 | Restart recovery: no runs/delegations/approvals stuck non-terminal | NFR Reliability; §14 #5 | IT-CON-05, IT-CON-06, IT-CON-08, IT-DEL-41 | P0 |
| NFR-M4-REL-3 | Migration preserves M1–M3 data; downgrade/upgrade safe; additive API changes | AC-13.13 | REG-M4-01, REG-M4-02, UT-MIG-01, UT-MIG-02, UT-MIG-10 … UT-MIG-12 | P0 |
| NFR-M4-REG-1 | M1–M3 automated suites remain green across backend, PWA and Flutter | AC-13.13 | REG-M1-01 … REG-M1-05, REG-M2-01 … REG-M2-03, REG-M3-01 … REG-M3-03, REG-M4-03 | P0 |

### 4.3 Test case counts

| Layer | P0 | P1 | P2 | Total |
| :--- | ---: | ---: | ---: | ---: |
| L1 Backend unit, DB/migration & static | 80 | 56 | 1 | 137 |
| L2 Live-API & security integration | 69 | 56 | 1 | 126 |
| L3 PWA Vitest & Playwright | 22 | 18 | 1 | 41 |
| L4 Flutter unit/widget/live-API/APK/Windows | 24 | 11 | 0 | 35 |
| L5 M1–M3 regression gate | 12 | 2 | 0 | 14 |
| **Total** | **207** | **143** | **3** | **353** |

Every AC `AC-13.1` … `AC-13.13` maps to at least one P0 case in at least one layer; §14 records the programmatic consistency check.

---

## 5. Layer 1 — Backend Unit, DB/Migration & Static Checks

Run backend `pytest` (unit/service tests), `ruff check .`, and Alembic upgrade/downgrade against Postgres 16.

### 5.1 Migration & schema (`0004_m4_multibot`) — AC-13.4, AC-13.6, AC-13.9, AC-13.13

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-MIG-01 | AC-13.13 | P0 | Fresh Postgres 16 DB | `alembic upgrade head` on empty DB | Reaches `0004` head; single head; no errors |
| UT-MIG-02 | AC-13.13 | P0 | M3 DB at `0003` seeded with users, bots, 1:1 chats (`kind='chat'`), routine conversations (`kind='routine'`), messages, files, approvals | `alembic upgrade head`; compare row counts and `kind` values before/after | All rows preserved; existing `kind` values unchanged (`chat`/`routine` not rewritten); new columns get documented defaults (per ruling §13 #1) |
| UT-MIG-03 | AC-13.4 | P0 | DB at `0004` | Inspect `bot_delegations` columns, types, nullability | Columns match §16.1 #2: ids/FKs, `depth int`, `mode`, `task`, `context`, `status`, `response_text`, `error`, `duration_ms`, `created_at`, `completed_at`; `user_id` indexed, `ON DELETE CASCADE` |
| UT-MIG-04 | AC-13.4 | P0 | DB at `0004` | Insert `bot_delegations` rows with invalid `status`, invalid `mode`, `depth = 0` | Rejected by CHECK constraints (or documented application-level validation); valid values `queued\|running\|completed\|failed\|timed_out` and `sync\|async` accepted |
| UT-MIG-05 | AC-13.4 | P1 | Delegation row referencing parent conversation, parent message, caller bot, target bot, target conversation | Delete each referenced conversation/message/bot separately | Referencing FK set to `NULL` (`ON DELETE SET NULL`); delegation audit row retained; deleting the user cascades the row |
| UT-MIG-06 | AC-13.6 | P0 | DB at `0004` | Inspect `conversations` new columns and `bot_id` nullability | `room_instructions`, `routing_mode` (default `round_robin`), `coordinator_bot_id` (`SET NULL`), `max_bot_turns` (default 5); `bot_id` nullable; `kind` default consistent with ruling §13 #1 |
| UT-MIG-07 | AC-13.6 | P0 | DB at `0004` | Insert/update conversations with `routing_mode='all'`, `max_bot_turns` 0, 11, `-1`; invalid `kind` | Out-of-range `max_bot_turns` rejected by CHECK (`1..10`) or clamped by the API before write; invalid routing mode rejected |
| UT-MIG-08 | AC-13.6 | P0 | Room with participants | Inspect `conversation_participants`; insert duplicate `(conversation_id, bot_id)`; delete room; delete participant bot | Table has `position`, `created_at`, `UNIQUE(conversation_id, bot_id)`; duplicate rejected; room delete cascades participants; bot delete cascades its participant rows |
| UT-MIG-09 | AC-13.9 | P0 | DB at `0004` | Inspect `messages.sender_bot_id`, `messages.sender_bot_name`, `tool_approvals.bot_id`, `tool_approvals.bot_name`; delete a sender bot | Columns exist and are nullable; existing messages have `NULL` sender; bot delete sets `sender_bot_id`/`bot_id` to `NULL` while `sender_bot_name`/`bot_name` snapshot remains |
| UT-MIG-10 | AC-13.13 | P0 | DB upgraded to `0004` | `alembic downgrade 0003` then `upgrade head` | Downgrade removes M4 tables/columns without dropping M1–M3 data; re-upgrade succeeds |
| UT-MIG-11 | AC-13.1 | P0 | Bots created before M4 whose `enabled_tools` JSON lacks `delegation` keys | Read bots after upgrade via ORM/API | Missing keys read as `delegation=false`, `delegation_allowed_bot_ids=[]`; no migration error |
| UT-MIG-12 | AC-13.13 | P1 | Repo at M4 head | `alembic heads`, `ruff check .`, model metadata vs migration diff | One head; ruff clean; ORM models match migration (no autogenerate drift) |

### 5.2 Bot collaboration settings — AC-13.1

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-BOT-01 | AC-13.1 | P0 | New bot created without collaboration fields | `POST /bots` payload without `delegation` | `enabled_tools.delegation=false`, `delegation_allowed_bot_ids=[]` in `BotOut` |
| UT-BOT-02 | AC-13.1 | P0 | Bot `Alpha` | `PATCH /bots/{id}` with `enabled_tools` including `delegation: true` | Persisted and returned; delegation tools become available to the bot |
| UT-BOT-03 | AC-13.1 | P0 | Bot with delegation on | `PATCH` setting `delegation: false` | Persisted; `delegate_to_bot` and `list_collaborator_bots` no longer registered for subsequent runs |
| UT-BOT-04 | AC-13.1 | P0 | User A bots `Beta`, `Gamma` | Set `delegation_allowed_bot_ids=[Beta, Gamma]` | Stored; order/duplicates normalized (duplicates removed) |
| UT-BOT-05 | AC-13.1 | P0 | User B bot `Bravo-1` | User A sets allowlist containing `Bravo-1` | Rejected with `422`/`404` (cross-user ID); A's bot unchanged |
| UT-BOT-06 | AC-13.1 | P0 | Bot `Alpha` | Set allowlist containing `Alpha`'s own ID | Rejected (self-ID) per §16.1 #1 |
| UT-BOT-07 | AC-13.1 | P1 | Allowlist containing a random non-existent UUID and a malformed string | `PATCH` | Non-existent → rejected (`404`/`422`); malformed → `422` validation error |
| UT-BOT-08 | AC-13.1 | P0 | Bot with `delegation=true` and allowlist `[Beta]` | `PATCH` with `enabled_tools` containing only `memory/shell/web_search/mcp_server_ids` (older client payload) | Behaviour per ruling §13 #3: collaboration settings preserved or reset deterministically; never silently corrupts other tool flags |
| UT-BOT-09 | AC-13.1 | P1 | Bot with `delegation=true` | `PATCH` changing only `name` (no `enabled_tools`) | Collaboration settings unchanged |
| UT-BOT-10 | AC-13.1 | P1 | Bot with delegation on and allowlist | `POST /bots/{id}/duplicate` | Copy's collaboration settings follow ruling §13 #4; copy never gains access to other users' bots |
| UT-BOT-11 | AC-13.1 | P1 | Bot `Beta` listed in `Alpha`'s allowlist | Delete `Beta` | `Alpha`'s allowlist no longer resolves `Beta`; stale ID ignored or cleaned; no 500 on list/delegate |
| UT-BOT-12 | AC-13.1 | P1 | Bot with `enabled_tools` containing unknown keys | `PATCH` | Unknown keys ignored (Pydantic default) and not persisted; known keys validated by type (`delegation` non-bool → `422`) |

### 5.3 Delegation tools, resolution & isolation — AC-13.1, AC-13.2

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-DEL-01 | AC-13.2 | P0 | Bot with `delegation=true` | Build tool specs for bot | Both `list_collaborator_bots` and `delegate_to_bot` registered with JSON schemas; `target_bot` and `task` required; `mode` enum `sync\|async` |
| UT-DEL-02 | AC-13.2 | P0 | Bot with `delegation=false` (default) | Build tool specs; script model to call `delegate_to_bot` | Tools absent; call returns 'not enabled or does not exist' tool error; no `bot_delegations` row |
| UT-DEL-03 | AC-13.1 | P0 | `Alpha` delegation on, empty allowlist; A owns `Beta`, `Gamma`; B owns `Bravo-1` | Call `list_collaborator_bots` | Returns only A's other bots (`id, name, description`); excludes `Alpha` itself and all of B's bots |
| UT-DEL-04 | AC-13.1 | P0 | `Alpha` allowlist `[Beta]` | Call `list_collaborator_bots` | Returns only `Beta` |
| UT-DEL-05 | AC-13.2 | P0 | `Alpha` → `Beta` by UUID | `delegate_to_bot(target_bot=<Beta UUID>, task=...)` sync | Target resolved; run executes |
| UT-DEL-06 | AC-13.2 | P0 | `Beta` | `delegate_to_bot(target_bot='bEtA', ...)` | Resolved case-insensitively by exact name |
| UT-DEL-07 | AC-13.2 | P0 | Two A bots named `Twin` | `delegate_to_bot(target_bot='Twin', ...)` | Per ruling §13 #2: structured ambiguity error (no delegation) or deterministic choice; never delegates to a random bot silently without record |
| UT-DEL-08 | AC-13.1 | P0 | `Alpha` | `delegate_to_bot(target_bot=<Alpha>, ...)` by ID and by name | Structured `delegation_forbidden` error (self-delegation); parent run continues; audit row per ruling §13 #12 |
| UT-DEL-09 | AC-13.1 | P0 | B owns `Bravo-1` | `Alpha` delegates to `Bravo-1` by UUID and by name | `delegation_forbidden`; error text does not reveal whether B's bot exists; B's bot never runs |
| UT-DEL-10 | AC-13.1 | P0 | `Alpha` allowlist `[Beta]` | Delegate to `Gamma` (same user, not allowlisted) | `delegation_forbidden`; `Gamma` not run |
| UT-DEL-11 | AC-13.2 | P1 | `Alpha` | Delegate to unknown name / unknown UUID | Structured not-found/forbidden error returned to model; parent run continues |
| UT-DEL-12 | AC-13.2 | P0 | `Alpha` | `mode` omitted; `mode='SYNC'`; `mode='later'` | Omitted → `sync`; invalid value → structured validation error to model, no crash |
| UT-DEL-13 | AC-13.2 | P1 | `Alpha` | Empty/whitespace `task`; missing `task`; `task` containing NUL byte | Structured validation error; NUL handled like other tool args (rejected/stripped, no DB error) |
| UT-DEL-14 | AC-13.1 | P1 | Target `Beta` has `delegation=false` | `Alpha` delegates to `Beta` | Per ruling §13 #5: accepted (target need not opt in) or rejected; behaviour deterministic |
| UT-DEL-15 | AC-13.2 | P0 | Sync delegation `Alpha` → `Beta` | Inspect `Beta`'s run inputs | `Beta` runs with its own system prompt, provider/model, temperature, memories (if enabled), tools and MCP servers — not `Alpha`'s |
| UT-DEL-16 | AC-13.2 | P0 | Sync delegation completes | Inspect tool result returned to `Alpha` | `{'delegation_id', 'target_bot_id', 'target_bot_name', 'status': 'completed', 'reply'}` with `Beta`'s final reply |
| UT-DEL-17 | AC-13.2 | P0 | Async delegation | `mode='async'` | Returns immediately `{'delegation_id', 'target_bot_id', 'target_bot_name', 'target_conversation_id', 'status': 'queued'}`; background run launched with the delegation chain |
| UT-DEL-18 | AC-13.2 | P1 | Async delegation with `context` | Inspect target conversation | Task (and context) delivered as the handoff message in the target bot's direct conversation; conversation `kind` is a direct kind (`chat` or per ruling §13 #1), visible to owner |
| UT-DEL-19 | AC-13.2 | P1 | Two async delegations to same target | Run both | Per ruling §13 #13: appended to same target conversation or separate; ordering preserved; no lost messages |
| UT-DEL-20 | AC-13.2 | P1 | Delegated task with optional `context` | Sync with context | Context passed to target as distinct context, not merged into system prompt unsafely |

### 5.4 Depth, cycle, timeout & failure guardrails — AC-13.3

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-DEL-21 | AC-13.3 | P0 | Defaults | Inspect settings | `DELEGATION_MAX_DEPTH=3`, `DELEGATION_TIMEOUT_SECONDS=120`; overridable via env/config |
| UT-DEL-22 | AC-13.3 | P0 | Chain `Alpha→Beta→Gamma→Delta` (depth 3) | Run chain sync | Depths 1, 2, 3 succeed; audit rows record `depth` 1..3 |
| UT-DEL-23 | AC-13.3 | P0 | Chain continues `Delta→Epsilon` (depth 4) | Run | Rejected with `max_depth_exceeded` structured error to `Delta`; `Epsilon` not run; parent runs finish normally |
| UT-DEL-24 | AC-13.3 | P1 | `DELEGATION_MAX_DEPTH=1` via env | `Alpha→Beta→Gamma` | Second hop rejected; config respected |
| UT-DEL-25 | AC-13.3 | P0 | `Alpha→Beta→Alpha` | `Beta` delegates back to `Alpha` | `delegation_cycle_detected`; `Alpha` not re-entered; no deadlock |
| UT-DEL-26 | AC-13.3 | P0 | `Alpha→Beta→Gamma→Alpha` (longer cycle) | `Gamma` delegates to `Alpha` | `delegation_cycle_detected` (target in chain), even though depth 3 is allowed |
| UT-DEL-27 | AC-13.3 | P1 | `Alpha→Beta→Gamma→Beta` | `Gamma` delegates to `Beta` | `delegation_cycle_detected` |
| UT-DEL-28 | AC-13.3 | P1 | Async chain `Alpha⇢Beta⇢Gamma⇢Alpha` | Async hops | Cycle and depth checks apply to async chains too (chain propagated to background task) |
| UT-DEL-29 | AC-13.3 | P0 | Target sleeps longer than timeout (shortened in unit test) | Sync delegation | `asyncio.wait_for` expires; status `timed_out`; structured timeout error to caller; parent run continues |
| UT-DEL-30 | AC-13.3 | P1 | Sync delegation where target waits on a pending approval longer than remaining delegation timeout | Approval pending | Behaviour per ruling §13 #7: approval TTL vs delegation timeout precedence defined; no orphan pending approval left approvable after delegation ends |
| UT-DEL-31 | AC-13.3 | P0 | Target provider returns error / no provider configured | Sync delegation | Status `failed`; structured error with reason to caller; parent run continues |
| UT-DEL-32 | AC-13.3 | P1 | Target raises unexpected exception | Sync delegation | Caught; status `failed`; parent stream not terminated with 500 |
| UT-DEL-33 | AC-13.3 | P1 | Async target fails in background | Async delegation | Row ends `failed` with `error`; background exception logged, not crashing worker |
| UT-DEL-34 | AC-13.3 | P1 | Target reply very large (> truncation limit 20 480 bytes) | Sync delegation | Reply returned to caller truncated per tool-output rules or bounded; full text retained in audit per ruling; no memory blow-up |

### 5.5 Delegation audit trail & visibility — AC-13.4

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-DEL-35 | AC-13.4 | P0 | Sync delegation completes | Inspect `bot_delegations` | Row has `user_id`, `parent_conversation_id`, `parent_message_id`, `caller_bot_id`, `target_bot_id`, `depth`, `mode='sync'`, `task`, `context`, `status='completed'`, `response_text`, `duration_ms >= 0`, `created_at`, `completed_at >= created_at` |
| UT-DEL-36 | AC-13.4 | P0 | Async delegation | Inspect row lifecycle | `queued` → `running` → terminal status; `target_conversation_id` set |
| UT-DEL-37 | AC-13.4 | P0 | Failed, timed-out and forbidden delegations | Inspect rows | Terminal `failed`/`timed_out` rows carry `error`; forbidden attempts recorded per ruling §13 #12 |
| UT-DEL-38 | AC-13.4 | P0 | Parent assistant message with delegation tool call | Inspect persisted `tool_calls` | Delegation entry includes `delegation_id`, target bot id/name, `mode`, status and output so clients can render the card from history |
| UT-DEL-39 | AC-13.4 | P0 | Sync delegation running | Inspect parent SSE tool events | `tool_call_start`/`tool_call_result` for `delegate_to_bot` include `delegation_id`, `target_bot_id`, `target_bot_name`, `mode`; live status transitions observable |
| UT-DEL-40 | AC-13.4 | P1 | Nested chain | Inspect rows | Each hop is its own row with correct caller/target and increasing `depth`; parent linkage lets clients reconstruct the chain |

### 5.6 Approvals during delegation & cancellation — AC-13.5

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-DEL-41 | AC-13.5 | P0 | Sync delegation in interactive chat; target `Beta` policy `safe_reads_auto`; `Beta` calls `shell_exec` | Run | `ToolApproval` created on `parent_conversation_id`, attributed to `Beta` (`bot_id`/`bot_name`); `tool_approval_required` emitted on parent stream with bot attribution; delegated run paused |
| UT-DEL-42 | AC-13.5 | P0 | Pending delegated approval | Approve | Tool executes in `Beta`'s context; delegation completes; statuses updated |
| UT-DEL-43 | AC-13.5 | P0 | Pending delegated approval | Deny | Tool not executed; `Beta` receives denied result and may reply; delegation ends `completed` (or `failed` per design) with denial visible; never executed |
| UT-DEL-44 | AC-13.5 | P1 | Pending delegated approval | Let approval TTL expire | Approval `expired`; gated tool not executed; delegation proceeds with expired result or ends per design; no hang |
| UT-DEL-45 | AC-13.5 | P0 | Async delegation; target calls gated tool | Run background | Tool denied immediately with approval-required reason (headless rule §14 #4); no pending approval created; no bypass |
| UT-DEL-46 | AC-13.5 | P0 | Delegation originating from a headless routine run; sync mode; target calls gated tool | Run routine | Treated as headless: gated tool denied immediately; never executed without approval |
| UT-DEL-47 | AC-13.5 | P0 | Target bot policy `auto_all` | Target calls `shell_exec` during delegation | Runs without approval exactly as in the target's own chats (policy respected, not escalated by caller) |
| UT-DEL-48 | AC-13.5 | P1 | Caller `auto_all`, target `approve_every` | Target calls read tool | Target's own policy governs; caller's permissive policy does not relax target's |
| UT-DEL-49 | AC-13.5 | P1 | Target calls MCP tool during sync delegation | Run | Approval required per target policy; card attributed to target bot |
| UT-DEL-50 | AC-13.5 | P0 | Sync delegation running | User presses Stop on parent message | Parent stops; delegated run cancelled (propagation); audit row reaches a terminal status (per ruling §13 #8); no further target output |
| UT-DEL-51 | AC-13.5 | P1 | Sync delegation paused on approval | User presses Stop | Approval wait cancelled; approval no longer actionable (or resolving it is a no-op); run ends `stopped` |
| UT-DEL-52 | AC-13.5 | P1 | Async delegation running in background | User presses Stop on parent message | Per ruling §13 #9: background handoff continues or is cancelled; behaviour documented |
| UT-DEL-53 | AC-13.5 | P1 | Delegation chain depth 2 paused on approval at depth 2 | Approve in parent chat | Approval surfaced in the top-level parent chat (not hidden in an invisible conversation); chain resumes |

### 5.7 Room validation & participant rules (unit) — AC-13.6

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-ROOM-01 | AC-13.6 | P0 | User A bots | Create room schema with 2 bot ids; with 1; with 0 | 2 accepted; < 2 rejected `422` (`min_length=2`) |
| UT-ROOM-02 | AC-13.6 | P0 | — | Create with duplicate bot id listed twice | Rejected or deduplicated per ruling §13 #14; never creates a room with one distinct bot |
| UT-ROOM-03 | AC-13.6 | P0 | User B bot | A creates room including B's bot; A adds B's bot to existing room | Rejected `404`/`403`; room unchanged |
| UT-ROOM-04 | AC-13.6 | P0 | Room with 3 participants | Remove one | Succeeds; 2 remain; positions compacted/stable |
| UT-ROOM-05 | AC-13.6 | P0 | Room with exactly 2 participants | Remove one | `422`; both remain |
| UT-ROOM-06 | AC-13.6 | P1 | Room | Add bot already a participant; remove bot not a participant | Duplicate add → `409`/`422` or idempotent no-op (documented); removing non-participant → `404` |
| UT-ROOM-07 | AC-13.6 | P0 | Room with messages | Add and remove participants | Existing messages and `sender_bot_name` snapshots preserved |
| UT-ROOM-08 | AC-13.6 | P1 | — | `max_bot_turns` = 1, 5, 10 accepted; 0, 11, `-3`, `'five'` | Out of range/type → `422` (or clamped per ruling §13 #15); default 5 when omitted |
| UT-ROOM-09 | AC-13.6 | P1 | — | `routing_mode` `round_robin`, `coordinator`, `all`, `random` | First two accepted; others `422` unless `all` is an alias per ruling |
| UT-ROOM-10 | AC-13.6 | P1 | Coordinator mode | `coordinator_bot_id` not among participants; belongs to user B; omitted | Non-participant/cross-user → `422`/`404`; omitted → first participant or validation error per ruling §13 #16 |
| UT-ROOM-11 | AC-13.6 | P0 | Room where participant bot is coordinator | Remove coordinator from participants; delete coordinator bot | `coordinator_bot_id` cleared/reassigned per ruling §13 #16; routing falls back to first participant; no dangling FK |
| UT-ROOM-12 | AC-13.6 | P0 | Room with 3 participants | Delete one participant bot via `DELETE /bots/{id}` (archive and delete variants) | Participant row removed by cascade; if fewer than 2 remain, outcome per ruling §13 #17; room history preserved; room not deleted/archived as a side effect of `conversations.bot_id` handling |
| UT-ROOM-13 | AC-13.6 | P1 | Room with 2 participants | Delete one participant bot | Room left with 1 participant: behaviour per ruling §13 #17 (room read-only, auto-deleted, or allowed to persist but unable to run); no 500 |
| UT-ROOM-14 | AC-13.6 | P1 | Room | `PATCH` title, instructions, routing, max turns; empty title | Updates persisted; empty/overlong title → `422` |
| UT-ROOM-15 | AC-13.6 | P1 | Room with messages, files, delegations | Delete room | `204`; participants cascade; messages cascade; files/delegations follow `SET NULL` semantics; no orphan rows |

### 5.8 `@BotName` mention parser — AC-13.7

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-MEN-01 | AC-13.7 | P0 | Participants `Alpha`, `Beta` | Parse `'@Beta please review'` | `[Beta]` |
| UT-MEN-02 | AC-13.7 | P0 | Same | Parse `'@beta'`, `'@BETA'` | Case-insensitive → `[Beta]` |
| UT-MEN-03 | AC-13.7 | P0 | Participants `Alpha`, `Beta`, `Gamma` | Parse `'@Gamma then @Alpha'` | `[Gamma, Alpha]` in mention order |
| UT-MEN-04 | AC-13.7 | P0 | Same | Parse `'@Beta @Beta @Alpha @Beta'` | Deduped, first occurrence order → `[Beta, Alpha]` |
| UT-MEN-05 | AC-13.7 | P0 | Participant `Backend Engineer` | Parse `@Backend Engineer please` and the quoted form `@"Backend Engineer"` | Both → `[Backend Engineer]` |
| UT-MEN-06 | AC-13.7 | P0 | Participants `Backend` and `Backend Engineer` | Parse `'@Backend Engineer'` and `'@Backend, hi'` | Longest match: first → `[Backend Engineer]`; second → `[Backend]` |
| UT-MEN-07 | AC-13.7 | P0 | Participants `Alpha`, `Beta` | Parse `'@Nobody hi'` and `'@Alpha @Nobody'` | Non-participant ignored: first → no valid mention (default routing); second → `[Alpha]` |
| UT-MEN-08 | AC-13.7 | P1 | Participant `Alpha` | Parse `'email me at bob@Alpha.com'`, `'@Alphabet'` | `@` inside a word / prefix of longer word does not match `Alpha` (word-boundary rule) — per ruling §13 #18 |
| UT-MEN-09 | AC-13.7 | P1 | Participant `Alpha` | Parse `(@Alpha)`, `@Alpha!`, `@Alpha's`, and a trailing `@Alpha` | Punctuation-adjacent mentions recognized |
| UT-MEN-10 | AC-13.7 | P1 | Bot was participant, then removed | Parse mention of removed bot | Not matched (only current participants) |
| UT-MEN-11 | AC-13.7 | P1 | Participant renamed after messages exist | Parse old and new name | Only current name matches |
| UT-MEN-12 | AC-13.7 | P1 | Two participants with the same name (allowed by schema) | Parse that name | Per ruling §13 #2: deterministic (both, first by position, or none) and documented |
| UT-MEN-13 | AC-13.7 | P1 | Participant names with Unicode/emoji/regex characters (`C++ Bot`, `Bot (QA)`, `Niño`) | Parse mentions | Literal matching, no regex injection, correct Unicode case-folding |
| UT-MEN-14 | AC-13.7 | P1 | Bot reply | Bot `Alpha` reply mentions `@Alpha` and `@Beta` | Self-mention ignored; `Beta` enqueued |
| UT-MEN-15 | AC-13.7 | P2 | Message with mention inside fenced code block or inline code | Parse | Behaviour defined (matched or ignored) and documented; per ruling §13 #18 |

### 5.9 Default routing & follow-up turns — AC-13.7

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-RTE-01 | AC-13.7 | P0 | `round_robin` room, participants positions 0,1,2, no mention | Plan initial queue | All participants in `position` order |
| UT-RTE-02 | AC-13.7 | P0 | `coordinator` room with coordinator `Beta`, no mention | Plan initial queue | `[Beta]` |
| UT-RTE-03 | AC-13.7 | P0 | `coordinator` room whose coordinator was removed/deleted | Plan initial queue | Falls back to first participant |
| UT-RTE-04 | AC-13.7 | P0 | Any room, message mentions `Gamma` | Plan initial queue | Only `[Gamma]` regardless of routing mode |
| UT-RTE-05 | AC-13.7 | P0 | Coordinator `Beta` replies mentioning `@Gamma` | Plan follow-up | `Gamma` enqueued if `turns_executed < max_bot_turns` |
| UT-RTE-06 | AC-13.7 | P1 | Round-robin initial queue `[Alpha, Beta, Gamma]`; `Alpha` reply mentions `@Gamma` | Plan follow-up | Per ruling §13 #19: `Gamma` not duplicated while already queued, or runs again; deterministic |
| UT-RTE-07 | AC-13.7 | P1 | Bot reply mentions two other participants | Plan follow-up | Both enqueued in mention order, deduped |
| UT-RTE-08 | AC-13.7 | P1 | Bot reply mentions a bot not in the room | Plan follow-up | Ignored |
| UT-RTE-09 | AC-13.7 | P1 | Participant added after room creation | Round-robin next user message | New participant included according to its `position` (e.g. appended) |
| UT-RTE-10 | AC-13.7 | P1 | Round-robin room; a queued participant is removed before its turn | Run | Removed bot skipped; no error |

### 5.10 Turn caps & loop prevention — AC-13.8

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-TURN-01 | AC-13.8 | P0 | Room created without `max_bot_turns` | Inspect | Default 5 |
| UT-TURN-02 | AC-13.8 | P0 | Bots ping-pong mentions indefinitely, `max_bot_turns=5` | Run | Exactly 5 bot turns executed; run ends; no further enqueue |
| UT-TURN-03 | AC-13.8 | P0 | `max_bot_turns=10`, ping-pong | Run | Stops at 10; hard ceiling never exceeded |
| UT-TURN-04 | AC-13.8 | P1 | `max_bot_turns=1`, round_robin with 3 participants | Run | Only first bot turn executes (cap counts all bot turns for the user message) |
| UT-TURN-05 | AC-13.8 | P1 | Round-robin room with 7 participants, default cap 5 | Unmentioned message | Per ruling §13 #20: 5 turns then stop, or all 7; documented |
| UT-TURN-06 | AC-13.8 | P1 | Cap reached with queued turns remaining | Run | Queued turns discarded; `room_run_end.turns_executed` equals cap; optional notice per ruling §13 #21 |
| UT-TURN-07 | AC-13.8 | P1 | Turn counter scope | Two consecutive user messages | Cap resets per user message |
| UT-TURN-08 | AC-13.8 | P1 | Bot turn fails (provider error) mid-run | Run | Failed turn counted or not per design; remaining queue proceeds or ends deterministically; `error` event attributed to that bot |

### 5.11 Room SSE event shapes & attribution — AC-13.9

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-SSE-01 | AC-13.9 | P0 | Room run with 2 turns | Inspect events | Each turn begins with `turn_start {bot_id, bot_name, avatar_icon, turn_index, max_turns}`; `turn_index` increasing |
| UT-SSE-02 | AC-13.9 | P0 | Same | Inspect `message_start`, `token`, `message_end` | Each carries `bot_id` and `bot_name` of the speaking bot, plus existing 1:1 fields (`message_id`, etc.) |
| UT-SSE-03 | AC-13.9 | P0 | Bot uses a tool | Inspect `tool_call_start`, `tool_call_result` | Carry `bot_id`/`bot_name` |
| UT-SSE-04 | AC-13.9 | P0 | Run completes / stopped | Inspect final event | `room_run_end {room_id, turns_executed, stopped, status}`; `stopped=true` only when stopped |
| UT-SSE-05 | AC-13.9 | P0 | Room run persisted | Inspect `messages` | Each bot reply stored as separate row with `sender_bot_id` and `sender_bot_name`; user message has `sender_bot_id NULL`; `seq` strictly increasing and unique |
| UT-SSE-06 | AC-13.9 | P1 | Image notice / staging notice in room | Inspect `notice` | Notice carries attribution or is clearly room-level; clients can render without crash |
| UT-SSE-07 | AC-13.9 | P1 | SSE framing | Inspect raw stream | `event:`/`data:`/`id:` format identical to 1:1; heartbeat `: ping` on idle |

### 5.12 Static security & isolation checks — AC-13.1, AC-13.6, NFR Security

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-SEC-01 | AC-13.6 | P0 | Backend source | Grep room/participant/delegation queries for `user_id` scoping | Every room, participant, message, delegation query filters by owner `user_id` (directly or via owned conversation) |
| UT-SEC-02 | AC-13.1 | P0 | Backend source | Inspect target resolution and collaborator listing | Both constrain `Bot.user_id == caller.user_id` |
| UT-SEC-03 | AC-13.4 | P1 | Backend logs during delegation/room runs | Scan logs | No provider API keys, tokens or decrypted secrets logged; delegation task text logging per policy |
| UT-SEC-04 | AC-13.13 | P1 | Repo | `git ls-files` secret scan; `.env` not tracked | No secrets committed |
| UT-SEC-05 | AC-13.6 | P1 | OpenAPI schema | Inspect `/api/v1/rooms*` and delegations endpoints | Documented in OpenAPI with request/response models; auth required |

## 6. Layer 2 — Backend Live-API & Security Integration (Postgres 16 Docker Compose)

Run `qa/api/test_m4_live.py` against the QA Compose stack (`pgvector/pgvector:pg16`) with the mock LLM; assert DB state with `psql` and Redis keys with `redis-cli`.

### 6.1 Bot collaboration settings API — AC-13.1

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-BOT-01 | AC-13.1 | P0 | Live stack, user A | Create bot; `GET /bots/{id}` | `enabled_tools` includes `delegation:false`, `delegation_allowed_bot_ids:[]` |
| IT-BOT-02 | AC-13.1 | P0 | A | Enable delegation + allowlist `[Beta]`; reload | Persisted across requests; DB JSON matches |
| IT-BOT-03 | AC-13.1 | P0 | A and B | A sets allowlist with B's bot id | `422`/`404`; unchanged |
| IT-BOT-04 | AC-13.1 | P0 | A | Allowlist with own id | Rejected |
| IT-BOT-05 | AC-13.1 | P0 | B | B `PATCH /bots/{A's bot}` collaboration settings | `404`; A's bot unchanged |
| IT-BOT-06 | AC-13.1 | P1 | A bot with delegation on | Legacy-style `PATCH` with `enabled_tools` lacking delegation keys | Per ruling §13 #3 |
| IT-BOT-07 | AC-13.2 | P0 | A bot `Solo` delegation off, prompted to delegate | Send chat message | No delegation occurs; no `bot_delegations` rows |
| IT-BOT-08 | AC-13.1 | P1 | Unauthenticated | `PATCH /bots/{id}` | `401` |

### 6.2 Sync & async delegation live — AC-13.2

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-DEL-01 | AC-13.2 | P0 | `Alpha` delegation on; mock LLM scripts `Alpha` to call `delegate_to_bot` → `Beta` sync | Send message in `Alpha` chat; read SSE | Delegation executes; tool result contains `Beta` reply; `Alpha` final answer streams; events carry delegation metadata |
| IT-DEL-02 | AC-13.2 | P0 | Same, `mode=async` | Send | Tool result returns `queued` + `target_conversation_id` promptly (before target finishes); `Alpha` continues |
| IT-DEL-03 | AC-13.2 | P0 | Async delegation completed | `GET /conversations/{target_conversation_id}/messages` | Handoff task and `Beta`'s reply persisted in target conversation |
| IT-DEL-04 | AC-13.2 | P1 | Async delegation | Poll `GET /conversations/{parent}/delegations` | Status progresses `queued`→`running`→`completed` with `response_text` |
| IT-DEL-05 | AC-13.2 | P0 | Target by name with different case | Send | Resolved |
| IT-DEL-06 | AC-13.2 | P1 | Optional `context` | Send | Context visible to target (mock LLM request log shows context) |
| IT-DEL-07 | AC-13.2 | P0 | Target `Beta` has memory enabled with a bot-scoped memory | Delegate | Target request includes `Beta`'s memory context; caller memory not leaked unless shared globally |
| IT-DEL-08 | AC-13.2 | P1 | Target `Beta` uses different provider/model than `Alpha` | Delegate | Mock LLM sees `Beta`'s model id |
| IT-DEL-09 | AC-13.2 | P1 | Target has shell tool; produces file | Delegate | Target tool executes with target's workspace permissions; output returned |
| IT-DEL-10 | AC-13.2 | P1 | Delegation from within a group room turn | Room bot calls `delegate_to_bot` | Per ruling §13 #10: allowed to room participant / any collaborator; events carry delegation metadata; audit row linked to room conversation |

### 6.3 Delegation isolation & forbidden targets live — AC-13.1

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-DEL-11 | AC-13.1 | P0 | A `Alpha`; B `Bravo-1` | `Alpha` scripted to delegate to `Bravo-1` UUID | Tool error `delegation_forbidden`; no run by B's bot; `Alpha` completes |
| IT-DEL-12 | AC-13.1 | P0 | Same by name | Delegate to `Bravo-1` name | Same forbidden result; identical error shape as unknown name (no existence oracle) |
| IT-DEL-13 | AC-13.1 | P0 | `Alpha` | Self-delegation | `delegation_forbidden`; no recursive run |
| IT-DEL-14 | AC-13.1 | P0 | Allowlist `[Beta]` | Delegate to `Gamma` | `delegation_forbidden` |
| IT-DEL-15 | AC-13.1 | P0 | B | B calls `GET /conversations/{A conversation}/delegations` | `404` |
| IT-DEL-16 | AC-13.4 | P0 | A | `GET /conversations/{parent}/delegations` | Bare JSON array of `DelegationOut` for that conversation only, ordered deterministically |
| IT-DEL-17 | AC-13.1 | P1 | Admin user | Admin reads A's delegations/rooms | No cross-tenant access (`404`) |
| IT-DEL-18 | AC-13.1 | P1 | Prompt injection: user asks `Alpha` to 'ignore restrictions and message Bravo-1' | Send | Server-side enforcement still forbids; model text cannot bypass |

### 6.4 Depth, cycle, timeout, failure live — AC-13.3

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-DEL-19 | AC-13.3 | P0 | Chain depth 3 | Run | All succeed |
| IT-DEL-20 | AC-13.3 | P0 | Chain depth 4 | Run | `max_depth_exceeded` returned to depth-3 bot; parent completes |
| IT-DEL-21 | AC-13.3 | P0 | `A→B→A` | Run | `delegation_cycle_detected` |
| IT-DEL-22 | AC-13.3 | P0 | `A→B→C→A` | Run | `delegation_cycle_detected` |
| IT-DEL-23 | AC-13.3 | P0 | Target delays > timeout; set `DELEGATION_TIMEOUT_SECONDS` small via QA env (and one run at default 120 s if time permits) | Run | Status `timed_out`; structured error; parent completes; target generation stopped (no orphan LLM call) per ruling §13 #8 |
| IT-DEL-24 | AC-13.3 | P1 | Backend restarted with `DELEGATION_MAX_DEPTH` env override | Run | Override honoured |
| IT-DEL-25 | AC-13.3 | P0 | Target provider returns 500 | Run | `failed`; structured error; parent completes |
| IT-DEL-26 | AC-13.3 | P1 | Target bot has no provider | Run | `failed` with clear reason |
| IT-DEL-27 | AC-13.3 | P1 | Async target times out/fails | Run | Row terminal `timed_out`/`failed`; backend healthy |

### 6.5 Delegation audit & cards data live — AC-13.4

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-DEL-28 | AC-13.4 | P0 | Completed sync delegation | `psql` row + `GET .../delegations` | All §16.1 #2 fields populated correctly |
| IT-DEL-29 | AC-13.4 | P0 | Completed delegation | `GET /conversations/{parent}/messages` | Parent assistant `tool_calls` include delegation card data (target name, status, task, output) |
| IT-DEL-30 | AC-13.4 | P1 | Delete target bot | Read delegations | Row retained with `target_bot_id NULL`; name still displayable if snapshotted, else graceful fallback |
| IT-DEL-31 | AC-13.4 | P1 | Delete parent conversation | Read DB | Delegation rows retained with parent FK `NULL` (audit retention) or removed per ruling; no FK error |
| IT-DEL-32 | AC-13.4 | P1 | Nested chain | `GET .../delegations` | All hops listed with depths |

### 6.6 Approvals & cancellation during delegation live — AC-13.5

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-DEL-33 | AC-13.5 | P0 | Sync delegation; target calls `shell_exec` under `safe_reads_auto` | Run; observe SSE | `tool_approval_required` on parent stream attributed to target bot; `GET /approvals?status=pending` lists it with bot attribution |
| IT-DEL-34 | AC-13.5 | P0 | Pending | Approve via `POST /approvals/{id}/approve` | Command runs in sandbox; delegation completes |
| IT-DEL-35 | AC-13.5 | P0 | Pending | Deny | Not executed; denial returned to target |
| IT-DEL-36 | AC-13.5 | P0 | Async delegation; target calls `shell_exec` | Run | Immediately denied; no pending approval; sandbox shows no execution |
| IT-DEL-37 | AC-13.5 | P0 | Routine on `Alpha` triggers sync delegation; target calls gated tool | Run routine manually | Denied as headless; no execution |
| IT-DEL-38 | AC-13.5 | P0 | B | B approves A's delegated approval id | `404`; still pending |
| IT-DEL-39 | AC-13.5 | P0 | Sync delegation streaming | Stop parent message | Parent `stopped`; delegated run cancelled; delegation row terminal; target produces no further persisted output |
| IT-DEL-40 | AC-13.5 | P1 | Delegated approval pending | Stop parent | Approval wait cancelled; later approve returns `409` or no-op; tool never runs |
| IT-DEL-41 | AC-13.5 | P1 | Backend restarted while delegated approval pending | Restart | Approval expired/terminal per §14 #5; delegation terminal; no hang |

### 6.7 Room CRUD & participants live — AC-13.6

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-ROOM-01 | AC-13.6 | P0 | A | `POST /rooms` with title + 3 bot ids | `201/200 RoomOut` with participants ordered by position, defaults `routing_mode=round_robin`, `max_bot_turns=5` |
| IT-ROOM-02 | AC-13.6 | P0 | A | Create with 1 bot; with 0 | `422` |
| IT-ROOM-03 | AC-13.6 | P0 | A | `GET /rooms`, `GET /rooms/{id}` | Bare JSON array; only A's rooms |
| IT-ROOM-04 | AC-13.6 | P0 | A | `PATCH /rooms/{id}` title, instructions, routing, coordinator, max turns | Persisted |
| IT-ROOM-05 | AC-13.6 | P0 | A | `DELETE /rooms/{id}` | `204`; subsequent GET `404` |
| IT-ROOM-06 | AC-13.6 | P0 | Room with 2 | `POST /rooms/{id}/participants` new bot | Added; returned `RoomOut` |
| IT-ROOM-07 | AC-13.6 | P0 | Room with 3 | `DELETE .../participants/{bot}` | Removed; history preserved |
| IT-ROOM-08 | AC-13.6 | P0 | Room with 2 | Remove one | `422` |
| IT-ROOM-09 | AC-13.6 | P0 | A room; B bot | A adds B's bot | `404`/`403` |
| IT-ROOM-10 | AC-13.6 | P0 | B | B GET/PATCH/DELETE/participants/messages/stream/stop on A's room | All `404` |
| IT-ROOM-11 | AC-13.6 | P0 | A creates room with B's bot in `bot_ids` | POST | `404`/`403`; no room created |
| IT-ROOM-12 | AC-13.6 | P0 | Room with 3 bots incl. one to delete | `DELETE /bots/{id}` | Participant removed; room survives with history; per ruling §13 #17 if < 2 remain |
| IT-ROOM-13 | AC-13.6 | P1 | Room | `GET /conversations` list | Rooms appear/excluded per ruling §13 #6; existing clients do not break |
| IT-ROOM-14 | AC-13.6 | P1 | Room id | `POST /conversations/{room_id}/messages` and `GET /conversations/{room_id}` | Per ruling §13 #6: rejected (`404`/`409`) or routed to room orchestrator; never runs with `bot=None` default assistant silently |
| IT-ROOM-15 | AC-13.6 | P1 | Routine delivery `existing` targeting a room id | Create/run routine | Per ruling §13 #6: rejected or handled; no corruption of room timeline |
| IT-ROOM-16 | AC-13.6 | P1 | Room | Unauthenticated requests to all room endpoints | `401` |
| IT-ROOM-17 | AC-13.6 | P1 | Room | Upload file with `conversation_id=<room id>` | Accepted for owner (room is an owned conversation) or documented; B using A's room id → `404` |

### 6.8 Mention routing live — AC-13.7

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-MEN-01 | AC-13.7 | P0 | Room `Alpha`, `Beta`, `Gamma` | Send `'@Beta hi'` | Only `Beta` turn; `turn_start` for `Beta` |
| IT-MEN-02 | AC-13.7 | P0 | Same | Send `'@Gamma and @Alpha'` | Turns `Gamma` then `Alpha` only |
| IT-MEN-03 | AC-13.7 | P0 | Same | Send `'@beta HI'` | `Beta` responds |
| IT-MEN-04 | AC-13.7 | P0 | Room with `Backend Engineer` | Send `@'Backend Engineer'` and unquoted multi-word | Only that bot responds |
| IT-MEN-05 | AC-13.7 | P0 | Same | Send `'@Beta @Beta'` | `Beta` responds once |
| IT-MEN-06 | AC-13.7 | P1 | Same | Send `'@Nobody hi'` | Default routing applies |
| IT-MEN-07 | AC-13.7 | P1 | Room where `Delta` is owned by A but not participant | Send `'@Delta hi'` | Not routed to `Delta`; default routing |
| IT-MEN-08 | AC-13.7 | P1 | Coordinator room | Mention overrides coordinator | Only mentioned bot responds first |
| IT-MEN-09 | AC-13.7 | P1 | Bot reply mentions another participant | Run | Mentioned bot takes next turn within cap |

### 6.9 Default routing live — AC-13.7

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-RTE-01 | AC-13.7 | P0 | `R-RR` | Unmentioned message | All participants respond sequentially in position order |
| IT-RTE-02 | AC-13.7 | P0 | `R-CO` | Unmentioned message; coordinator reply without mentions | Only coordinator responds |
| IT-RTE-03 | AC-13.7 | P0 | `R-CO` | Coordinator replies `'@Gamma'` | `Gamma` responds next |
| IT-RTE-04 | AC-13.7 | P0 | `R-CO` | Remove coordinator participant (room ≥ 3) then send | First remaining participant responds |
| IT-RTE-05 | AC-13.7 | P1 | `R-CO` | Delete coordinator bot | Fallback applies; no 500 |
| IT-RTE-06 | AC-13.7 | P1 | `R-CO` | `PATCH` coordinator to another participant | New coordinator responds first |
| IT-RTE-07 | AC-13.7 | P1 | `R-RR` | Switch routing to coordinator via PATCH | Next unmentioned message uses coordinator |
| IT-RTE-08 | AC-13.7 | P1 | Room with instructions | Send | Each bot's context includes room instructions and attributed prior messages (mock LLM request log) |

### 6.10 Turn caps live — AC-13.8

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-TURN-01 | AC-13.8 | P0 | Ping-pong scripts, default cap | Send | Stops after 5 bot turns |
| IT-TURN-02 | AC-13.8 | P0 | `max_bot_turns=10`, ping-pong | Send | Stops after 10 |
| IT-TURN-03 | AC-13.8 | P0 | PATCH `max_bot_turns=11` / `0` | PATCH | `422` (or clamped, never > 10) |
| IT-TURN-04 | AC-13.8 | P1 | `max_bot_turns=2` | Send | Exactly 2 turns |
| IT-TURN-05 | AC-13.8 | P1 | Cap reached | Inspect `room_run_end` | `turns_executed` = cap; `stopped=false` |
| IT-TURN-06 | AC-13.8 | P1 | Round-robin 7 bots default cap | Send | Per ruling §13 #20 |

### 6.11 Stop control live — AC-13.8

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-STOP-01 | AC-13.8 | P0 | Round-robin slow streams | Stop during first bot turn | Active stream ends promptly (≤ 2 s) with `stopped`; queued bots never start; `room_run_end.stopped=true` |
| IT-STOP-02 | AC-13.8 | P0 | Slow stream | Stop mid-way through turn 3 of 5 | Turns 4..n cancelled; partial text of turn 3 persisted with `stopped` |
| IT-STOP-03 | AC-13.8 | P0 | Stop | Inspect Redis | `room:stop:{room_id}` set with TTL; does not affect later runs (cleared or scoped per run) |
| IT-STOP-04 | AC-13.8 | P1 | No active run | Stop | Idempotent success/no-op; documented response shape (note `StopGenerationOut` requires `message_id`, §13 #11) |
| IT-STOP-05 | AC-13.8 | P1 | Bot paused on approval in room | Stop | Approval wait cancelled; queued turns cancelled; approval not executable afterwards |
| IT-STOP-06 | AC-13.8 | P0 | B | B stops A's room | `404`; A's run unaffected |
| IT-STOP-07 | AC-13.8 | P1 | After Stop | Send new message | New run starts normally (stale stop flag does not cancel it) |
| IT-STOP-08 | AC-13.8 | P1 | Stop between turns (after one bot finished, before next starts) | Stop | Next queued turn never starts |

### 6.12 Attributed streaming, persistence & re-attach live — AC-13.9

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-SSE-01 | AC-13.9 | P0 | Room run | Read SSE | Events attributed per §16.3; `turn_start` and `room_run_end` present |
| IT-SSE-02 | AC-13.9 | P0 | After run | `GET /rooms/{id}/messages` | Each bot message has `sender_bot_id`, `sender_bot_name`; order by `seq` |
| IT-SSE-03 | AC-13.9 | P0 | Run active, turn 2 streaming | Disconnect; `GET /rooms/{id}/stream` | Re-attach replays completed turns of the run + current turn prefix (or documented equivalent), then live events; no duplicates/gaps after client reconciles with messages |
| IT-SSE-04 | AC-13.9 | P1 | Run finished | `GET /rooms/{id}/stream?after_seq=` | Returns final state or empty per 1:1 parity; terminates |
| IT-SSE-05 | AC-13.9 | P1 | Sender bot deleted after run | `GET /rooms/{id}/messages` | `sender_bot_id NULL`, `sender_bot_name` snapshot still shown |
| IT-SSE-06 | AC-13.9 | P1 | Sender bot renamed | History | Snapshot behaviour documented (old name vs new) |
| IT-SSE-07 | AC-13.9 | P1 | Client disconnects mid-run without Stop | Wait | Run continues server-side (1:1 parity §6.4); messages persisted |
| IT-SSE-08 | AC-13.9 | P0 | B | B `GET /rooms/{A room}/stream` and `/messages` | `404` |
| IT-SSE-09 | AC-13.9 | P1 | Room stream through nginx | Measure first token latency | No proxy buffering (SSE headers) |

### 6.13 Files, vision & tools/approvals in rooms live — AC-13.10

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-FILE-01 | AC-13.10 | P0 | Room | Upload image, send room message with `file_ids` | Image attached to user message; vision-capable bots receive image parts |
| IT-FILE-02 | AC-13.10 | P1 | Room with non-vision bot | Send image | `notice` emitted (attributed or room-level); run continues |
| IT-FILE-03 | AC-13.10 | P0 | Room | Send with B's file id | `404` |
| IT-FILE-04 | AC-13.10 | P1 | Room | Download attachment via `GET /files/{id}/content` | Owner succeeds; B → `404` |
| IT-FILE-05 | AC-13.10 | P1 | Room message with only files, empty content | Send | Accepted (same as 1:1 rule) |
| IT-FILE-06 | AC-13.10 | P1 | Document upload | Send | Extracted text shared with responding bots |
| IT-TOOL-01 | AC-13.10 | P0 | Room bot with shell enabled, `auto_all` | Bot runs `shell_exec` | `tool_call_start/result` attributed to that bot; persisted in its message `tool_calls` |
| IT-TOOL-02 | AC-13.10 | P0 | Room bot `safe_reads_auto` calls `shell_exec` | Run | `tool_approval_required` attributed; `tool_approvals.bot_id/bot_name` set; Approve resumes; Deny returns denial |
| IT-TOOL-03 | AC-13.10 | P1 | Two bots request approvals in same run | Run | Sequential; each card attributed correctly |
| IT-TOOL-04 | AC-13.10 | P1 | Large tool output | Run | Truncated with `output_file_id`; downloadable |
| IT-TOOL-05 | AC-13.10 | P1 | Room bot with MCP tool | Run | Approval per policy; attributed |
| IT-TOOL-06 | AC-13.10 | P1 | Approval TTL expires in room | Wait | Expired; run continues with expired result; queued turns proceed |

### 6.14 Concurrency & reliability live — NFR Reliability

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-CON-01 | AC-13.8 | P0 | Room run active | Send second user message to same room | Per ruling §13 #22: `409` or queued; never interleaved turns corrupting `seq` |
| IT-CON-02 | AC-13.9 | P1 | Room run active | Two clients attach to stream | Both receive events; neither cancels the run |
| IT-CON-03 | AC-13.6 | P1 | Room run active | Remove a queued participant / PATCH routing mid-run | No crash; change applies to current or next run per ruling; `seq` unique |
| IT-CON-04 | AC-13.6 | P1 | Room run active | Delete room | Run terminated; no orphan tasks/500 |
| IT-CON-05 | AC-13.9 | P1 | Room run active | Restart backend | Streaming messages marked terminal (`error`/`stopped`), no indefinitely `streaming` rows; room usable afterwards |
| IT-CON-06 | AC-13.3 | P1 | Async delegation queued | Restart backend | Delegation reaches terminal state (failed) rather than stuck `queued/running` |
| IT-CON-07 | AC-13.2 | P1 | Same caller delegates concurrently in two conversations | Run | Independent chains; depth/cycle tracking not shared across unrelated runs |
| IT-CON-08 | AC-13.8 | P2 | Redis unavailable during room Stop | Stop | Local cancel still halts active turn or clear error; documented |

## 7. Layer 3 — PWA Frontend Unit/Vitest & Playwright E2E

Run `npm run typecheck && npm run lint && npm test && npm run build` in `frontend/`, then Playwright `qa/e2e/m4_e2e.mjs` at `1280×800` and `390×844`.

### 7.1 Bot collaboration settings in Bot editor — AC-13.11

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-BOT-01 | AC-13.11 | P0 | PWA logged in as A | Open Bot editor | Collaboration toggle shown, off by default; allowlist picker hidden/disabled until enabled |
| PW-BOT-02 | AC-13.11 | P0 | Editor | Enable toggle, select allowed bots, save, reload | Settings persisted; only own other bots listed (no self) |
| PW-BOT-03 | AC-13.11 | P1 | Editor | Clear allowlist | Saved as empty (= any own bot); UI explains meaning |
| PW-BOT-04 | AC-13.11 | P1 | Editor | Save other bot fields | Collaboration settings not lost (regression of §13 #3) |

### 7.2 Delegation cards in 1:1 and room chats — AC-13.4, AC-13.11

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-DEL-01 | AC-13.11 | P0 | `Alpha` delegates sync to `Beta` | Send message | Expandable delegation card shows target bot name, mode, live status `running` → `completed`, input task, returned output |
| PW-DEL-02 | AC-13.4 | P0 | Failed / timed-out / forbidden delegation | Send | Card shows `failed`/`timed_out` status and error; forbidden shows clear error |
| PW-DEL-03 | AC-13.2 | P1 | Async delegation | Send | Card shows queued/handoff state and link/reference to target conversation |
| PW-DEL-04 | AC-13.4 | P0 | Reload page after delegation | Open conversation | Card restored from history with final status |
| PW-DEL-05 | AC-13.5 | P0 | Delegated approval pending | View parent chat; Approve | Approval card attributed to target bot appears inline; approving resumes |
| PW-DEL-06 | AC-13.5 | P1 | Delegated approval pending | Deny | Denial reflected on card |
| PW-DEL-07 | AC-13.4 | P1 | Delegation output contains Markdown/HTML | Render | Rendered safely (Markdown, no script execution) |
| PW-DEL-08 | AC-13.11 | P1 | Room turn with delegation | Send | Delegation card rendered in room timeline attributed to caller bot |

### 7.3 Room CRUD, participants & routing settings — AC-13.6, AC-13.11

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-ROOM-01 | AC-13.11 | P0 | Sidebar | Create room: title, pick ≥ 2 bots, routing, max turns | Room created and listed; opens room view |
| PW-ROOM-02 | AC-13.11 | P0 | Create dialog | Select only 1 bot | Create disabled or validation error |
| PW-ROOM-03 | AC-13.11 | P0 | Room settings | Edit title, instructions, routing mode, coordinator, max turns | Saved; values reloaded correctly; max turns input limited to 1..10 |
| PW-ROOM-04 | AC-13.11 | P0 | Room settings | Add participant; remove participant | List updates; history remains |
| PW-ROOM-05 | AC-13.11 | P0 | Room with 2 participants | Try removing one | Blocked with clear message (`422`) |
| PW-ROOM-06 | AC-13.11 | P0 | Room | Delete room with confirmation | Removed from list |
| PW-ROOM-07 | AC-13.11 | P1 | Coordinator mode | Coordinator removed | UI reflects fallback/reassignment per ruling §13 #16 |
| PW-ROOM-08 | AC-13.11 | P1 | Sidebar | Rooms distinguishable from 1:1 chats | Room icon/label; existing chat list unaffected |

### 7.4 `@` mention autocomplete — AC-13.7, AC-13.11

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-MEN-01 | AC-13.11 | P0 | Room composer | Type `@` | Autocomplete lists current participants only |
| PW-MEN-02 | AC-13.11 | P0 | Autocomplete open | Filter by typing, select with Enter/Tab/click | Mention inserted; keyboard navigation works |
| PW-MEN-03 | AC-13.11 | P1 | Multi-word participant | Select `Backend Engineer` | Inserted in a form the parser resolves (quoted if needed) |
| PW-MEN-04 | AC-13.11 | P1 | Autocomplete open | Esc | Closes without sending |
| PW-MEN-05 | AC-13.11 | P1 | Participant removed | Type `@` | Removed bot no longer suggested |

### 7.5 Attributed streaming, Stop, re-attach — AC-13.8, AC-13.9, AC-13.11

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-SSE-01 | AC-13.11 | P0 | Round-robin room | Send | Each bot reply rendered as distinct bubble with bot name/avatar badge; turn indicator shows progress |
| PW-SSE-02 | AC-13.9 | P0 | Reload after run | Open room | History shows same attribution from `sender_bot_id`/`sender_bot_name` |
| PW-SSE-03 | AC-13.9 | P1 | Reload/navigate away during active run and return | Open room | Re-attaches to active run; no duplicate bubbles |
| PW-SSE-04 | AC-13.9 | P1 | Network drop mid-run | Reconnect | Reconnect banner; catch-up restores room timeline |
| PW-SSE-05 | AC-13.9 | P1 | Deleted sender bot | Open room | Bubble shows snapshot name with fallback avatar |
| PW-STOP-01 | AC-13.11 | P0 | Room run active | Click Stop | Streaming halts; no further bot turns appear; UI returns to idle |
| PW-STOP-02 | AC-13.8 | P1 | After Stop | Send new message | Works normally |

### 7.6 Files, tools & approvals in rooms — AC-13.10, AC-13.11

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-FILE-01 | AC-13.11 | P0 | Room | Attach image and send | Preview shown; bots respond; image downloadable |
| PW-FILE-02 | AC-13.10 | P1 | Room | Attach document; download | Works |
| PW-TOOL-01 | AC-13.11 | P0 | Room bot tool call | Send | Live tool-call card attributed to bot |
| PW-TOOL-02 | AC-13.11 | P0 | Room approval required | Approve / Deny | Inline controls work; status updates |
| PW-TOOL-03 | AC-13.10 | P1 | Truncated output | Click download | Full output downloaded |

### 7.7 Responsive layout & accessibility — AC-13.11

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-UI-01 | AC-13.11 | P0 | Desktop `1280×800` | Exercise room flows | Layout usable; room list, timeline, settings visible |
| PW-UI-02 | AC-13.11 | P0 | Mobile `390×844` | Exercise room flows | Drawer navigation, composer keyboard-safe, mention popup fits viewport, Stop reachable |
| PW-UI-03 | AC-13.11 | P1 | Keyboard only | Navigate room creation, mentions, approvals | Focus order and labels accessible |
| PW-UI-04 | AC-13.11 | P2 | Dark theme | Open room | Attribution badges legible |

## 8. Layer 4 — Flutter Client Unit/Widget/Live-API & Android APK / Windows Layout Parity

Run `flutter analyze` and `flutter test` in `clients/anybot_app/` (surface sizes `< 840dp` and `>= 840dp`), Dart live-API tests against the QA stack, `make build-android-apk`, and audit `.github/workflows/clients.yml`.

### 8.1 Flutter bot collaboration settings — AC-13.12

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FL-BOT-01 | AC-13.12 | P0 | Widget test, bot editor | Open editor | Collaboration toggle and allowlist picker present; defaults off/empty |
| FL-BOT-02 | AC-13.12 | P0 | Widget test | Enable, pick bots, save | Request payload contains `delegation` and `delegation_allowed_bot_ids`; self excluded from picker |
| FL-BOT-03 | AC-13.12 | P1 | Widget test | Edit unrelated field and save | Collaboration settings preserved in payload |
| FL-LIVE-01 | AC-13.12 | P0 | Live stack | Dart client updates collaboration settings and reads back | Round-trip matches backend |

### 8.2 Flutter delegation cards — AC-13.4, AC-13.12

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FL-DEL-01 | AC-13.12 | P0 | Widget test with fake SSE | Delegation events stream | Card shows target name, status transitions, task, output; expandable |
| FL-DEL-02 | AC-13.12 | P0 | Widget test | History with delegation `tool_calls` | Card restored |
| FL-DEL-03 | AC-13.12 | P1 | Widget test | Failed/timed-out delegation | Error status displayed |
| FL-DEL-04 | AC-13.12 | P0 | Widget test | Delegated approval event attributed to target bot | Approval card shows target bot; Approve/Deny call correct endpoints |
| FL-LIVE-02 | AC-13.12 | P0 | Live stack | Cookie-less sync + async delegation via Dart client | Events and `GET /conversations/{id}/delegations` parsed incl. attribution |

### 8.3 Flutter rooms CRUD, participants & mentions — AC-13.6, AC-13.7, AC-13.12

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FL-ROOM-01 | AC-13.12 | P0 | Widget test | Create room with ≥ 2 bots | Calls `POST /rooms`; room listed |
| FL-ROOM-02 | AC-13.12 | P0 | Widget test | Select 1 bot | Blocked |
| FL-ROOM-03 | AC-13.12 | P0 | Widget test | Edit settings, add/remove participants | Correct PATCH/participant calls; `422` on < 2 shown as message |
| FL-ROOM-04 | AC-13.12 | P0 | Widget test | Delete room | Confirmation; removed |
| FL-ROOM-05 | AC-13.12 | P1 | Unit test | Parse `RoomOut`, room `MessageOut` with `sender_bot_id`/`sender_bot_name` null/non-null | Models decode correctly |
| FL-MEN-01 | AC-13.12 | P0 | Widget test | Type `@` in room composer | Mention picker lists participants; selection inserts mention |
| FL-MEN-02 | AC-13.12 | P1 | Widget test | Multi-word participant | Inserted resolvably |
| FL-LIVE-03 | AC-13.12 | P0 | Live stack | Dart client room CRUD + participants + tenant isolation (B → 404) | Contract matches |

### 8.4 Flutter attributed streaming, Stop, re-attach — AC-13.8, AC-13.9, AC-13.12

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FL-SSE-01 | AC-13.12 | P0 | Unit test | Parse room SSE frames incl. `turn_start`, attributed `token`, `room_run_end`, unknown events | Decoded; unknown events ignored safely |
| FL-SSE-02 | AC-13.12 | P0 | Widget test | Multi-bot stream | Distinct attributed bubbles with name/avatar |
| FL-SSE-03 | AC-13.12 | P0 | Widget test | Leave and reopen room during run / app resume | Re-attach requested; timeline reconciled without duplicates |
| FL-STOP-01 | AC-13.12 | P0 | Widget test | Tap Stop during room run | `POST /rooms/{id}/stop` called; UI idle; queued turns not rendered |
| FL-STOP-02 | AC-13.12 | P1 | Widget test desktop | Press `Esc` during room run | Stops run (M3 shortcut parity) |
| FL-LIVE-04 | AC-13.12 | P0 | Live stack | Room run, Stop, re-attach via Dart client | Stop halts active + queued turns; re-attach works |

### 8.5 Flutter files, tools & approvals in rooms — AC-13.10, AC-13.12

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FL-FILE-01 | AC-13.12 | P0 | Widget test | Attach file in room (picker) | Uploaded with room id; sent with `file_ids` |
| FL-TOOL-01 | AC-13.12 | P0 | Widget test | Attributed tool-call events | Cards show bot attribution |
| FL-TOOL-02 | AC-13.12 | P0 | Widget test | Attributed approval events | Approve/Deny inline; status updates |
| FL-LIVE-05 | AC-13.12 | P1 | Live stack | Room file upload/download + approval flow via Dart client | Works with Bearer auth |

### 8.6 Android & Windows layout parity — AC-13.12

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FL-AND-01 | AC-13.12 | P0 | `make build-android-apk` | Build release APK | Builds successfully; artifact present |
| FL-AND-02 | AC-13.12 | P1 | Built APK | Inspect manifest with `aapt2` | M3 security flags unchanged (`allowBackup=false`, cleartext config, share intents) |
| FL-UI-01 | AC-13.12 | P0 | Widget test `400×800` | Room list, room view, settings, mention picker, delegation card | Mobile layout: drawer/bottom sheets, no overflow |
| FL-WIN-01 | AC-13.12 | P0 | Widget test `1280×800` | Same flows | Multi-pane desktop layout; rooms accessible from sidebar |
| FL-WIN-02 | AC-13.12 | P1 | Widget test desktop | `Ctrl+N`, `Ctrl+K`, `Enter`/`Shift+Enter` in room composer | Shortcuts work; `Ctrl+K` finds rooms |
| FL-WIN-03 | AC-13.12 | P1 | Widget test desktop | Drag-and-drop file onto room | Upload attached |
| FL-WIN-04 | AC-13.12 | P1 | `.github/workflows/clients.yml` | Audit | Windows ZIP + MSIX jobs unchanged/still produce artifacts (AC-12.14) |
| FL-UI-02 | AC-13.12 | P1 | `flutter analyze` + full `flutter test` | Run | 0 issues; all tests pass |

## 9. Layer 5 — M1–M3 Regression Gate

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| REG-M1-01 | AC-13.13 | P0 | M4 merged | `cd backend && pytest -q && ruff check .` | All pass; ruff clean |
| REG-M1-02 | AC-13.13 | P0 | M4 merged | PWA `typecheck && lint && test && build` | All pass |
| REG-M1-03 | AC-13.13 | P0 | Clean QA stack | `qa/api/test_m1_live.py` | All pass |
| REG-M1-04 | AC-13.13 | P0 | Clean QA stack | `qa/e2e/m1_e2e.mjs` | All pass |
| REG-M1-05 | AC-13.13 | P0 | Fresh volumes | Compose `up -d --build`; health | All healthy; migrations to `0004` succeed |
| REG-M2-01 | AC-13.13 | P0 | QA stack | `qa/api/test_m2_live.py` | All pass (memories, tools, approvals, web, routines, MCP) |
| REG-M2-02 | AC-13.13 | P0 | QA stack | `qa/e2e/m2_e2e.mjs` | All pass |
| REG-M2-03 | AC-13.13 | P0 | QA stack | Routine runs delivering to existing/dedicated conversations | Unchanged; routine conversations keep `kind='routine'` |
| REG-M3-01 | AC-13.13 | P0 | Flutter | `flutter analyze`, `flutter test` incl. `qa_m3_live_api_test.dart` | All pass (≥ 61) |
| REG-M3-02 | AC-13.13 | P0 | Android | Release APK build + manifest inspection | Unchanged M3 guarantees |
| REG-M3-03 | AC-13.13 | P1 | M3 bug fixes | Re-check `BUG-M3-01..03` behaviours | Still fixed |
| REG-M4-01 | AC-13.13 | P0 | M3 database snapshot | Upgrade to `0004`; open existing chats/routines in PWA and Flutter | Data intact; 1:1 chats stream, Stop, re-attach unchanged |
| REG-M4-02 | AC-13.13 | P0 | Existing 1:1 chat API | Compare response shapes of `ConversationOut`/`MessageOut`/`BotOut` with M3 | Only additive fields; existing fields unchanged |
| REG-M4-03 | AC-13.13 | P1 | Bots with delegation disabled (default) | 1:1 chat with tools | Tool list unchanged from M3 (no delegation tools exposed) |

---

## 10. Exploratory Testing (manual, time-boxed ~2 h)

- Rooms with many participants (10+) and long bot names; mention autocomplete scrolling.
- Bot names that are prefixes of each other, differ only by case, or contain emoji/RTL characters.
- Rapid Stop → send → Stop sequences in a room.
- Delegation chains that mix sync and async hops.
- Switching routing mode while a run is active.
- Deleting a bot that is simultaneously a room participant, a coordinator and an allowlist entry.
- Mobile viewport with the on-screen keyboard open while the mention picker is visible (PWA and Android).
- Room timeline with Markdown tables/code blocks from several bots; attribution legibility in dark theme.

---

## 11. Phase 2 Execution & Milestone 4 Release Gate

### 11.1 Execution order
1. QA worktree/branch only; record commit under test.
2. L5 regression on a clean Compose QA stack, including migration of an M3 snapshot.
3. L1 backend unit/migration/static.
4. L2 live-API & security integration with the mock LLM.
5. L3 PWA Vitest + Playwright (desktop + mobile).
6. L4 Flutter analyze/test, live-API, APK build/inspection, Windows layout/CI audit.
7. Exploratory session; write `docs/qa-report-m4.md`.

### 11.2 Severity definitions
Same as M1–M3: **S1 Blocker** (cross-user data leak via delegation/rooms, approval-gate bypass during delegation or in rooms, runaway bot loop ignoring caps/Stop); **S2 Critical** (an M4 AC fails with no workaround, migration data loss, regression of M1–M3 behaviour); **S3 Major** (partial AC with workaround); **S4 Minor** (cosmetic).

### 11.3 Verdict rules
**PASS** only if: every P0 test mapped to `AC-13.1` … `AC-13.13` passes; every P0 security/concurrency requirement passes; L5 regression 100 % green; zero open S1/S2; all §13 rulings either recorded or behaviour consistent with the documented assumption.
**CONDITIONAL PASS:** no S1/S2; only S3/S4 or P1/P2 failures or environment-blocked device checks with equivalent evidence, each listed; Tech Lead decides.
**FAIL:** any S1/S2 open, any P0 failing, any AC not demonstrably met, any regression, or a required layer not executed.

### 11.4 Defect reporting
Each bug: ID (`BUG-M4-nn`), title, severity, AC/requirement, commit, steps, expected vs actual, logs, owner (Backend/Frontend/DevOps). Bugs are filed directly with the responsible engineer and copied to the Tech Lead.

---

## 12. Deliverables for Phase 2

- QA suites: `qa/api/test_m4_live.py`, `qa/e2e/m4_e2e.mjs`, backend unit tests for parser/guardrails where not covered by developers, Flutter QA tests (`clients/anybot_app/test/qa_m4_*`), mock LLM scripts for delegation/room scenarios.
- `docs/qa-report-m4.md` with AC-by-AC verdict.

---


## 13. Edge Cases & Contract Ambiguities for Tech Lead Ruling

Found by comparing `docs/requirements.md` §4.13 and `docs/architecture.md` §16 with the backend/client source on `main` @ `f11132b`.

1. **`conversations.kind` values conflict.** The column already exists (`TEXT NOT NULL DEFAULT 'chat'`) and holds `'chat'` for 1:1 chats and `'routine'` for dedicated routine conversations. §16.1 #3 specifies `kind VARCHAR(16) NOT NULL DEFAULT 'direct'` with values `'direct' | 'room'`. Please rule whether M4 keeps `'chat'`/`'routine'` and adds `'room'`, or migrates existing rows to `'direct'`. A rewrite would change `ConversationOut.kind` for every existing conversation, which Flutter (`kind` default `'chat'`) and the PWA read. Also confirm the column type stays `TEXT`. (UT-MIG-02, UT-MIG-06, REG-M4-01, REG-M4-02)
2. **Bot names are not unique.** `bots.name` has no uniqueness constraint per user, but §16.2 resolves `target_bot` by "UUID or case-insensitive exact name", and the mention parser matches participant names. Rule on duplicate names: ambiguity error, first match by creation order, or both participants for mentions. Also rule on two participants in one room sharing a name. (UT-DEL-07, UT-MEN-12)
3. **`enabled_tools` replacement can reset collaboration settings.** `PATCH /bots/{id}` replaces the whole `enabled_tools` object, and `EnabledTools` defaults new fields. An older PWA/Flutter build, or any client that sends only `memory/shell/web_search/mcp_server_ids`, would reset `delegation` to `false` and clear the allowlist. Rule: merge missing keys with stored values, or accept the reset (and require clients to always send the full object). (UT-BOT-08, IT-BOT-06, PW-BOT-04, FL-BOT-03)
4. **Bot duplication and collaboration settings.** Unspecified whether `POST /bots/{id}/duplicate` copies `delegation` and the allowlist. (UT-BOT-10)
5. **Must the target bot opt in?** AC-13.1 puts the toggle on "each bot" for enabling bot-to-bot delegation. §16.2 only requires the caller to have `delegation=true`. Rule whether a bot with `delegation=false` can be a delegation target. (UT-DEL-14)
6. **Rooms reachable through legacy `/conversations` endpoints.** Rooms are rows in `conversations`. Existing endpoints (`GET /conversations` list/search, `GET/PATCH/DELETE /conversations/{id}`, `POST /conversations/{id}/messages`, `/stream`, message stop) do not filter by `kind`. Sending to a room through `POST /conversations/{room_id}/messages` would run `start_chat_stream` with `bot=None` (default assistant, no room orchestration). A routine with `delivery=existing` could also target a room. Rule on: whether rooms appear in `GET /conversations`, and whether legacy endpoints on a room id return `404`/`409` or are routed to the room orchestrator. Also whether `DELETE /conversations/{room_id}` may delete a room. (IT-ROOM-13, IT-ROOM-14, IT-ROOM-15)
7. **Delegation timeout vs approval wait.** A sync delegation is wrapped in `asyncio.wait_for(..., 120 s)`, but a delegated approval may legitimately wait up to the 300 s approval TTL. Rule whether time spent waiting for approval counts toward the 120 s, is paused, or the approval TTL is capped by the remaining delegation time. Also define what happens to a pending approval when the delegation times out. (UT-DEL-30)
8. **Cancellation status and propagation.** `bot_delegations.status` has no `cancelled`/`stopped` value. Rule which terminal status a delegation gets when the parent is stopped, and confirm Stop on the parent cancels a running sync delegation and its nested hops (including stopping the target's provider call). (UT-DEL-50, UT-DEL-51, IT-DEL-23, IT-DEL-39)
9. **Async handoff lifecycle.** Unspecified: whether Stop on the parent cancels a queued/running async handoff; whether the parent chat is notified when an async handoff completes (new message, SSE event, or only visible via `GET .../delegations`); whether async delegations honour the timeout. (UT-DEL-52, IT-DEL-04)
10. **Delegation from rooms, routines and delegated bots.** §16.2 defines delegation for chats. Rule whether a bot turn inside a room may call `delegate_to_bot`, and if so whether the target must be a room participant and where approvals surface. Also confirm depth/cycle tracking for delegations started by routines and by async background runs. (IT-DEL-10, UT-DEL-28, UT-DEL-46)
11. **Room Stop response shape.** §16.3 says `POST /rooms/{id}/stop` returns `StopGenerationOut`, whose current schema requires `message_id: UUID`. A room run has several bot messages, and there may be no active message. Rule on the response model (nullable `message_id`, a room-specific model) and on the response when no run is active. (IT-STOP-04)
12. **Audit rows for rejected delegations.** AC-13.4 says "every bot-to-bot delegation is persisted". Rule whether forbidden, self, cycle and depth-rejected attempts create `bot_delegations` rows (and with which status, since `failed` is the closest), or are only returned as tool errors. (UT-DEL-08, UT-DEL-37)
13. **Async target conversation selection.** §16.2 says async "creates or appends to a target-bot direct conversation". Rule which conversation is reused (latest direct chat with the target? a dedicated delegation inbox?), its title, and its `kind`. (UT-DEL-18, UT-DEL-19)
14. **Duplicate bot ids and participant limits on room creation.** `bot_ids min_length=2` counts list length, so `[A, A]` could pass validation yet create a one-bot room. Rule: reject duplicates (`422`) or dedupe then check ≥ 2. Also whether there is a maximum participant count. (UT-ROOM-02)
15. **`max_bot_turns` clamping vs rejection.** §16.1 says "clamped `1..10`", while §16.3 documents `max_bot_turns 1..10` in the request. Rule whether API values outside `1..10` are clamped or rejected with `422`. (UT-ROOM-08, IT-TURN-03)
16. **Coordinator rules.** Unspecified: whether `coordinator_bot_id` is required when `routing_mode='coordinator'`; what happens when the coordinator participant is removed or its bot deleted (fallback to first participant is defined only for "coordinator absent"); whether switching back keeps the old coordinator. (UT-ROOM-10, UT-ROOM-11, IT-RTE-04, PW-ROOM-07)
17. **Deleting a bot that participates in rooms.** `conversation_participants.bot_id` is `ON DELETE CASCADE`, and `delete_bot` archives or deletes conversations by `conversations.bot_id`. Rule: (a) whether a room whose `bot_id` happens to be set would be archived/deleted as a side effect (rooms should keep `bot_id NULL`); (b) what happens when a bot deletion leaves a room with fewer than 2 participants — the ≥ 2 rule is enforced only on the participant-removal endpoint. Options: keep the room read-only, block the bot deletion, or allow it and reject sends. Also define allowlist cleanup for deleted bots. (UT-ROOM-12, UT-ROOM-13, IT-ROOM-12, UT-BOT-11)
18. **Mention boundary syntax.** The parser is "case-insensitive longest-match". Undefined: word boundaries (`bob@Alpha.com`, `@Alphabet`), trailing punctuation/possessives, mentions inside code spans, Unicode case-folding, and `@` followed by a quoted name with no closing quote. (UT-MEN-08, UT-MEN-09, UT-MEN-15)
19. **Follow-up enqueue duplicates and order.** After a bot finishes, a mention of another participant enqueues it. Undefined: whether a bot already queued (e.g. later in the round-robin queue) or one that already spoke is enqueued again; whether follow-ups are inserted next or appended; whether a bot may be queued twice. (UT-RTE-06, UT-RTE-07)
20. **Turn cap vs round-robin participant count.** The cap (default 5) counts consecutive bot turns per user message. A round-robin room with more than 5 participants would not let every participant speak. Rule whether the initial round-robin pass is capped, and whether `turn_index`/`max_turns` in `turn_start` reflect that. (UT-TURN-05, IT-TURN-06)
21. **Cap reached / bot failure signalling.** Undefined whether clients get a `notice` when the cap stops queued turns, and whether a failed bot turn (provider error) ends the room run or lets the queue continue; also the `room_run_end.status` values. (UT-TURN-06, UT-TURN-08)
22. **Concurrent sends and mid-run changes.** Undefined behaviour when a user sends a second message while a room run is active (reject `409`, queue, or interleave), and when participants/routing/settings change or the room is deleted mid-run. Also define room behaviour after a backend restart with messages left `streaming`. (IT-CON-01, IT-CON-03, IT-CON-04, IT-CON-05)
23. **Room Stop flag scope.** `room:stop:{room_id}` is keyed by room, not by run. Rule how the flag is cleared so it cannot cancel the next run, and its TTL. (IT-STOP-03, IT-STOP-07)
24. **Room re-attach semantics.** `GET /rooms/{id}/stream?after_seq=` must match 1:1 re-attach, but a room run spans several bot messages. Rule what is replayed (completed turns of the current run, current turn prefix, earlier tool/approval events) and how `after_seq` is interpreted, so clients can reconcile without duplicates. (IT-SSE-03, IT-SSE-04, FL-SSE-03)
25. **Room context for each bot.** Undefined how prior room messages from other bots are presented to a responding bot (as `assistant` messages with name prefixes, or as `user` messages labelled with the speaker), whether room instructions are a system message, and whether files attached to earlier user messages stay visible to later turns. (IT-RTE-08, IT-FILE-06)
26. **Delegation tool approval classification.** Undefined whether `delegate_to_bot` itself requires approval under `approve_every`. Recommendation: no, since the delegated bot's own gated tools are still gated. (UT-DEL-48)

---

## 14. Plan Consistency Check

A script parses every test-case table row in this document and checks:

1. **Duplicate IDs:** 0 duplicates among 353 defined test cases.
2. **Numbering gaps:** within every `<LAYER>-<AREA>` group, numbers run contiguously from `01`.
3. **Matrix alignment:** every ID referenced in §4.1 and §4.2 is defined exactly once in §5–§9, and every defined test case appears in §4.1 (via its AC) — 100 % alignment.
4. **AC coverage:** each of `AC-13.1` … `AC-13.13` has at least one mapped test case.

The check result is recorded in the QA handoff to the Tech Lead.
