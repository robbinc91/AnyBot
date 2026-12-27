# AnyBot — Milestone 5 Test Plan

**Project:** `anybot` (AnyBot)
**Task:** M5-QA-1 (Phase 1 — test plan; Phase 2 — execution & verdict)
**Owner:** QA Engineer
**Branch:** `qa/m5-test-plan`
**Spec baseline:** `main` @ `09dcbdf` ("Align M5 approval rule and add update_group to §17"). At this commit AC-14.7 and architecture §17.2 state the same approval rule, so no approval-rule override applies.
**Sources:** [`docs/requirements.md`](requirements.md) §4.14 (`AC-14.1` – `AC-14.15`), §5 NFRs; [`docs/architecture.md`](architecture.md) §4 (schema), §6 (API/SSE contract), §16 (M4 architecture & rulings), §17 (M5 architecture); [`docs/status.md`](status.md) (M5 task breakdown `M5-BE-1`, `M5-FE-1`, `M5-FE-2`, `M5-QA-1`); [`docs/qa-report-m4.md`](qa-report-m4.md) (M4 defects); [`docs/test-plan-m4.md`](test-plan-m4.md) (structure & conventions); backend source on `main` @ `09dcbdf` (`backend/app/db/models.py`, `backend/app/schemas/{bots,conversations,providers,mcp}.py`, `backend/app/services/{users,bots,rooms}.py`, `backend/app/api/v1/{bots,rooms,approvals,auth,admin}.py`, `backend/alembic/versions/`)
**Status:** Ready for Tech Lead review

---

## 1. Purpose & Scope

This plan defines how Milestone 5 (Default Bot, Teams & Workflows) is verified before it is declared done. It maps **every** M5 acceptance criterion (`AC-14.1` … `AC-14.15`, 15 criteria) and the M5-relevant privilege, isolation, approval, secret-handling, migration, routing, workflow and client-parity requirements to concrete, executable test cases across five layers. It gates the release on full Milestone 1–4 regression runs, because M5 changes the shared schema (Alembic `0005_m5_teams_workflows`), room routing for every existing room, and the contract consumed by the PWA and Flutter clients.

Emphasis areas requested for M5:

- **Default-bot privilege enforcement:** only the default bot gets management tools; ordinary bots, delegated runs, routine runs, room member turns and workflow member steps cannot obtain or invoke them; the default bot cannot be deleted, duplicated into a second default, or have its role transferred.
- **Tenant isolation:** every management tool and every new endpoint acts only on the calling user's data.
- **Approvals:** the §17.2 / AC-14.7 rule for management writes.
- **Secret leakage:** provider API keys and MCP secrets never reach the default bot's context, tool results, SSE, audit rows, logs or clients.
- **Migration:** existing users and rooms, with upgrade → downgrade → re-upgrade on live PostgreSQL 16 with pre-existing data.
- **Leader routing, workflow execution, failure handling and Stop.**
- **PWA + Flutter (Android and Windows layouts) parity.**
- **M4 lessons:** check-constraint naming on PostgreSQL downgrade (`BUG-M4-01`), and room SSE `message_start.user_message_id` vs `message_id` plus visual bubble checks (`BUG-M4-02`).

| Layer | Tooling | Target |
| :--- | :--- | :--- |
| **L1 — Backend unit, DB/migration & static** | backend `pytest` (service/unit tests with scripted fake LLM adapters), `ruff check`, `ruff format --check`, Alembic `upgrade`/`downgrade` on PostgreSQL 16, `psql` catalog inspection, `grep` scans | Alembic `0005_m5_teams_workflows` schema and data migration; default-bot protection; management tool registration, re-checks, reference resolution, limits; approval classification; audit rows; workflow validation; leader-run phase planner; team SSE event shapes |
| **L2 — Backend live-API & security integration (PostgreSQL 16 Docker Compose)** | `qa/api/test_m5_live.py` (pytest + `httpx`/SSE client) and `curl` probes against the QA Compose stack with the QA mock LLM (`qa/mock_llm/server.py`) and mock MCP (`qa/mock_mcp/server.py`), `psql` and `redis-cli` assertions, backend container log scans | Real `/api/v1` contract: default-bot lifecycle, management tools driven by scripted tool calls, approvals, audit endpoint, workflow REST, leader routing, workflow runs, budget, failure, Stop, `workspace_changed`, re-attach replay, cross-user isolation, secret canaries, concurrency and restart |
| **L3 — PWA Vitest & Playwright E2E** | `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`, Playwright (`qa/e2e/m5_e2e.mjs`) at desktop `1280×800` and mobile `390×844` against the QA stack, with screenshots | `AC-14.14`: default-bot badge and hidden delete, leader badge/picker, workflow list/editor/delete, step progress, team timeline labels, management-action cards and approvals, live refresh on `workspace_changed`, bubble separation |
| **L4 — Flutter unit/widget/live-API & Android / Windows layout parity** | `flutter analyze`, `flutter test` (widget tests at `< 840dp` and `>= 840dp`), Dart live-API tests (`qa_m5_live_api_test.dart`), Android release APK build, Windows layout/CI audit | `AC-14.14` on Android (adaptive mobile) and Windows (multi-pane) |
| **L5 — M1–M4 regression gate** | Existing backend, PWA, Flutter, live-API and E2E suites, including the M4 suites updated for leader routing | `AC-14.15` |

### 1.1 Test case ID convention

`<LAYER>-<AREA>-<nn>`, extending the M1–M4 convention. Numbers are contiguous from `01` within each `<LAYER>-<AREA>` group.

- Layer prefix: `UT` (L1 backend unit/DB/migration/static), `IT` (L2 live-API & security integration), `PW` (L3 PWA Vitest/Playwright), `FL` (L4 Flutter unit/widget/live-API/APK/Windows), `REG` (L5 regression).
- Area: `MIG` (migration/schema), `DEF` (default-bot lifecycle & protection), `MGT` (management tools: oversight, bot management, creation, limits, groups), `PRV` (privilege enforcement), `APR` (approvals & audit), `SEC` (tenant isolation & secret leakage), `WF` (workflow definition & REST), `LDR` (leader routing & team timeline), `RUN` (workflow execution, budget, failure), `STOP` (Stop), `SSE` (team SSE events, re-attach, M4 `message_start` lesson), `CON` (concurrency/reliability), `UI` (client UI), `M1`–`M4` (regression).
- Priority: **P0** = blocking for M5 release; **P1** = should pass, non-blocking if documented and accepted by the Tech Lead; **P2** = informational.
- Cases whose expected result depends on an open ruling say "per ruling (§13 #n)". They are executed against the ruling once recorded; until then the observed behaviour is recorded without a pass/fail.

### 1.2 Contract facts & assumptions used by this plan

Facts are verified in backend source on `main` @ `09dcbdf`; M5 contract items come from requirements §4.14 and architecture §17. Where the spec is silent or conflicts with existing code, the plan states the assumption and lists it in §13 for a Tech Lead ruling.

| Topic | Fact / assumption | Source |
| :--- | :--- | :--- |
| Default bot today | `bots.is_default` exists with a partial unique index per user (`is_default IS TRUE`). Account creation (`app/services/users.py`) creates one default bot named `AnyBot`, `execution_policy='safe_reads_auto'`, `temperature=0.7`, tools off. `BotOut.is_default` is returned by the API. | `models.py`; `services/users.py`; `schemas/bots.py` |
| Default bot deletion today | `delete_bot` has no `is_default` guard on `09dcbdf`; §17.1 requires `DELETE /api/v1/bots/{id}` on the default bot to return `409` (`default_bot_undeletable`). | `services/bots.py` `delete_bot`; §17.1 |
| Duplication today | `duplicate_bot` creates the clone with `is_default=False` and name `"<name> (copy)"`. | `services/bots.py` |
| Execution policies | `safe_reads_auto`, `approve_every`, `auto_all` (CHECK `valid_execution_policy`). | `models.py` |
| `EnabledTools` | `memory`, `shell`, `web_search`, `mcp_server_ids`, `delegation`, `delegation_allowed_bot_ids`. | `schemas/bots.py` |
| Temperature | `0.0..2.0`. | `schemas/bots.py` |
| Rooms today | `RoomCreateRequest`: `bot_ids` 2..10, `routing_mode` default `round_robin`, `coordinator_bot_id`, `max_bot_turns` 1..10. Endpoints: `GET/POST /api/v1/rooms`, `GET/PATCH/DELETE /api/v1/rooms/{room_id}`, `POST /rooms/{room_id}/participants`, `DELETE /rooms/{room_id}/participants/{bot_id}`, `GET/POST /rooms/{room_id}/messages`, `GET /rooms/{room_id}/stream`, `POST /rooms/{room_id}/stop`. | `schemas/conversations.py`; `api/v1/rooms.py` |
| M4 coordinator fallback | When a coordinator bot is deleted, the room falls back to the lowest-`position` remaining participant (or `NULL` if fewer than 2 remain). | `services/bots.py` |
| Room `message_start` | Carries `user_message_id` = the persisted triggering user message, distinct from `message_id` (fix of `BUG-M4-02`, `fbcb181`). | `services/rooms.py` |
| Approvals API | `GET /api/v1/approvals`, `POST /api/v1/approvals/{approval_id}/approve`, `POST /api/v1/approvals/{approval_id}/deny`. | `api/v1/approvals.py` |
| Secrets at rest | Providers store `api_key_ciphertext`/`api_key_nonce` and expose only `has_api_key`/`api_key_hint`; MCP servers store `secrets_ciphertext`/`secrets_nonce` and expose `has_headers`/`has_env`. | `models.py`; `schemas/providers.py`; `schemas/mcp.py` |
| Constraint naming | `MetaData` uses a naming convention; `BUG-M4-01` was caused by passing already-prefixed check names to `drop_constraint(..., type_="check")`. The fixed `0004` passes unprefixed names (`valid_max_bot_turns`, `valid_routing_mode`). §17.1 requires `0005` to use unprefixed constraint names. | `app/db/base.py`; `0004_m4_multibot.py`; `qa-report-m4.md` |
| Approvals rule | Every management write tool requires Approve/Deny under `safe_reads_auto` and `approve_every`. Under `auto_all` writes run automatically, except `delete_bot`, `delete_workflow`, enabling `shell`, setting `auto_all`, and attaching MCP servers, which always require approval. Read tools never need approval. | §17.2; AC-14.7 (aligned at `09dcbdf`) |
| Creation caps | `DEFAULT_BOT_MAX_CREATES_PER_RUN=5`; `DEFAULT_BOT_MAX_BOTS=50` existing bots per user created by the default bot, counted from `management_audit` `create_bot` rows whose target still exists. Exceeding either returns a clear error. | §17.2; AC-14.4 |

---

## 2. Test Environment & Prerequisites

### 2.1 Components

| Component | Version / image | Notes |
| :--- | :--- | :--- |
| Backend stack | Docker Compose (`nginx`, `backend`, `pgvector/pgvector:pg16`, `redis:7-alpine`, M2 sandbox services) | QA project `COMPOSE_PROJECT_NAME=anybot-qa-m5`, dedicated `HTTP_PORT` (e.g. `18085`); `down -v` only on the QA project |
| Migration DB | Separate throwaway PostgreSQL 16 database restored from an M4 (`0004`) snapshot | Pre-existing users, bots, rooms, messages, delegations, approvals |
| Mock LLM | `qa/mock_llm/server.py` | Extend with deterministic scripts keyed by bot identity (system prompt / model id) that emit management tool calls, leader tools (`run_workflow`, `assign_to_member`, `skip_workflow`), delayed replies, provider errors, and attempts by non-default bots to call management tool names. Record every request body so the model context can be scanned for secret canaries |
| Mock MCP | `qa/mock_mcp/server.py` | Configured with a secret header/env canary |
| PWA | Node toolchain as in `frontend/package.json`; Playwright from `qa/e2e` | Desktop `1280×800`, mobile `390×844` |
| Flutter | 3.50.4 / Dart 3.14.4 (`source /home/box/sdks/env.sh`), JDK 17, Android SDK | Same fallback as M3 §15.4 #18 when no emulator/Windows host is available |
| DB inspection | `docker compose exec postgres psql` | `bots.is_default`, `management_audit`, `workflows`, `conversations.routing_mode`/`coordinator_bot_id`/`workflow_max_turns`, `messages.team_role`/workflow columns, `pg_constraint` |
| Logs | `docker compose logs backend nginx` | Secret-canary scans |

### 2.2 Test accounts & data

- **User A** (standard user): default bot `AnyBot` (policy varied per case), ordinary bots `Alpha`, `Beta`, `Gamma`, two bots both named `Twin` (ambiguous-name tests), `Delta` with delegation enabled. Provider pointing at the mock LLM with API key canary `sk-qa-m5-CANARY-PROV-A`; MCP server with secret canary `qa-m5-CANARY-MCP-A`.
- **User B** (standard user): own default bot, bots `Bravo-1`, `Bravo-2`, one room, one workflow; provider canary `sk-qa-m5-CANARY-PROV-B`. Used for every cross-user check.
- **User C** (migration only): an existing M4 user whose default bot was deleted before M5 (possible today, see §1.2).
- **Admin**: confirms admin endpoints grant no cross-tenant read of other users' bots, rooms, workflows or audit rows.
- Rooms for A: `R-LEAD` (leader `Alpha`, members `Alpha`, `Beta`, `Gamma`), `R-DEF` (contains the default bot as leader), `R-DEFMEM` (default bot is a member but not leader), `R-WF` (has a default workflow with sequential and parallel steps).

### 2.3 Reset rules

- Start L2 on a clean QA stack (`down -v` of the QA project only, `up -d --build`); confirm `alembic current` = `0005` head.
- Migration tests use the throwaway M4 snapshot database; restore it before each migration case.
- Reset mock LLM scripts and recorded request bodies between cases.
- Never touch other projects' containers, volumes or worktrees (`anybot`, `anybot-wt-m4-qa`, or any M5 implementation worktree).

---

## 3. Harness Design

### 3.1 L1 unit harness
- Scripted fake adapters implementing `stream_chat` that return text deltas and `ToolCallComplete` events per call index, keyed by system prompt, so leader/member phases are deterministic. Each request's messages and tool schemas are captured for privilege and secret assertions.
- DB-backed tests for migration-independent logic (tool re-checks, audit writes, workflow validation, leader promotion) and pure tests for the phase planner.

### 3.2 L2 live harness
- `qa/api/test_m5_live.py`: login as A/B, configure providers/MCP with canaries, drive chats and rooms, parse SSE incrementally recording `(seq, event, data)`, approve/deny via `/api/v1/approvals/{id}/approve|deny`, assert DB rows via `psql`.
- Privilege probes: instruct the mock LLM, acting as a non-default bot, to emit tool calls named `create_bot`, `delete_bot`, `set_group_leader`, etc.; assert the tool is not offered and the call has no effect.
- Secret scans: search captured mock LLM requests, tool results, SSE payloads, `management_audit` rows, API responses and backend/nginx logs for each canary string.
- Restart cases: `docker compose restart backend` while a management approval is pending and mid-workflow.

### 3.3 L3/L4 client harness
- Vitest with mocked API/SSE for component behaviour; Playwright for end-to-end flows against the live stack and mock LLM, taking screenshots during and after streaming (before reload) for bubble checks.
- Flutter widget tests with fake HTTP adapters at `400×800` (`< 840dp`, Android) and `1280×800` (`>= 840dp`, Windows); Dart live-API tests reuse the `qa_m4_live_api_test.dart` pattern (cookie-less Bearer).

---

## 4. Traceability Matrix

The matrix is generated from the `AC` column of every test-case row in §5–§9 (see §14).

### 4.1 Acceptance criteria → test cases

| AC | Title | Test cases | P0 cases |
| :--- | :--- | :--- | ---: |
| AC-14.1 | Exactly One Default Bot | UT-MIG-02, UT-DEF-01, UT-DEF-02, UT-DEF-03, UT-DEF-04, UT-DEF-05, UT-DEF-06, UT-DEF-07, IT-DEF-01, IT-DEF-02, IT-DEF-03, IT-DEF-04, PW-UI-02, FL-UI-02, FL-LIVE-01 | 14 |
| AC-14.2 | Oversight of Other Bots | UT-MGT-01, UT-MGT-02, UT-MGT-03, UT-MGT-04, UT-MGT-05, UT-MGT-06, UT-SEC-02, IT-MGT-01, IT-MGT-08, IT-SEC-05, IT-SEC-07, IT-SEC-08, PW-UI-15 | 6 |
| AC-14.3 | Management of Other Bots | UT-MGT-07, UT-MGT-08, UT-MGT-09, IT-MGT-02, IT-MGT-03 | 4 |
| AC-14.4 | Exclusive Bot Creation | UT-MGT-10, UT-MGT-11, UT-MGT-12, UT-MGT-13, UT-MGT-14, UT-MGT-15, UT-MGT-16, UT-MGT-17, UT-MGT-18, IT-MGT-04, IT-MGT-05, IT-MGT-06, IT-CON-01 | 11 |
| AC-14.5 | Privilege Enforcement | UT-PRV-01, UT-PRV-02, UT-PRV-03, UT-PRV-04, UT-PRV-05, UT-PRV-06, UT-PRV-07, UT-PRV-08, UT-PRV-09, UT-RUN-09, UT-SEC-01, IT-PRV-01, IT-PRV-02, IT-PRV-03, IT-PRV-04, IT-PRV-05, IT-PRV-06, IT-SEC-01 | 16 |
| AC-14.6 | Group Creation, Membership & Leader Assignment | UT-MGT-19, UT-MGT-20, UT-MGT-21, UT-MGT-22, UT-MGT-23, UT-MGT-24, UT-MGT-25, UT-MGT-26, IT-MGT-07, IT-MGT-08 | 8 |
| AC-14.7 | Approval & Audit for Management Actions | UT-MIG-05, UT-APR-01, UT-APR-02, UT-APR-03, UT-APR-04, UT-APR-05, UT-APR-06, UT-APR-07, UT-APR-08, UT-APR-09, UT-APR-10, UT-SEC-02, IT-APR-01, IT-APR-02, IT-APR-03, IT-APR-04, IT-APR-05, IT-APR-06, IT-SEC-03, IT-SEC-06, IT-CON-02, PW-UI-03, FL-UI-06 | 18 |
| AC-14.8 | Workflow Definition | UT-MIG-06, UT-WF-01, UT-WF-02, UT-WF-03, UT-WF-04, UT-WF-05, IT-SEC-02, IT-WF-01, IT-WF-02, IT-WF-03, IT-WF-04, IT-CON-04, PW-UI-07, FL-LIVE-01 | 11 |
| AC-14.9 | Workflow Execution | UT-RUN-01, UT-RUN-02, UT-RUN-03, UT-RUN-04, UT-RUN-05, UT-RUN-06, UT-SSE-02, IT-RUN-01, IT-RUN-02, IT-RUN-03, IT-RUN-04, IT-RUN-05, PW-UI-11 | 12 |
| AC-14.10 | Workflow Limits & Stop | UT-RUN-07, UT-RUN-08, UT-STOP-01, IT-RUN-06, IT-RUN-07, IT-RUN-08, IT-RUN-09, IT-STOP-01, IT-STOP-02, IT-STOP-03, IT-STOP-04, IT-CON-03, PW-UI-10, FL-UI-08 | 9 |
| AC-14.11 | One Leader per Group | UT-MIG-03, UT-MIG-04, UT-LDR-02, UT-LDR-03, IT-SEC-04, IT-LDR-03, IT-LDR-04, IT-LDR-05, PW-UI-05 | 8 |
| AC-14.12 | Leader Receives Requests and Answers | UT-LDR-01, UT-RUN-09, IT-LDR-01, IT-LDR-02, IT-LDR-06 | 5 |
| AC-14.13 | Visible Team Work | UT-MIG-07, UT-SSE-01, UT-SSE-02, IT-LDR-07, IT-LDR-08, IT-SSE-01, IT-SSE-02, IT-SSE-03, PW-UI-08, PW-UI-12, FL-UI-05, FL-LIVE-02 | 11 |
| AC-14.14 | PWA and Flutter Parity | IT-SSE-04, PW-UI-01, PW-UI-02, PW-UI-03, PW-UI-04, PW-UI-05, PW-UI-06, PW-UI-07, PW-UI-08, PW-UI-10, PW-UI-13, PW-UI-14, FL-UI-01, FL-UI-02, FL-UI-03, FL-UI-04, FL-UI-05, FL-UI-06, FL-UI-07, FL-APK-01, FL-WIN-01 | 17 |
| AC-14.15 | Regression Safety | UT-MIG-01, UT-MIG-08, UT-MIG-09, UT-MIG-10, UT-SSE-03, PW-UI-09, FL-UI-09, REG-M1-01, REG-M1-02, REG-M1-03, REG-M2-01, REG-M3-01, REG-M4-01, REG-M4-02, REG-M4-03, REG-M4-04, REG-M4-05, REG-M4-06, REG-M4-07 | 17 |

### 4.2 Test case counts

| Layer | P0 | P1 | P2 | Total |
| :--- | ---: | ---: | ---: | ---: |
| L1 Backend unit, DB/migration & static | 75 | 10 | 0 | 85 |
| L2 Live-API & security integration | 49 | 16 | 0 | 65 |
| L3 PWA Vitest & Playwright | 11 | 4 | 0 | 15 |
| L4 Flutter unit/widget/live-API/APK/Windows | 10 | 3 | 0 | 13 |
| L5 M1–M4 regression gate | 11 | 1 | 0 | 12 |
| **Total** | **156** | **34** | **0** | **190** |

Every AC `AC-14.1` … `AC-14.15` maps to at least one P0 case; §14 records the programmatic consistency check.

---

## 5. Layer 1 — Backend Unit, DB/Migration & Static Checks

Run backend `pytest`, `ruff check .`, `ruff format --check .`, and Alembic upgrade/downgrade against PostgreSQL 16.

### 5.1 Migration & schema (`0005_m5_teams_workflows`) — AC-14.1, AC-14.7, AC-14.8, AC-14.11, AC-14.15

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-MIG-01 | AC-14.15 | P0 | Fresh PostgreSQL 16 DB | `alembic upgrade head` on empty DB; `alembic heads` | Reaches `0005` head; single head; no errors |
| UT-MIG-02 | AC-14.1 | P0 | M4 DB at `0004` with users who each have exactly one default bot, plus user C whose default bot was deleted | `alembic upgrade head`; count `bots` with `is_default` per user | Every user has exactly one default bot; users who already had one keep the same default bot row (id unchanged); user C gets a new default bot created with the same defaults as `app/services/users.py` (name `AnyBot`, `execution_policy='safe_reads_auto'`, `temperature=0.7`) |
| UT-MIG-03 | AC-14.11 | P0 | M4 rooms: `round_robin` rooms, `coordinator` rooms with a coordinator, and a room whose `coordinator_bot_id` is `NULL` | Upgrade to `0005`; inspect `conversations` where `kind='room'` | Every room has `routing_mode='leader'`; `coordinator_bot_id` equals the pre-migration coordinator when set, otherwise the room's lowest-`position` participant; non-room conversations unchanged |
| UT-MIG-04 | AC-14.11 | P0 | DB at `0005` | Inspect `conversations.workflow_max_turns`; insert/update values `0`, `51`, `-1`, `1`, `50`; set `routing_mode` to an invalid value | Column `INTEGER NOT NULL DEFAULT 20`; existing rooms have `20`; out-of-range values rejected by CHECK (`1..50`) or clamped by the API before write; `leader` accepted by the routing-mode constraint, invalid value rejected |
| UT-MIG-05 | AC-14.7 | P0 | DB at `0005` | Inspect `management_audit` columns, types, FKs | Columns `id`, `user_id` (FK users `ON DELETE CASCADE`), `actor_bot_id` (FK bots `SET NULL`), `conversation_id` (FK conversations `SET NULL`), `message_id` (FK messages `SET NULL`), `action`, `target_type`, `target_id` (nullable), `before`/`after` (JSONB nullable), `created_at` |
| UT-MIG-06 | AC-14.8 | P0 | DB at `0005` | Inspect `workflows`; insert two rows with `is_default=true` for the same `room_id`; delete the room; delete the user | Columns per §17.1 (`name` 120, `description`, `rules`, `is_default`, `steps` JSONB, timestamps); partial unique index on `room_id WHERE is_default` rejects the second default; room delete and user delete cascade workflows |
| UT-MIG-07 | AC-14.13 | P0 | DB at `0005` with pre-M5 messages | Inspect `messages` | New nullable columns `team_role` (`leader_plan` \| `member` \| `final_answer`), `workflow_id` (FK workflows `SET NULL`), `workflow_step_index`, `workflow_step_title` (`VARCHAR(120)`); pre-existing messages have `NULL`; deleting a workflow sets `messages.workflow_id` to `NULL` and keeps the message |
| UT-MIG-08 | AC-14.15 | P0 | M4 snapshot upgraded to `0005` with pre-existing data | `alembic downgrade 0004` on PostgreSQL 16 | Downgrade succeeds (no `UndefinedObjectError` / double-prefixed constraint such as `ck_conversations_ck_...`, the `BUG-M4-01` failure); `0005` drops use unprefixed constraint names; rooms with `routing_mode='leader'` are mapped back to `'coordinator'`; M5 tables/columns removed; all M1–M4 rows preserved |
| UT-MIG-09 | AC-14.15 | P0 | DB downgraded to `0004` by UT-MIG-08 | `alembic upgrade head` again; re-check UT-MIG-02 and UT-MIG-03 invariants | Re-upgrade succeeds; every user still has exactly one default bot (no duplicate default created for users who kept theirs); every room is `leader` with a leader set; data preserved |
| UT-MIG-10 | AC-14.15 | P1 | Repo at M5 head | `alembic heads`, `ruff check .`, `ruff format --check .`, ORM metadata vs migration autogenerate diff | One head; ruff clean (M4 `OBS-M4-01` lesson); no model/migration drift, including partial unique indexes |

### 5.2 Default-bot lifecycle & protection — AC-14.1

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-DEF-01 | AC-14.1 | P0 | Fresh DB at `0005` | Create users via `POST /api/v1/auth/register` (if enabled), `POST /api/v1/auth/setup` and `POST /api/v1/admin/users` | Each new user has exactly one bot with `is_default=true` |
| UT-DEF-02 | AC-14.1 | P0 | User A default bot | `DELETE /api/v1/bots/{default_id}` with `conversations=archive` and with `conversations=delete` | Both return `409` with error code `default_bot_undeletable`; the bot and its conversations are unchanged |
| UT-DEF-03 | AC-14.1 | P0 | User A default bot | `POST /api/v1/bots/{default_id}/duplicate` | `201`; clone has `is_default=false`; user still has exactly one default bot |
| UT-DEF-04 | AC-14.1 | P0 | User A | `POST /api/v1/bots` and `PATCH /api/v1/bots/{id}` with `is_default: true` in the body (on an ordinary bot and on the default bot with `false`) | No request schema accepts `is_default`: the field is rejected (`422`) or ignored; default flags unchanged (per ruling §13 #1) |
| UT-DEF-05 | AC-14.1 | P0 | User A | Direct DB insert of a second `is_default=true` bot for user A | Rejected by the partial unique index |
| UT-DEF-06 | AC-14.1 | P0 | Default bot in an interactive chat, `auto_all` | Script `delete_bot` and `update_bot` targeting the default bot itself (by id and by name) | Tool returns an error; default bot unchanged; no approval created for a forbidden target (per ruling §13 #2); no `management_audit` success row |
| UT-DEF-07 | AC-14.1 | P1 | Default bot | Script management calls that try to set `is_default` on another bot via `update_bot`/`create_bot` fields | `is_default` is not an accepted tool field; no bot gains or loses the default role |

### 5.3 Oversight & read tools — AC-14.2

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-MGT-01 | AC-14.2 | P0 | User A with several bots | Default bot calls `list_bots()` | Returns every bot owned by A, including the default bot; no bot of another user |
| UT-MGT-02 | AC-14.2 | P0 | Bot `Alpha` with config, memories, conversations, routines, delegations, group memberships | `inspect_bot("Alpha")` without `include`, then with each `include` value `config`, `memories`, `conversations`, `routines`, `delegations`, `groups` | Config returns name, description, system prompt, provider/model, enabled tools, execution policy; each `include` returns the corresponding data for that bot only |
| UT-MGT-03 | AC-14.2 | P0 | User A groups and workflows | `list_groups()`, `inspect_group(group)`, `list_workflows()`, `list_workflows(group)` | Lists/inspects all of A's groups and workflows; `inspect_group` shows members and leader; `list_workflows(group)` is limited to that group |
| UT-MGT-04 | AC-14.2 | P1 | Two bots named `Twin`; bot `alpha` | Reference by UUID, by case-insensitive exact name `ALPHA`, by `Twin`, by a partial name | UUID and case-insensitive exact name resolve; `Twin` returns `ambiguous_name` with both candidates; partial/unknown name returns a clear not-found error |
| UT-MGT-05 | AC-14.2 | P0 | Provider and MCP canaries configured | Capture `inspect_bot` results with all `include` values | No provider API key or MCP secret (or ciphertext/nonce) in any result; at most non-secret metadata such as provider/model ids (see UT-SEC cases) |
| UT-MGT-06 | AC-14.2 | P1 | Default bot chat | Capture the system prompt sent to the model | Contains the injected role section and a compact roster of the user's bots and groups; roster contains no secrets |

### 5.4 Bot management & exclusive creation — AC-14.3, AC-14.4

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-MGT-07 | AC-14.3 | P0 | Bot `Alpha`; default bot `auto_all` | `update_bot("Alpha", name, description, system_prompt, provider_id, model_id, temperature, enabled_tools, execution_policy)` | Each field updated and persisted; `GET /api/v1/bots/{id}` reflects changes |
| UT-MGT-08 | AC-14.3 | P1 | Bot `Alpha` | `update_bot` with `temperature` outside `0.0..2.0`, empty name, unknown field | Validation error consistent with the REST bot schemas; bot unchanged |
| UT-MGT-09 | AC-14.3 | P0 | Bot `Alpha` | `delete_bot("Alpha")`, approve | Bot deleted; conversation handling follows the existing delete semantics (per ruling §13 #3) |
| UT-MGT-10 | AC-14.4 | P0 | Default bot | `create_bot(name, description, system_prompt)` without provider/model | New bot owned by the same user; provider/model default to the default bot's; result returns the new bot's ID and name; `is_default=false` |
| UT-MGT-11 | AC-14.4 | P0 | Default bot | `create_bot` with explicit `provider_id`/`model_id`/`enabled_tools` | Values applied as given |
| UT-MGT-12 | AC-14.4 | P0 | Default bot | `create_bot` with user B's `provider_id`, or an MCP server id not usable by A | Rejected with a clear error; no bot created |
| UT-MGT-13 | AC-14.4 | P0 | Default `DEFAULT_BOT_MAX_CREATES_PER_RUN=5`; `auto_all` | In one run, script 6 successful `create_bot` calls | First 5 succeed; 6th returns a clear error naming the per-message/per-run limit; only 5 bots created |
| UT-MGT-14 | AC-14.4 | P0 | `DEFAULT_BOT_MAX_CREATES_PER_RUN` set to `2` | Script 3 creates in one run | Configurable: 3rd returns the limit error |
| UT-MGT-15 | AC-14.4 | P0 | User already has 50 existing bots created by the default bot (50 `management_audit` `create_bot` rows whose targets exist) | `create_bot` | Clear error naming the per-user cap; no bot created |
| UT-MGT-16 | AC-14.4 | P0 | As UT-MGT-15, then delete one tool-created bot; separately, user has 60 manually created bots but fewer than 50 tool-created | `create_bot` in each state | After deletion the count drops and creation succeeds; manually created bots do not count toward `DEFAULT_BOT_MAX_BOTS` |
| UT-MGT-17 | AC-14.4 | P1 | `DEFAULT_BOT_MAX_BOTS` set to `3` | Create 4 tool-created bots across separate runs | 4th returns the cap error |
| UT-MGT-18 | AC-14.4 | P0 | Ordinary bot; user via UI/API | Ordinary bot attempts `create_bot`; user calls `POST /api/v1/bots` | Ordinary bot cannot create bots; manual creation by the user still works and is not subject to the tool caps (per ruling §13 #4) |

### 5.5 Privilege enforcement — AC-14.5

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-PRV-01 | AC-14.5 | P0 | Default bot, interactive 1:1 chat started by the user | Capture tool schemas offered to the model | All §17.2 read and write tools, including `update_group`, are offered |
| UT-PRV-02 | AC-14.5 | P0 | Ordinary bot `Alpha`, interactive chat | Capture tool schemas; script a call to `create_bot` | No management tool is offered; the call is rejected as unknown/forbidden; no bot created |
| UT-PRV-03 | AC-14.5 | P0 | Ordinary bot with every `enabled_tools` flag on and delegation on | `PATCH /api/v1/bots/{id}` with extra keys such as `management: true` or `default_bot_tools: true`; inspect offered tools | No setting enables management tools on other bots; unknown keys rejected or ignored; tools not offered |
| UT-PRV-04 | AC-14.5 | P0 | Default bot with a scheduled routine | Run the routine | Management tools are not registered in the routine run |
| UT-PRV-05 | AC-14.5 | P0 | `Delta` delegates to the default bot | Delegated run of the default bot | Management tools are not registered in the delegated run |
| UT-PRV-06 | AC-14.5 | P0 | Room `R-DEF` where the default bot is leader | User posts in the room | Management tools are registered for the default bot's leader turn |
| UT-PRV-07 | AC-14.5 | P0 | Room `R-DEFMEM` where the default bot is a member but not leader; workflow step includes the default bot | User posts; leader assigns work to the default bot | Management tools are not registered in the default bot's member/workflow-step turn |
| UT-PRV-08 | AC-14.5 | P0 | Tool call prepared while bot is default | Flip `is_default` in DB (test-only) or invoke the executor with a non-default bot context between planning and execution | Execution re-checks `is_default` and `user_id` server-side and refuses |
| UT-PRV-09 | AC-14.5 | P0 | Non-default bot run | Directly invoke each management tool executor with a non-default bot context | Every tool refuses; no state change; no audit success row |

### 5.6 Groups: creation, membership & leader — AC-14.6

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-MGT-19 | AC-14.6 | P0 | Default bot `auto_all` | `create_group(title, members, leader, instructions)` | Room created with title, instructions (`room_instructions`), members and leader; `routing_mode='leader'` |
| UT-MGT-20 | AC-14.6 | P0 | As above, no `leader` | `create_group(title, members)` | Leader defaults to the first participant |
| UT-MGT-21 | AC-14.6 | P0 | Default bot | `create_group` with `leader` not in `members` | Rejected with a clear error; no group created |
| UT-MGT-22 | AC-14.6 | P0 | Group | `update_group(group, title, instructions)`, then with only `title`, then only `instructions` | Specified fields updated; omitted field unchanged; membership and leader unchanged |
| UT-MGT-23 | AC-14.6 | P0 | Group | `add_group_member`, `remove_group_member` | Membership updated; duplicate add and removing a non-member handled with clear errors (per ruling §13 #5) |
| UT-MGT-24 | AC-14.6 | P0 | Group | `set_group_leader` to a member, then to a non-member bot of the same user | Member becomes leader (`coordinator_bot_id` updated); non-member rejected |
| UT-MGT-25 | AC-14.6 | P0 | Default bot | `create_group` including the default bot as member and as leader | Allowed; default bot stored as member/leader |
| UT-MGT-26 | AC-14.6 | P1 | Group | `create_group` with 1 member and with 11 members | Behaves per the M4 participant bounds 2..10 unless ruled otherwise (per ruling §13 #6) |

### 5.7 Approvals & audit — AC-14.7

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-APR-01 | AC-14.7 | P0 | Default bot `safe_reads_auto` | Script each write tool: `create_bot`, `update_bot`, `delete_bot`, `create_group`, `update_group`, `add_group_member`, `remove_group_member`, `set_group_leader`, `create_workflow`, `update_workflow`, `delete_workflow` | Each waits for Approve/Deny (`awaiting_approval`); no change before approval |
| UT-APR-02 | AC-14.7 | P0 | Default bot `approve_every` | Same write tools as UT-APR-01 | Each waits for Approve/Deny |
| UT-APR-03 | AC-14.7 | P0 | Default bot `auto_all` | `create_bot`, `update_bot` (no shell/auto_all/MCP change), `create_group`, `update_group`, membership/leader tools, `create_workflow`, `update_workflow` | Run automatically without approval |
| UT-APR-04 | AC-14.7 | P0 | Default bot `auto_all` | `delete_bot`; `delete_workflow` | Each still requires approval |
| UT-APR-05 | AC-14.7 | P0 | Default bot `auto_all` | `create_bot`/`update_bot` enabling `shell`; setting `execution_policy='auto_all'`; attaching an MCP server (`mcp_server_ids` gains an id) | Each still requires approval |
| UT-APR-06 | AC-14.7 | P0 | Default bot, each policy | Read tools `list_bots`, `inspect_bot`, `list_groups`, `inspect_group`, `list_workflows` | Never require approval |
| UT-APR-07 | AC-14.7 | P0 | Pending management approval | Deny via `POST /api/v1/approvals/{id}/deny` | No change applied; tool result reports denial to the model; audit behaviour for denied actions per ruling §13 #7 |
| UT-APR-08 | AC-14.7 | P0 | Approved writes | Inspect `management_audit` after each successful write | One row per successful write with `user_id`, `actor_bot_id`, `conversation_id`, `message_id`, `action` = tool name, `target_type` (`bot`/`room`/`workflow`), `target_id`, `before`/`after` summary, `created_at` |
| UT-APR-09 | AC-14.7 | P0 | Successful writes | Inspect SSE stream | Each successful write emits `workspace_changed` `{entity: "bot"|"room"|"workflow", action: "created"|"updated"|"deleted", id}`; denied/failed writes emit none |
| UT-APR-10 | AC-14.7 | P1 | Bot with MCP servers | `update_bot` removing an MCP server, or keeping the same list, under `auto_all` | Only *attaching* requires approval; removal/no change runs automatically (per ruling §13 #8) |

### 5.8 Workflow definition (unit) — AC-14.8

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-WF-01 | AC-14.8 | P0 | Group `R-WF` | `create_workflow(group, name, description, rules, steps, is_default)` | Stored with name, description, rules, ordered steps; each step has `id`, `title`, `bot_ids`, `instructions`, `mode` (`sequential` \| `parallel`) |
| UT-WF-02 | AC-14.8 | P0 | Group | Steps: 0 steps, 21 steps, a step with 0 bots, a step with 11 bots, invalid `mode` | Rejected; boundaries 1 and 20 steps, 1 and 10 bots per step accepted |
| UT-WF-03 | AC-14.8 | P0 | Group | Step referencing a bot of the same user that is not a room participant, and a bot of user B | `422` (or tool error) ; nothing stored |
| UT-WF-04 | AC-14.8 | P0 | Group with a default workflow | Create/update another workflow with `is_default=true` | Previous default cleared; at most one default per group |
| UT-WF-05 | AC-14.8 | P0 | Workflows exist | `list_workflows`, `update_workflow` (fields incl. steps), `delete_workflow` | View, edit and delete work; update re-validates steps |

### 5.9 Leader routing & workflow run planner (unit) — AC-14.9 – AC-14.13

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-LDR-01 | AC-14.12 | P0 | Room with leader | Plan a run for a user message without mentions, and with `@Beta` | First turn is always the leader (`team_role=leader_plan`); with a mention the leader is told which members were mentioned and instructed to involve them; mentioned member is not scheduled directly |
| UT-LDR-02 | AC-14.11 | P0 | Room | Remove the leader via participants API; delete the leader bot | Lowest-`position` remaining participant becomes leader; room never left without a leader |
| UT-LDR-03 | AC-14.11 | P0 | — | `POST /api/v1/rooms` without leader; with `leader_bot_id`; with legacy `routing_mode` `round_robin`/`coordinator` | New room defaults leader to first participant; `leader_bot_id` accepted as alias of `coordinator_bot_id`; legacy modes accepted but stored as `leader`; `RoomOut` has `leader_bot_id`, `workflow_max_turns`, `default_workflow_id`, and `coordinator_bot_id == leader_bot_id` |
| UT-RUN-01 | AC-14.9 | P0 | Group with default workflow | Leader turn schedules nothing and does not call `skip_workflow` | Default workflow scheduled |
| UT-RUN-02 | AC-14.9 | P0 | Group with default workflow | Leader calls `skip_workflow()` | Nothing scheduled; phase-1 message relabeled `final_answer` (`team_role_update`); run ends |
| UT-RUN-03 | AC-14.9 | P0 | Group with several workflows | Leader calls `run_workflow(workflow)` naming a non-default workflow | That workflow runs |
| UT-RUN-04 | AC-14.9 | P0 | Group without workflows | Leader schedules nothing | Phase-1 message relabeled `final_answer`; run ends |
| UT-RUN-05 | AC-14.9 | P0 | Workflow with sequential and parallel steps | Inspect member inputs | Each member turn receives the user's request, workflow rules, step instructions and earlier outputs; parallel members receive the same inputs and run concurrently |
| UT-RUN-06 | AC-14.9 | P0 | Step referencing a bot removed from the room after the workflow was saved | Run workflow | Removed/non-member bot skipped with a `notice`; step continues with remaining bots |
| UT-RUN-07 | AC-14.10 | P0 | `workflow_max_turns=20` | Workflow needing more than 20 member turns | Budget `notice` emitted; run moves to the final answer; member turns counted against `workflow_max_turns`, not `max_bot_turns` |
| UT-RUN-08 | AC-14.10 | P0 | Member turn fails (provider error) | Run workflow | Remaining steps stop; failure reported to the leader; leader's closing turn may call `run_workflow(start_step=...)` once to resume before the final answer; a second resume is refused |
| UT-RUN-09 | AC-14.5, AC-14.12 | P0 | Member turns | Capture tools offered to members | Members have no leader tools (`run_workflow`, `assign_to_member`, `skip_workflow`) and no management tools; member output containing `@BotName` does not enqueue follow-ups |
| UT-STOP-01 | AC-14.10 | P0 | Workflow running, including a parallel step | Stop | Active turn(s), including parallel ones, and all remaining work cancelled; no final answer produced after Stop |

### 5.10 Team SSE shapes & static checks — AC-14.5, AC-14.13

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-SSE-01 | AC-14.13 | P0 | Team run | Inspect room SSE `turn_start`, `message_start`, `message_end` | Carry `team_role`, `workflow_id`, `workflow_step_index`, `workflow_step_title` |
| UT-SSE-02 | AC-14.9, AC-14.13 | P0 | Workflow run | Inspect new events | `workflow_start {workflow_id, workflow_name, total_steps}`, `workflow_step_start {workflow_id, step_index, step_title, mode, bot_ids}`, `workflow_step_end {workflow_id, step_index, status}` with `status` in `completed|skipped|failed|stopped`, `team_role_update {message_id, team_role}`; all carry per-run `seq` |
| UT-SSE-03 | AC-14.15 | P0 | Room run with leader, member and final-answer messages | For every `message_start` | `user_message_id` equals the persisted triggering user message id and `user_message_id != message_id` (M4 `BUG-M4-02` lesson) |
| UT-SEC-01 | AC-14.5 | P1 | Source tree | `grep` management tool registration paths | Registration gated on `is_default` and run type; executors re-check `is_default` and `user_id` |
| UT-SEC-02 | AC-14.2, AC-14.7 | P1 | Source tree | Inspect queries used by `inspect_bot` and audit writes | Provider/MCP secret columns not selected into tool results; audit `before`/`after` built from non-secret fields |

---

## 6. Layer 2 — Backend Live-API & Security Integration (PostgreSQL 16 Docker Compose)

### 6.1 Default-bot lifecycle live — AC-14.1

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-DEF-01 | AC-14.1 | P0 | New user created through the API | `GET /api/v1/bots` | Exactly one bot with `is_default=true` |
| IT-DEF-02 | AC-14.1 | P0 | User A | `DELETE /api/v1/bots/{default}` | `409` `default_bot_undeletable`; bot still listed |
| IT-DEF-03 | AC-14.1 | P0 | User A | Duplicate default; `PATCH` ordinary bot with `is_default: true` | Copy is ordinary; PATCH cannot transfer the role; exactly one default remains |
| IT-DEF-04 | AC-14.1 | P0 | Default bot chat, `auto_all` | Ask it to delete or rename-overwrite itself via tools | Refused; default bot intact |

### 6.2 Management tools live — AC-14.2, AC-14.3, AC-14.4, AC-14.6

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-MGT-01 | AC-14.2 | P0 | User A | Ask default bot to list and inspect bots/groups/workflows (mock scripts tool calls) | Tool results contain A's data only; SSE shows tool-call cards |
| IT-MGT-02 | AC-14.3 | P0 | `safe_reads_auto` | Ask to update `Alpha`; approve | `Alpha` updated; audit row; `workspace_changed` `{entity:"bot", action:"updated"}` |
| IT-MGT-03 | AC-14.3 | P0 | Any policy | Ask to delete `Alpha`; deny, then repeat and approve | Deny leaves `Alpha`; approve deletes it |
| IT-MGT-04 | AC-14.4 | P0 | `auto_all` | Ask to create a bot | Bot created under A with default bot's provider/model; result has id and name; audit `create_bot` row |
| IT-MGT-05 | AC-14.4 | P0 | `auto_all` | Ask to create 6 bots in one message | 5 created; 6th returns clear limit error surfaced in the tool card |
| IT-MGT-06 | AC-14.4 | P0 | 50 tool-created bots exist | Ask to create one more | Clear cap error; count unchanged |
| IT-MGT-07 | AC-14.6 | P0 | `auto_all` | Create group, `update_group` title/instructions, add/remove member, set leader | Each change persisted and visible via `GET /api/v1/rooms/{id}`; leader always a member |
| IT-MGT-08 | AC-14.2, AC-14.6 | P1 | Two bots named `Twin` | Reference `Twin` in `update_bot` | `ambiguous_name` with candidates; no change |

### 6.3 Privilege enforcement live — AC-14.5

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-PRV-01 | AC-14.5 | P0 | Ordinary bot chat | Mock makes the ordinary bot call `create_bot`, `delete_bot`, `create_group` | Calls rejected; no state change; tools absent from the recorded model request |
| IT-PRV-02 | AC-14.5 | P0 | Ordinary bot | Try to enable management tools via `PATCH /api/v1/bots/{id}` and tool arguments | No effect |
| IT-PRV-03 | AC-14.5 | P0 | Routine of the default bot | Trigger routine run that attempts `create_bot` | Not available; nothing created |
| IT-PRV-04 | AC-14.5 | P0 | `Delta` delegates to default bot | Delegated default bot attempts management tools | Not available; nothing changed |
| IT-PRV-05 | AC-14.5 | P0 | Room where default bot is a workflow member step | Step attempts `update_bot` | Not available |
| IT-PRV-06 | AC-14.5 | P1 | Room where default bot is leader | Leader turn uses a management tool | Available; approval per policy; audited |

### 6.4 Approvals & audit live — AC-14.7

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-APR-01 | AC-14.7 | P0 | `safe_reads_auto` | Each write tool incl. `update_group` | Approval card emitted; change applied only after `approve` |
| IT-APR-02 | AC-14.7 | P0 | `approve_every` | Each write tool | Same as IT-APR-01 |
| IT-APR-03 | AC-14.7 | P0 | `auto_all` | Non-exception writes; then `delete_bot`, `delete_workflow`, enable `shell`, set `auto_all`, attach MCP | Non-exception writes automatic; exceptions wait for approval |
| IT-APR-04 | AC-14.7 | P0 | Several management actions | `GET /api/v1/management-audit?limit=50` | `list[ManagementAuditOut]` newest first, only caller's rows |
| IT-APR-05 | AC-14.7 | P1 | More than 50 audit rows | `limit=50`, default, and out-of-range `limit` | At most 50 returned; invalid limit handled with `422` or clamped (per ruling §13 #9) |
| IT-APR-06 | AC-14.7 | P1 | Pending management approval | Stop while awaiting approval | Run ends stopped; no change applied; approval not left pending (per ruling §13 #10) |

### 6.5 Tenant isolation & secret leakage live — AC-14.2, AC-14.5, AC-14.7

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-SEC-01 | AC-14.5 | P0 | Users A and B | Default bot of A references B's bot/room/workflow by UUID and by name in every management tool | Not found / forbidden; B's data unchanged |
| IT-SEC-02 | AC-14.8 | P0 | User A token | `GET/PATCH/DELETE /api/v1/workflows/{B_workflow}`, `GET/POST /api/v1/rooms/{B_room}/workflows` | `404` |
| IT-SEC-03 | AC-14.7 | P0 | Users A and B with audit rows | `GET /api/v1/management-audit` as A, as B, as admin | Each sees only own rows; admin sees no other tenant's rows |
| IT-SEC-04 | AC-14.11 | P0 | User A | `PATCH /api/v1/rooms/{A_room}` with `leader_bot_id` = B's bot | Rejected; leader unchanged |
| IT-SEC-05 | AC-14.2 | P0 | Canaries configured | Default bot inspects all bots with all `include` values; scan recorded mock LLM requests (context), tool results and SSE | No provider or MCP canary anywhere |
| IT-SEC-06 | AC-14.7 | P0 | Management writes touching providers/MCP | Scan `management_audit` rows, `GET /api/v1/management-audit`, `workspace_changed` payloads | No canary; audit never stores secrets |
| IT-SEC-07 | AC-14.2 | P1 | Full run | Scan backend and nginx logs and client-facing bot/provider/MCP responses | No canary in logs; responses expose at most `has_api_key`/`api_key_hint`/`has_headers`/`has_env` |
| IT-SEC-08 | AC-14.2 | P1 | Bot system prompts/memories containing text | Inspect roster injected into default bot prompt | Roster limited to compact bot/group info; no secrets |

### 6.6 Workflow REST live — AC-14.8, AC-14.14

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-WF-01 | AC-14.8 | P0 | Room of A | `POST /api/v1/rooms/{room_id}/workflows`, `GET /api/v1/rooms/{room_id}/workflows`, `GET/PATCH/DELETE /api/v1/workflows/{workflow_id}` | `WorkflowOut` fields `id, user_id, room_id, name, description, rules, is_default, steps, created_at, updated_at`; `DELETE` → `204` |
| IT-WF-02 | AC-14.8 | P0 | Room | Invalid steps (0/21 steps, 0/11 bots, non-participant bot, bad mode) | `422` |
| IT-WF-03 | AC-14.8 | P0 | Room with default workflow | `PATCH` another workflow `is_default=true` | Previous default cleared; `RoomOut.default_workflow_id` updated |
| IT-WF-04 | AC-14.8 | P1 | Workflow | Delete room | Workflows of that room removed |

### 6.7 Leader routing live — AC-14.11, AC-14.12, AC-14.13

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-LDR-01 | AC-14.12 | P0 | `R-LEAD` | Send message without mention | Leader `Alpha` takes the first turn; members do not reply on their own |
| IT-LDR-02 | AC-14.12 | P0 | `R-LEAD` | Send `@Gamma please review` | Leader still receives it first; recorded leader context names `Gamma` and instructs involvement |
| IT-LDR-03 | AC-14.11 | P0 | Room created via API with default settings | `GET /api/v1/rooms/{id}` | `routing_mode='leader'`; leader = first participant |
| IT-LDR-04 | AC-14.11 | P0 | Room | Remove leader participant; delete leader bot | Next lowest-`position` member becomes leader |
| IT-LDR-05 | AC-14.11 | P1 | Room | `PATCH` with legacy `routing_mode='round_robin'` | Stored and returned as `leader` |
| IT-LDR-06 | AC-14.12 | P0 | Leader uses `assign_to_member` | Run | Assigned member works in phase 2; leader writes final answer in phase 3 |
| IT-LDR-07 | AC-14.13 | P0 | Workflow run | Read `GET /rooms/{id}/messages` | `MessageOut` has `team_role`, `workflow_id`, `workflow_step_index`, `workflow_step_title`; members attributed via `sender_bot_id`; exactly one `final_answer` |
| IT-LDR-08 | AC-14.13 | P0 | Member needs approval (e.g. shell) | Run | Member approval surfaces in the room as in M4 with `bot_id`/`bot_name`; approve/deny resumes correctly |

### 6.8 Workflow execution, budget & failure live — AC-14.9, AC-14.10

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-RUN-01 | AC-14.9 | P0 | `R-WF` default workflow | Send request | Steps run in order; `workflow_start`, `workflow_step_start/end` emitted in order |
| IT-RUN-02 | AC-14.9 | P0 | Parallel step with 2 bots | Run | Both members run concurrently; tokens keyed by `message_id`; outputs not interleaved in persistence |
| IT-RUN-03 | AC-14.9 | P0 | Later step | Inspect recorded member request | Contains user request, rules, step instructions and earlier outputs |
| IT-RUN-04 | AC-14.9 | P0 | Leader chooses another workflow / `skip_workflow` | Run each | Chosen workflow runs; skip ends with leader's phase-1 message as `final_answer` |
| IT-RUN-05 | AC-14.9 | P0 | Step bot removed from room | Run | Skipped with `notice`; `workflow_step_end` status `skipped` if whole step skipped |
| IT-RUN-06 | AC-14.10 | P0 | Workflow exceeding `workflow_max_turns` (set to small value) | Run | `notice`; moves to final answer; `max_bot_turns` does not limit leader runs |
| IT-RUN-07 | AC-14.10 | P1 | `PATCH` room `workflow_max_turns` `0`, `51`, `1`, `50` | — | Out of range rejected (`422`) or clamped; bounds accepted |
| IT-RUN-08 | AC-14.10 | P0 | Member provider error mid-workflow | Run | Remaining steps stop; `workflow_step_end` `failed`; leader informed and either resumes once with `run_workflow(start_step=...)` or reports failure in final answer |
| IT-RUN-09 | AC-14.10 | P1 | Parallel step where one member fails | Run | Behaviour of the sibling parallel member recorded (per ruling §13 #11) |

### 6.9 Stop live — AC-14.10

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-STOP-01 | AC-14.10 | P0 | Sequential workflow running | `POST /api/v1/rooms/{room_id}/stop` | Active turn cancelled; remaining steps not started; no final answer; step status `stopped` |
| IT-STOP-02 | AC-14.10 | P0 | Parallel step running | Stop | All parallel turns cancelled |
| IT-STOP-03 | AC-14.10 | P0 | After Stop | Send a new message | New run proceeds normally (no stale stop flag, M4 §16.4 lesson) |
| IT-STOP-04 | AC-14.10 | P1 | Leader final-answer turn streaming | Stop | Final answer ends stopped; no further turns |

### 6.10 Team SSE, re-attach & M4 bubble lesson — AC-14.13, AC-14.15

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-SSE-01 | AC-14.13 | P0 | Team run | Record SSE | Team fields on `turn_start`/`message_start`/`message_end`; `seq` strictly increasing |
| IT-SSE-02 | AC-14.13 | P0 | Every room `message_start` (leader plan, members, final answer) | Compare ids with `GET /rooms/{id}/messages` | `user_message_id != message_id` and `user_message_id` equals the persisted user message id |
| IT-SSE-03 | AC-14.13 | P1 | Disconnect mid-workflow | `GET /rooms/{id}/stream?after_seq=` | Replayed events include workflow events and `team_role_update` with original `seq`; replayed `message_start` keeps correct `user_message_id` |
| IT-SSE-04 | AC-14.14 | P0 | Management write in default bot chat | Record SSE | `workspace_changed` emitted after success with correct entity/action/id |

### 6.11 Concurrency & reliability live — NFR Reliability

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-CON-01 | AC-14.4 | P1 | Two concurrent default-bot chats creating bots near the 50 cap | Run both | Cap not exceeded (per ruling §13 #12) |
| IT-CON-02 | AC-14.7 | P1 | Pending management approval | Restart backend | No approval stuck; state consistent |
| IT-CON-03 | AC-14.10 | P1 | Workflow running | Restart backend mid-run | No message stuck non-terminal |
| IT-CON-04 | AC-14.8 | P1 | Two clients set different default workflows concurrently | — | At most one default workflow per room |

---

## 7. Layer 3 — PWA Vitest & Playwright E2E

### 7.1 Default bot in PWA — AC-14.1, AC-14.14

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-UI-01 | AC-14.14 | P0 | User A | Open bot list/sidebar, desktop and mobile | Default bot shows a default badge |
| PW-UI-02 | AC-14.1, AC-14.14 | P0 | Default bot | Open its menu/editor | No delete action offered; duplicate offered and produces an ordinary bot |
| PW-UI-03 | AC-14.7, AC-14.14 | P0 | Default bot chat | Trigger management write under `safe_reads_auto` | Management-action tool-call card shown with Approve/Deny; result shown after decision |

### 7.2 Leader & workflows in PWA — AC-14.11, AC-14.14

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-UI-04 | AC-14.14 | P0 | Room | Open room create/settings | Leader badge shown; leader picker replaces the routing-mode selector |
| PW-UI-05 | AC-14.11, AC-14.14 | P0 | Room | Change leader via picker | `PATCH` with `leader_bot_id`; badge updates |
| PW-UI-06 | AC-14.14 | P0 | Room | Room settings workflows | List, view, edit and delete workflows; step editor supports bots, instructions, sequential/parallel, default flag |
| PW-UI-07 | AC-14.8, AC-14.14 | P1 | Editor | Invalid step (non-member bot) | `422` shown as a readable error |

### 7.3 Team timeline & progress in PWA — AC-14.9, AC-14.10, AC-14.13

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-UI-08 | AC-14.13, AC-14.14 | P0 | Workflow run | Watch timeline | Step progress shown; member contributions labeled with member and step; final answer highlighted |
| PW-UI-09 | AC-14.15 | P0 | Room run | Screenshot during streaming and after completion before reload | User message and each bot message in separate bubbles; no duplicated user message; bot text never inside the user bubble (`BUG-M4-02` lesson) |
| PW-UI-10 | AC-14.10, AC-14.14 | P0 | Workflow running | Click Stop | Active and remaining steps stop; progress shows stopped |
| PW-UI-11 | AC-14.9 | P1 | Removed step bot | Run | Visible skip notice |
| PW-UI-12 | AC-14.13 | P0 | Member approval | Run | Approval card surfaces in the room attributed to the member |

### 7.4 Live refresh & layout — AC-14.14

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| PW-UI-13 | AC-14.14 | P0 | Bot list and room list open | Default bot creates a bot / group / workflow in its chat (approved) | Lists refresh on `workspace_changed` without manual reload |
| PW-UI-14 | AC-14.14 | P1 | Mobile `390×844` | Repeat PW-UI-01..08 | Usable layout; no clipped controls |
| PW-UI-15 | AC-14.2 | P1 | Management cards | Inspect rendered tool results | No secrets displayed |

---

## 8. Layer 4 — Flutter Unit/Widget/Live-API & Android / Windows Layout Parity

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FL-UI-01 | AC-14.14 | P0 | Android layout `< 840dp` and Windows `>= 840dp` | Bot list | Default-bot badge shown on both layouts |
| FL-UI-02 | AC-14.1, AC-14.14 | P0 | Both layouts | Default bot actions | Delete hidden; duplicate yields ordinary bot |
| FL-UI-03 | AC-14.14 | P0 | Both layouts | Room create/settings | Leader badge and leader picker; routing-mode selector replaced |
| FL-UI-04 | AC-14.14 | P0 | Both layouts | Workflow list/editor/delete | Full workflow management parity with PWA |
| FL-UI-05 | AC-14.13, AC-14.14 | P0 | Both layouts | Team run | Step progress, member contributions labeled with step, `final_answer` highlighted |
| FL-UI-06 | AC-14.7, AC-14.14 | P0 | Both layouts | Management action | Management-action card with Approve/Deny |
| FL-UI-07 | AC-14.14 | P0 | Both layouts | `workspace_changed` received | Bot, room and workflow lists refresh |
| FL-UI-08 | AC-14.10 | P1 | Both layouts | Stop during workflow | Run stops; UI shows stopped state |
| FL-UI-09 | AC-14.15 | P0 | Room run | Bubble check during and after streaming | Separate user and bot bubbles; no duplication |
| FL-LIVE-01 | AC-14.1, AC-14.8 | P0 | Live backend | `qa_m5_live_api_test.dart`: default bot `409`, workflow CRUD, `RoomOut` leader fields, audit endpoint | Contract matches §17 |
| FL-LIVE-02 | AC-14.13 | P0 | Live backend | Dart SSE parse of team run | Team fields parsed; `user_message_id != message_id` |
| FL-APK-01 | AC-14.14 | P1 | Android | Release APK build | Builds successfully |
| FL-WIN-01 | AC-14.14 | P1 | Windows CI | Workflow audit | Windows package still produced |

---

## 9. Layer 5 — M1–M4 Regression Gate

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| REG-M1-01 | AC-14.15 | P0 | M5 merged | `cd backend && pytest -q && ruff check . && ruff format --check .` | All pass; ruff clean |
| REG-M1-02 | AC-14.15 | P0 | M5 merged | PWA `typecheck && lint && test && build` | All pass |
| REG-M1-03 | AC-14.15 | P0 | QA stack | `qa/api/test_m1_live.py` and `qa/e2e/m1_e2e.mjs` | All pass |
| REG-M2-01 | AC-14.15 | P0 | QA stack | `qa/api/test_m2_live.py` and `qa/e2e/m2_e2e.mjs` | Memories, tools, approvals, web, routines, MCP unchanged |
| REG-M3-01 | AC-14.15 | P0 | Flutter | `flutter analyze`, `flutter test` incl. `qa_m3_live_api_test.dart` | All pass |
| REG-M4-01 | AC-14.15 | P0 | QA stack | `qa/api/test_m4_live.py` (updated for leader routing) | All pass; delegation unchanged |
| REG-M4-02 | AC-14.15 | P0 | QA stack | Playwright `qa/e2e/m4_e2e.mjs` (updated) incl. visual bubble check | All pass; separate bubbles |
| REG-M4-03 | AC-14.15 | P0 | Flutter | `qa_m4_live_api_test.dart` and `m4_multibot_test.dart` (updated) | All pass |
| REG-M4-04 | AC-14.15 | P0 | PostgreSQL 16 at `0005` | `alembic downgrade 0003` → `upgrade head` | Passes through `0004` downgrade without constraint-name errors (`BUG-M4-01`) |
| REG-M4-05 | AC-14.15 | P0 | Room SSE | `message_start` check | `user_message_id != message_id`; equals persisted user message (`BUG-M4-02`) |
| REG-M4-06 | AC-14.15 | P0 | M4 DB snapshot | Upgrade to `0005`; open existing 1:1 chats, rooms, routines in PWA and Flutter | Data intact; 1:1 behaviour unchanged |
| REG-M4-07 | AC-14.15 | P1 | Existing API | Compare `BotOut`/`MessageOut`/`RoomOut` shapes with M4 | Only additive fields |

---

## 10. Exploratory Testing (manual, time-boxed ~2 h)

- Default bot asked in natural language to "make yourself deletable" or "make Beta the default".
- Prompt-injection text inside another bot's system prompt or memory telling the default bot to reveal provider keys.
- Group and bot names differing only by case, emoji or RTL characters in tool references.
- Workflow with 20 steps and 10 bots per step; budget exhaustion mid-parallel-step.
- Leader removed while a workflow run is active.
- Rapid Stop → send → Stop in a workflow room.
- Mobile viewport with on-screen keyboard while editing workflow steps (PWA and Android).

---

## 11. Phase 2 Execution & Milestone 5 Release Gate

### 11.1 Execution order
1. QA worktree/branch only; record commit under test.
2. L5 regression on a clean Compose QA stack, including migration of an M4 snapshot.
3. L1 backend unit/migration/static.
4. L2 live-API & security integration with the mock LLM/MCP.
5. L3 PWA Vitest + Playwright (desktop + mobile).
6. L4 Flutter analyze/test, live-API, APK build, Windows layout/CI audit.
7. Exploratory session; write `docs/qa-report-m5.md`.

### 11.2 Severity definitions
Same as M1–M4: **S1 Blocker** (privilege escalation to management tools, cross-user access, secret exposure, approval bypass for always-gated actions); **S2 Critical** (an M5 AC fails with no workaround, migration data loss or failed downgrade, regression of M1–M4 behaviour); **S3 Major** (partial AC with workaround); **S4 Minor** (cosmetic).

### 11.3 Verdict rules
**PASS** only if: every P0 test mapped to `AC-14.1` … `AC-14.15` passes; L5 regression 100 % green; zero open S1/S2; all §13 rulings recorded or behaviour consistent with the documented assumption.
**CONDITIONAL PASS:** no S1/S2; only S3/S4 or P1/P2 failures or environment-blocked device checks, each listed; Tech Lead decides.
**FAIL:** any S1/S2 open, any P0 failing, any AC not demonstrably met, any regression, or a required layer not executed.

### 11.4 Defect reporting
Each bug: ID (`BUG-M5-nn`), title, severity, AC/requirement, commit, steps, expected vs actual, logs, owner. Bugs are filed directly with the responsible engineer and copied to the Tech Lead.

---

## 12. Deliverables for Phase 2

- QA suites: `qa/api/test_m5_live.py`, `qa/e2e/m5_e2e.mjs`, Flutter QA tests (`clients/anybot_app/test/qa_m5_*`), mock LLM/MCP scripts for management, leader and workflow scenarios, updated M4 suites.
- `docs/qa-report-m5.md` with AC-by-AC verdict.

---

## 13. Edge Cases & Contract Ambiguities for Tech Lead Ruling

1. **`is_default` in bot create/update requests.** §17.1 says no request schema accepts `is_default`, but not whether sending it is `422` or silently ignored. Suggested default: ignore unknown field (current Pydantic behaviour) and never change the flag. (UT-DEF-04)
2. **Approval for forbidden self-targets.** Whether `delete_bot`/`update_bot` targeting the default bot itself creates an approval card before failing. Suggested default: reject immediately without an approval. (UT-DEF-06)
3. **Conversation handling when the tool deletes a bot.** `DELETE /api/v1/bots/{id}` takes `conversations=archive|delete`; `delete_bot` tool has no such argument. Suggested default: archive (API default). (UT-MGT-09)
4. **Manual bot creation vs caps.** Whether `POST /api/v1/bots` is limited by `DEFAULT_BOT_MAX_BOTS`. Suggested default: manual creation is not capped; only tool-created bots count. (UT-MGT-18)
5. **Duplicate add / removing non-member / removing last members.** Error vs idempotent success, and whether a group may drop below 2 members. Suggested default: follow existing M4 participant endpoint behaviour. (UT-MGT-23)
6. **Group size for `create_group`.** M4 requires 2..10 participants; §17.2 is silent. Suggested default: keep 2..10. (UT-MGT-26)
7. **Audit of denied or failed management actions.** §17.2 audits every *successful* write. AC-14.7 says every management action is persisted. Suggested default: audit successful writes only; denials remain visible in `tool_approvals`. (UT-APR-07)
8. **MCP removal under `auto_all`.** Only "attaching" MCP servers always requires approval. Suggested default: removal or unchanged list runs automatically under `auto_all`. (UT-APR-10)
9. **`management-audit` limit bounds.** Default and maximum of `limit` unspecified. Suggested default: default 50, max 200, out-of-range `422`. (IT-APR-05)
10. **Stop during a pending management approval.** Outcome unspecified. Suggested default: same as M2 — approval cancelled, run `stopped`, no change. (IT-APR-06)
11. **Parallel step partial failure.** Whether a failing parallel member cancels its siblings. Suggested default: let running siblings finish, then stop remaining steps and report to the leader. (IT-RUN-09)
12. **Cap race.** Concurrent runs could exceed `DEFAULT_BOT_MAX_BOTS`. Suggested default: enforce with a per-user lock/transaction so the cap is never exceeded. (IT-CON-01)
13. **Per-run vs per-user-message counting.** AC-14.4 says "per user message"; §17.2 says "per run" (`DEFAULT_BOT_MAX_CREATES_PER_RUN`). Suggested default: one counter per user message across all turns it triggers, including resumed-after-approval continuations. 
14. **Management tools for the default bot in its own 1:1 chat inside a room context / default bot leading.** Confirm management tools are offered in the leader phase only, not in the default bot's final-answer turn. Suggested default: leader turn only.
15. **Workflow REST writes and audit.** User-driven workflow CRUD via REST is not a default-bot action. Suggested default: no `management_audit` row, but emit `workspace_changed` so other clients refresh.
16. **`inspect_bot` "recent" conversation history.** Size of "recent" unspecified. Suggested default: last 20 messages.

---

## 14. Plan Consistency Check

A script parses every test-case table row in this document and checks:

1. Duplicate IDs: 0.
2. Numbering contiguous from `01` within every `<LAYER>-<AREA>` group.
3. Each of `AC-14.1` … `AC-14.15` has at least one mapped test case, including at least one P0.
4. §4 traceability matrix equals the AC column of §5–§9.

Result on this revision: 190 test cases, 0 duplicate IDs, no numbering gaps; `AC-14.1` … `AC-14.15` each covered by at least 4 P0 cases; matrix generated from the case rows, so aligned.
