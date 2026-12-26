# AnyBot Milestone 4 — QA Verification Report

- **Verdict:** **FAIL** *(2 blocking S2 bugs: `BUG-M4-01`, `BUG-M4-02`)*
- **Date:** Saturday, Dec 26, 2026 (UTC-5)
- **Target commit:** `main` at `5177487` (`5177487375a50d2d50bf0c4c23ba7658a28200cf`)
- **QA branch:** `qa/m4-test-suite` (isolated worktree `/workspace/projects/anybot-wt-m4-qa`)
- **Environment:** Isolated Docker Compose stack (`anybot-qa-m4`, `/tmp/anybot-qa-m4.env`, torn down cleanly after run): PostgreSQL 16 (`pgvector/pgvector:pg16`), Redis 7 (`redis:7-alpine`), restricted `docker-proxy`, `anybot-sandbox:latest`, `anybot-backend:qa-m4`, `anybot-nginx:qa-m4`, `qa/mock_llm/m4_server.py`, `qa/mock_web/server.py`, `qa/mock_mcp/server.py`.
- **Scope:** `docs/requirements.md` §4.13 (`AC-13.1`–`AC-13.13`), `docs/architecture.md` §16 (including §16.4 rulings), `docs/test-plan-m4.md`.

---

## Executive Summary

All M4 backend, PWA, and Flutter static/unit/regression suites passed, and the core multi-bot delegation engine, group room routing/guardrails, Stop controls, Redis re-attach, files/vision, interactive approval inheritance, Flutter live-API repositories, and Android release APK all functioned cleanly against live PostgreSQL 16 + Redis 7.

However, live testing and Playwright visual screenshot inspection uncovered **2 real S2 defects** that block M4 release sign-off:

1. **`BUG-M4-01` (S2, Backend Engineer) — Alembic `0004_m4_multibot.py` downgrade crashes on PostgreSQL 16** due to double-prefixed check constraint names (`ck_conversations_ck_conversations_valid_max_bot_turns`). SQLite unit tests masked this because only the `else:` branch passed short constraint names.
2. **`BUG-M4-02` (S2, Backend Engineer) — Live room SSE `message_start` emits `user_message_id == message_id`**, causing the PWA (`RoomsPage.tsx`) to merge streamed bot tokens directly into the user's purple chat bubble (`@"Backend Engineer" please checkBE_ROOM_REPLY`) and render a duplicate user bubble until page reload.

Fix both S2 bugs on `main` and request a targeted QA re-verification pass to turn the verdict **PASS**.

---

## Layer-by-Layer Results

| Layer | Check | Result | Exact Counts / Evidence |
| :--- | :--- | :--- | :--- |
| **L1 — Backend Static & Unit** | `ruff check .` | **PASS** | `All checks passed!` |
| **L1 — Backend Format** | `ruff format --check .` | **WARN** | 8 M4 files need formatting, 82 formatted (`OBS-M4-01`) |
| **L1 — Backend Unit** | `pytest` (`/tmp/qa-be-venv`) | **PASS** | **112 passed** in `20.79s` |
| **L1 — Migration (PG16)** | `alembic upgrade head` (fresh DB) | **PASS** | Reached `0004_m4_multibot (head)` cleanly |
| **L1 — Migration (PG16)** | `alembic downgrade 0003_m2_routines_mcp_align` | **FAIL** | `BUG-M4-01`: `UndefinedObjectError` on `ck_conversations_ck_conversations_valid_max_bot_turns` |
| **L2 — Live M4 API (PG16 + Redis)** | `qa/api/test_m4_live.py` | **PASS** | **9/9 passed** (`test_01`–`test_09`) |
| **L2 — Live Sync Timeout** | `DELEGATION_TIMEOUT_SECONDS=2` | **PASS** | `elapsed=2.12s`, `status=timed_out`, `duration_ms=2035`, `error=delegation_timed_out` |
| **L2 — Live Room SSE ID Contract** | `POST /api/v1/rooms/{id}/messages` | **FAIL** | `BUG-M4-02`: `message_start.message_id == user_message_id` |
| **L2 — Backend Logs Audit** | Tracebacks / unhandled / secrets | **PASS** | 0 tracebacks, 0 unhandled exceptions, 0 leaked `sk-test-m4-key` |
| **L3 — PWA Typecheck / Lint / Build** | `typecheck`, `lint`, `build` | **PASS** | 0 errors; Vite chunk warning `882.10 kB` (`OBS-M4-04`) |
| **L3 — PWA Unit/Component** | `npm test` (Vitest) | **PASS** | **10/10 files, 76/76 passed** in `3.80s` |
| **L3 — Playwright E2E** | `qa/e2e/m4_e2e.mjs` (1440×900 + 375×812) | **FAIL (visual)** | 7/7 assertions passed, 0 page errors, 0 HTTP 5xx; **visual screenshot `03b-room-reply.png` confirmed `BUG-M4-02`** |
| **L4 — Flutter Analyze & Unit** | `flutter analyze`, `flutter test` | **PASS** | 0 analyze issues; **78 passed, 10 skipped** (live tests skipped without env) |
| **L4 — Flutter Live M4 API** | `qa_m4_live_api_test.dart` (cookie-less) | **PASS** | **6/6 passed** (`BotsRepository`, `RoomsRepository`, `DelegationsRepository`, SSE) |
| **L4 — Android Release APK** | `make build-android-apk` + `apksigner`/`aapt` | **PASS** | `64,820,268 bytes (64.8 MB)`, SHA-256 `52c9ea45f39401ecf370861511cf86abd84c8a35462610c6d69501fe1e435ca5`, built in `70.8s` |
| **L5 — M1–M3 Regression Gate** | Backend + PWA + Flutter + M3 Live Dart | **PASS** | 112/112 pytest, 76/76 Vitest, 78/78 Flutter unit/widget, **10/10 `qa_m3_live_api_test.dart`** |

---

## `AC-13.1`–`AC-13.13` Traceability Matrix

| AC | Requirement Summary | Status | Verification Evidence |
| :--- | :--- | :--- | :--- |
| **AC-13.1** | Bot delegation opt-in, allowlist, strict cross-user & self isolation, `PATCH` merge, duplicate copy | **PASS** | `test_01`, `test_02`, `qa_m4_live_api_test.dart` `02`, Playwright `01` (`01-bots-collab.png`) |
| **AC-13.2** | `list_collaborator_bots` & `delegate_to_bot` (sync + async modes, target `delegation=false` allowed, "Handoff from <caller>") | **PASS** | `test_02`, `test_04`, `qa_m4_live_api_test.dart` `03` |
| **AC-13.3** | Guardrails: depth limit (default 3), cycle detection (`A -> B -> A`), ambiguous name error, sync timeout (120s / tested at 2s) | **PASS** | `test_03`, live timeout check (`elapsed=2.12s`, `status=timed_out`) |
| **AC-13.4** | `bot_delegations` audit trail (incl. rejected attempts), `GET /conversations/{id}/delegations`, tenant isolation, chat delegation cards | **PASS** | `test_02`, `test_03`, `test_04`, `02-delegation-card.png` (Alembic downgrade blocked by `BUG-M4-01`) |
| **AC-13.5** | Approval inheritance: sync pause + approve/deny with attribution, async headless deny, `approve_every` exemption, Stop cancels sync not async | **PASS** | `test_02`, `test_04`, `test_09` |
| **AC-13.6** | Group rooms CRUD, participants add/remove (`>= 2`), dedup/max 10, tenant isolation, legacy `/conversations` isolation, `DELETE /bots/{id}` coordinator fallback | **PASS** | `test_05`, `qa_m4_live_api_test.dart` `04`, `06` (downgrade blocked by `BUG-M4-01`) |
| **AC-13.7** | `@BotName` parser (multi-word/quoted, case-insensitive, ignores code/inline/email/prefix), `round_robin` & `coordinator` default routing | **PASS** | `test_06`, `qa_m4_live_api_test.dart` `05`, `03a-mention-autocomplete.png` |
| **AC-13.8** | Turn cap (default 5, hard max 10, 422 out of range), follow-up ping-pong cap, Stop halts active + queued turns & clears for next run, `409` concurrent guard | **PASS** | `test_06`, `test_07`, Playwright `04` |
| **AC-13.9** | Attributed SSE (`sender_bot_id`, `sender_bot_name`, `bot_id`, `bot_name`), persistence, re-attach (`/stream?after_seq=...`), `partial_error` status | **FAIL** | Persistence/re-attach/`partial_error` pass (`test_06`, `test_07`), **but `BUG-M4-02` collides `message_id == user_message_id` on `message_start`** |
| **AC-13.10** | Room files/vision, room bot delegating outside participants, bot-attributed tool/approval cards in rooms | **PASS** | `test_08` |
| **AC-13.11** | PWA parity: bot collaboration settings, rooms, `@` autocomplete, delegation cards, Stop, settings drawer, mobile 375×812 | **FAIL** | Hit visually by **`BUG-M4-02`** (`03b-room-reply.png`); all other UI checks pass; minor mobile/empty-stop polish in `OBS-M4-02`/`OBS-M4-03` |
| **AC-13.12** | Flutter parity (Android + Windows layout): repos, models, SSE, widgets, live API, signed release APK | **PASS** | `flutter analyze` 0 issues, 78/78 unit/widget, 6/6 live M4 Dart, signed 64.8 MB APK verified *(Windows MSIX/ZIP builds in GH Actions `windows-latest`)* |
| **AC-13.13** | M1–M3 regression gate | **PASS** | 112/112 pytest, 76/76 Vitest, 78/78 Flutter tests, 10/10 `qa_m3_live_api_test.dart` |

---

## Bug Reports

### `BUG-M4-01` — Alembic `0004_m4_multibot.py` downgrade fails on PostgreSQL 16
- **Severity:** **S2** (rollback migration broken on production database engine)
- **Owner:** **Backend Engineer**
- **File:Line:** `backend/alembic/versions/0004_m4_multibot.py:308-309`
- **Steps to Reproduce:**
  1. Start PostgreSQL 16 and run `alembic upgrade head` (reaches `0004_m4_multibot`).
  2. Run `alembic downgrade 0003_m2_routines_mcp_align`.
- **Expected:** Clean downgrade back to `0003_m2_routines_mcp_align`, dropping `bot_delegations`, `conversation_participants`, M4 columns, and M4 constraints.
- **Actual:** Crash with:
  ```
  asyncpg.exceptions.UndefinedObjectError: constraint "ck_conversations_ck_conversations_valid_max_bot_turns" of relation "conversations" does not exist
  [SQL: ALTER TABLE conversations DROP CONSTRAINT ck_conversations_ck_conversations_valid_max_bot_turns]
  ```
- **Root Cause:** SQLAlchemy naming convention automatically prefixes `ck_%(table_name)s_` when `type_="check"`. Lines 308–309 (`if is_pg:` branch) pass the already-prefixed names `"ck_conversations_valid_max_bot_turns"` and `"ck_conversations_valid_routing_mode"`, whereas the SQLite `else:` branch correctly passes `"valid_max_bot_turns"` and `"valid_routing_mode"`.
- **Suggested Fix:** Change lines 308–309 to pass `"valid_max_bot_turns"` and `"valid_routing_mode"` (matching `upgrade()` and the SQLite branch), then verify `upgrade head -> downgrade 0003 -> upgrade head` on PostgreSQL 16.

### `BUG-M4-02` — Room SSE `message_start` emits `user_message_id == message_id`, corrupting live PWA room messages
- **Severity:** **S2** (every live multi-bot room reply in PWA merges into the user's bubble and duplicates the user message until manual reload)
- **Owner:** **Backend Engineer**
- **File:Line:** `backend/app/services/rooms.py:976` (and confirm `ActiveRoomRun` carries `user_message_id=user_msg.id` from line 1138)
- **Steps to Reproduce:**
  1. Open any group room in the PWA (`/rooms/:id`).
  2. Send `@"Backend Engineer" please check`.
  3. Observe the chat transcript while the bot streams and immediately after completion (before reloading the page).
- **Expected:** `message_start.user_message_id` equals the persisted user message's UUID (distinct from `message_id`). The PWA replaces `tempUserId` with the real user message UUID and renders the bot's reply in a separate assistant bubble attributed to `Backend Engineer`.
- **Actual:** Live SSE probe output:
  ```
  message_start message_id     = f8f7560a-522f-4935-a646-20b8ae00fd11
  message_start user_message_id= f8f7560a-522f-4935-a646-20b8ae00fd11
  COLLISION? True
  ```
  In `frontend/src/features/rooms/RoomsPage.tsx:369-374`, `applySseEvent` renames the optimistic user message (`tempUserId`) to `d.user_message_id` (= `assistant_msg_id`), then `next.findIndex((m) => m.id === d.message_id)` finds that renamed user bubble, appending every streamed bot token directly inside the user's purple bubble (`@"Backend Engineer" please checkBE_ROOM_REPLY`). After query refetch, a duplicate user bubble appears. Visual proof captured in `/tmp/anybot-m4-screenshots/03b-room-reply.png`.
  *(Note: Flutter `rooms_controller.dart:128` does not consume `user_message_id`, so Flutter was not visibly affected.)*
- **Suggested Fix:** Store `user_message_id: uuid.UUID` on `ActiveRoomRun` (set to `user_msg.id` in `start_room_message_stream`) and pass `user_message_id=run.user_message_id` to `ActiveStream(...)` at `rooms.py:976`. Add an assertion in `test_m4_rooms.py` and `test_m4_live.py` that `message_start.user_message_id != message_start.message_id`.

---

## Non-Blocking Observations

- **`OBS-M4-01` (Backend formatting):** `ruff format --check .` reports 8 unformatted files (`0004_m4_multibot.py`, `app/api/v1/rooms.py`, `app/services/bots.py`, `app/services/chat.py`, `app/services/delegation.py`, `app/services/rooms.py`, `tests/test_m4_delegation.py`, `tests/test_m4_rooms.py`). Run `ruff format` during the fix PR.
- **`OBS-M4-02` (PWA mobile UX):** On `375×812` mobile viewport (`06-mobile-room.png`), the room composer placeholder `"Message E2E Squad Room… (type @ to mention a bot)"` wraps onto two lines and the bottom line is clipped vertically inside the single-row `textarea`. Consider shortening the mobile placeholder or setting `text-overflow: ellipsis` / `whitespace-nowrap`.
- **`OBS-M4-03` (PWA empty stopped bubble):** In `05-room-settings.png` and `06-mobile-room.png`, when a bot turn is stopped before emitting any tokens, the amber `Stopped` badge displays nicely in the header, but the message bubble body is an empty bordered pill. Rendering subtle italic text (e.g., `Generation stopped.`) improves polish.
- **`OBS-M4-04` (PWA bundle size warning):** Vite reports `dist/assets/index-DMXcX-P2.js` is `882.10 kB` (> 500 kB chunk warning). Consider route-level code splitting in a future milestone.
- **`OBS-M4-05` (Android APK signing):** Signed with Android Debug fallback cert (`CN=Android Debug`, v2 scheme) per `architecture.md` §15.4 #16, with `usesCleartextTraffic="true"` + `network_security_config.xml` per §15.4 #14, `allowBackup="false"`, and `ACTION_SEND`/`ACTION_SEND_MULTIPLE`. Configure a release keystore in CI when publishing externally.

---

## Android APK Artifact Verification

- **Path:** `clients/anybot_app/build/app/outputs/flutter-apk/app-release.apk`
- **Size:** `64,820,268 bytes` (`64.8 MB`)
- **SHA-256:** `52c9ea45f39401ecf370861511cf86abd84c8a35462610c6d69501fe1e435ca5`
- **Package / Version:** `com.anybot.anybot_app` `versionName=1.0.0` (`versionCode=1`), `minSdk=24`, `targetSdk=36`, label `AnyBot`
- **Signer:** `CN=Android Debug` (`SHA-256: e3e2e944cd13a9316c4d1f533cc1f82c7b9b4ecc42cbea7d4eb7dbbb666e7b71`, `apksigner verify` valid)
- **Permissions:** `INTERNET`, `ACCESS_NETWORK_STATE`, `DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION`
- **Manifest flags:** `usesCleartextTraffic=true` (`0xffffffff`) + `network_security_config.xml` (self-hosted LAN HTTP per §15.4 #14)

---

## QA Artifacts Added on `qa/m4-test-suite`

- `docs/qa-report-m4.md` — this report
- `qa/docker-compose.m4.yml` — isolated M4 QA Compose override
- `qa/mock_llm/m4_server.py` — system-prompt-aware multi-bot streaming mock LLM server
- `qa/api/test_m4_live.py` — 9-test live Postgres 16 + Redis + Nginx M4 API suite
- `qa/e2e/m4_e2e.mjs` — 7-check Playwright desktop + mobile M4 E2E suite
- `clients/anybot_app/test/qa_m4_live_api_test.dart` — 6-test cookie-less Flutter M4 live-API suite

No application source files (`backend/app/`, `frontend/src/`, `clients/anybot_app/lib/`, `deploy/`) were modified.
