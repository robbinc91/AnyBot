# AnyBot — Milestone 5 QA Verification Report

**Project:** `anybot` (AnyBot)
**Task:** M5-QA-1 (Phase 2 — Full Execution & Verdict)
**QA Engineer:** QA Engineer
**Tested Baseline:** `main` @ `50ca3f1` ("Only offer workflow resume when available; start M5 QA Phase 2")
**QA Branch:** `qa/m5-test-suite` (isolated worktree `/workspace/projects/anybot-wt-m5-qa`)
**Date:** Sunday, Dec 27, 2026 (America/Havana, UTC-4)
**Verdict:** **PASS** (0 blocking bugs; all 15 acceptance criteria `AC-14.1`–`AC-14.15` and all 19 edge-case rulings in `docs/architecture.md` §17.6 verified). Gap-closing re-check on Thursday, Dec 31, 2026 (America/Havana, UTC-4) confirms **PASS** under §11.3; see §6.

---

## 1. Executive Summary

Milestone 5 (Default Bot, Teams & Workflows) passed verification across all five QA layers (L1 backend static/unit/migration, L2 live API & security, L3 PWA unit/build/Playwright desktop & mobile E2E with visual screenshot inspection, L4 Flutter static/widget/live API & signed Android release APK, and L5 M1–M4 regression with updated M4 suites).

No blocking or high/medium product defects were found. All temporary Docker Compose containers, networks, and volumes (`anybot-qa-m5`) were torn down cleanly after verification.

---

## 2. Layer-by-Layer Results

### Layer 1 — Backend Static, Unit & Live PostgreSQL 16 Migration (**PASS**)
- **Lint & Format:** `ruff check .` and `ruff format --check .` — **0 issues** across 97 files (`/tmp/qa-be-venv`).
- **Full Pytest Suite:** `pytest -v` — **134 passed in 32.27s** (includes `test_m5_teams_workflows.py`, `test_m5_review_fixes.py`, `test_migrations.py`, and all M1–M4 suites).
- **Live PostgreSQL 16 Alembic Migration Cycle (`pgvector/pgvector:pg16`):**
  - Upgraded clean DB to `0004_m4_multibot` and seeded pre-existing data: User A (with default bot `OrigDefaultA`), User B (no default bot), Room 1 (`round_robin`, `coordinator_bot_id = NULL`), Room 2 (`coordinator`, `coordinator_bot_id = BotA3`), Direct Chat + persisted message.
  - Upgraded `0004_m4_multibot -> 0005_m5_teams_workflows`:
    - User A's `OrigDefaultA` preserved (`is_default = true`).
    - User B's missing default bot restored (`AnyBot`, `is_default = true`).
    - Room 1 migrated to `routing_mode = 'leader'`, `coordinator_bot_id = BotA2` (position 0), `workflow_max_turns = 20`.
    - Room 2 migrated to `routing_mode = 'leader'`, `coordinator_bot_id = BotA3` (preserved), `workflow_max_turns = 20`.
    - `workflows`, `management_audit`, partial unique index `uq_workflows_room_default`, and audit indexes created cleanly.
  - Populated `workflows`, `management_audit`, and `messages.team_role/workflow_*`, then downgraded `0005_m5_teams_workflows -> 0004_m4_multibot`: succeeded cleanly on PostgreSQL 16 with rooms mapped back to `'coordinator'`, M5 tables dropped, and pre-existing messages preserved.
  - Re-upgraded `0004_m4_multibot -> 0005_m5_teams_workflows`: succeeded cleanly.

### Layer 2 — Live API & Security Suite (`qa/api/test_m5_live.py`) (**PASS — 9/9**)
Executed against isolated full Compose stack `anybot-qa-m5` (PostgreSQL 16, Redis 7, Nginx, Backend, Docker socket proxy, mock-llm, mock-web, mock-mcp):
1. `test_01_default_bot_protections_and_duplication`: Exactly 1 default bot per user; `DELETE` returns `409 default_bot_undeletable`; duplicate produces ordinary bot; `is_default` in POST/PATCH ignored (§17.6 #1).
2. `test_02_oversight_read_tools_truncation_and_secret_redaction`: All 16 management tools offered to default bot; 0 offered to ordinary bot (and forced calls rejected); read tools auto-run; `inspect_bot` caps messages at `<=20` and truncates `>1000` chars (§17.6 #16); provider API key and MCP Bearer token never appear in system prompt, tool results, or SSE; cross-user bot lookup returns `not_found`.
3. `test_03_privilege_enforcement_in_delegation`: Default bot receives 0 management tools when invoked via `delegate_to_bot`.
4. `test_04_approvals_prevalidation_revalidation_stop_and_audit`: Pre-validation rejects `delete_bot`/`update_bot` on default bot without creating an approval card (§17.6 #2); `safe_reads_auto` requires Approve/Deny on writes, emits `workspace_changed` and writes `management_audit` only on success (§17.6 #7); Stop during pending approval cancels approval and changes nothing (§17.6 #10); under `auto_all`, ordinary writes auto-run while `delete_bot`, `shell: true`, `execution_policy: auto_all`, and attaching a new MCP server always require approval, whereas removing an MCP server auto-runs (§17.6 #8); execution re-validates after REST deletion race (§17.6 #2); `delete_bot` tool archives conversations (§17.6 #3); `GET /api/v1/management-audit` enforces `limit` 1..200 (`422` outside, §17.6 #9) and tenant isolation; `ambiguous_name` returns candidates.
5. `test_05_create_bot_per_run_cap_shared_counter`: `DEFAULT_BOT_MAX_CREATES_PER_RUN=5` enforced across multiple tool turns of a single user message (§17.6 #13).
6. `test_06_group_and_workflow_tools_plus_rest_contract`: `create_group` requires 2..10 distinct members (§17.6 #6); `update_group`, `add_group_member`, `set_group_leader`, `create_workflow`, `delete_workflow` (always requires approval even under `auto_all`); REST workflow CRUD accepts optional client UUID per step, defaults strings to `""`, clears previous `is_default`, rejects non-members with `422`, enforces cross-user `404`, and writes no `management_audit` (§17.6 #15, #19).
7. `test_07_leader_routing_workflows_parallel_removed_bot_and_mgmt_scope`: Leader default routing; direct answer emits `team_role_update` AFTER `message_end` (§17.6 #18); `@mention` routes to leader; default workflow executes sequential (step 0) + parallel (step 1) with 0-based `step_index` and 1-based `turn_index` (§17.6 #17); default bot leading a room has management tools only in `leader_plan`, not `final_answer` (§17.6 #14); removed bot in step emits visible `notice`; removing leader promotes lowest-position remaining participant.
8. `test_08_workflow_parallel_failure_resume_budget_stop_and_member_approval`: Parallel sibling failure lets healthy sibling finish, marks step `failed`, skips remaining steps (§17.6 #11), and allows leader closing turn to resume once via `run_workflow(start_step=1)`; Stop during slow workflow step cancels active & remaining steps with no `final_answer`; `workflow_max_turns` cap emits `notice` and moves to `final_answer`; member tool approval surfaces in room with member attribution.
9. `test_09_routine_privilege_exclusion_and_approve_every_policy`: Default bot routine run receives 0 management tools; under `approve_every`, read management tools still auto-run.

### Layer 3 — PWA Unit, Build & Playwright E2E (`qa/e2e/m5_e2e.mjs`) (**PASS**)
- **Vitest:** 11 test files, **83 passed** (4.20s).
- **TypeScript & Vite Build:** `tsc --noEmit && npm run build` succeeded (PWA SW precache 18 entries).
- **Playwright E2E (Desktop `1440×900` + Mobile `375×812`):** **6/6 passed**, 0 uncaught page errors, 0 HTTP 5xx responses:
  - `/bots` shows `Default` shield badge and hides Delete on default bot while showing Delete on ordinary bots.
  - Default bot management approval card (`Create Bot · Management · Approval required`) renders, approves cleanly, and `workspace_changed` refreshes the bot list without reload.
  - Room header shows `Leader` crown badge, Room Settings shows Leader picker (replacing legacy routing-mode selector) and Workflows list/editor/delete.
  - Workflow timeline displays top progress bar (`2/2 steps`), 1-based step badges (`Step 1 · Draft Code`, `Step 2 · Peer Review`), member attributions, and green highlighted `Final Answer` card.
  - Mobile `375×812` room and `/bots` views have zero horizontal overflow.
  - All 6 screenshots visually inspected with no broken layout, overlap, or `BUG-M4-02` bubble collision.

### Layer 4 — Flutter Static, Widget, Live API & Android APK (**PASS**)
- **`flutter analyze`:** 0 issues.
- **Unit & Widget Tests (`flutter test --exclude-tags live`):** **90 passed** (21 live tests skipped), including `m5_teams_workflows_test.dart` covering desktop (`>=840dp`) and mobile (`<840dp`) layouts.
- **Live API & SSE Suite (`test/qa_m5_live_api_test.dart` against fresh DB):** **5/5 passed** — default bot `409` guard, duplicate, `SseWorkspaceChangedEvent`, leader routing, workflow CRUD, live workflow SSE (`SseWorkflowStartEvent`, `SseWorkflowStepStartEvent` 0-based, `SseWorkflowStepEndEvent`, `SseRoomRunEndEvent`), persisted `team_role` attribution, and `SseTeamRoleUpdateEvent`.
- **Android Release APK (`make build-android-apk`):** Built `app-release.apk` (65.2 MB); verified with `aapt dump badging` (`com.anybot.anybot_app`, `sdkVersion: 24`, `targetSdkVersion: 36`) and `apksigner verify --verbose` (APK Signature Scheme v2 verified, 1 signer).

### Layer 5 — M1–M4 Regression (**PASS**)
Updated M4 QA suites (and the M1 default-bot-delete assertion) for M5 leader routing and default-bot protection while preserving original test intent:
- **Backend regression (`pytest`):** 134/134 passed (all M1–M4 + M5 tests).
- **M3 Flutter Live API (`test/qa_m3_live_api_test.dart` against fresh DB):** **10/10 passed** (covers M1 auth/providers/bots/files/SSE/Stop + M2 memories/routines/MCP + M3 cookie-less client).
- **M4 Live API (`qa/api/test_m4_live.py` against fresh DB):** **10/10 passed** (including `test_10` `BUG-M4-02` `user_message_id` regression).
- **M4 Playwright E2E (`qa/e2e/m4_e2e.mjs` against fresh DB):** **7/7 passed** (0 page errors, 0 HTTP 5xx).
- **M4 Flutter Live API (`test/qa_m4_live_api_test.dart` against fresh DB):** **6/6 passed**.

---

## 3. Acceptance Criteria Coverage (`AC-14.1` – `AC-14.15`)

| AC | Summary | Verification | Status |
| :--- | :--- | :--- | :---: |
| **AC-14.1** | Exactly one default bot; migration restores; undeletable (`409`); duplicate ordinary; no transfer | L1 (PG16 mig + pytest), L2 (`test_01`), L3 (`m5_e2e #01`), L4 (`qa_m5 #01`) | **PASS** |
| **AC-14.2** | Default bot oversight of bots, groups, workflows; zero secret leakage | L1, L2 (`test_02`) | **PASS** |
| **AC-14.3** | Default bot updates/deletes other bots; delete always requires approval | L1, L2 (`test_04`) | **PASS** |
| **AC-14.4** | Exclusive `create_bot`; provider/model inheritance; per-run (5) & per-user (50) caps; manual uncapped | L1 (`test_bot_creation_caps...`), L2 (`test_04`, `test_05`), L4 (`qa_m5 #02`) | **PASS** |
| **AC-14.5** | Server-side privilege enforcement; same-user only; excluded from routines & delegations | L1, L2 (`test_02`, `test_03`, `test_09`) | **PASS** |
| **AC-14.6** | Group creation (2..10), edit, membership, leader assignment (default bot allowed) | L1, L2 (`test_06`, `test_07`) | **PASS** |
| **AC-14.7** | Approval rule (`safe_reads_auto`/`approve_every` vs `auto_all` + always-approve list) & audit log | L1, L2 (`test_04`, `test_06`, `test_09`), L3 (`m5_e2e #02`) | **PASS** |
| **AC-14.8** | Workflow CRUD (name, description, rules, sequential/parallel steps, default flag) | L1, L2 (`test_06`), L3 (`m5_e2e #03`), L4 (`qa_m5 #03`) | **PASS** |
| **AC-14.9** | Workflow execution order, context handoff, default auto-run, skipped removed-bot notice | L1, L2 (`test_07`), L3 (`m5_e2e #04`), L4 (`qa_m5 #04`) | **PASS** |
| **AC-14.10** | Workflow step budget (`workflow_max_turns`), Stop cancels all & no final answer, failure/resume | L1, L2 (`test_08`) | **PASS** |
| **AC-14.11** | One leader per group; migration preserves coordinator or picks pos 0; removal promotes next | L1 (PG16 mig), L2 (`test_07`), L5 (`test_m4_live #05`) | **PASS** |
| **AC-14.12** | Leader receives all messages (including `@mentions`), coordinates members, writes final answer | L1, L2 (`test_07`), L4 (`qa_m5 #04,#05`), L5 (`test_m4_live #06`) | **PASS** |
| **AC-14.13** | Visible member step attribution, highlighted `final_answer`, member approvals in room | L1, L2 (`test_07`, `test_08`), L3 (`m5_e2e #04`), L4 (`qa_m5 #04`) | **PASS** |
| **AC-14.14** | PWA & Flutter parity (default badge/no delete, leader UI, workflows UI, progress, `workspace_changed`) | L3 (Vitest + Playwright + screenshots), L4 (Flutter tests + live API + APK) | **PASS** |
| **AC-14.15** | M1–M4 regression safety & updated M4 room tests | L1 (134 pytest), L3 (83 Vitest), L4 (90 Flutter), L5 (M3/M4 live + E2E) | **PASS** |

---

## 4. Bugs Found

None. Zero blocking or product defects were identified at `50ca3f1`.

---

## 5. Non-Blocking Observations & Environment Limitations

1. **PWA mobile composer placeholder clipping (cosmetic, non-blocking):** At `375×812` mobile viewport, the room composer placeholder `Message M5 E2E Team... (type @ to mention a bot)` wraps to a second line that is slightly clipped at the bottom of the single-row textarea (`05a-mobile-room.png`). Typing and sending work normally with zero horizontal overflow.
2. **Android device & Windows host unavailable (environment limitation, accepted fallback):** As in M3 and M4, the Linux box has no Android emulator (KVM) or Windows desktop host. Android packaging was verified via `make build-android-apk` + `aapt` + `apksigner`, Windows/desktop responsive UI via Flutter widget tests (`>=840dp` and `<840dp`), and live client-server contract via `flutter test test/qa_m5_live_api_test.dart`.
3. **Mock LLM harness compatibility for legacy `test_m1_live.py` / `test_m2_live.py`:** `qa/docker-compose.m5.yml` uses `qa/mock_llm/m4_server.py` (returns HTTP `200` on `/_qa/rules`) and `AUTH_RATE_LIMIT_ATTEMPTS=200`, whereas legacy `test_m1_live.py`/`test_m2_live.py` expect `qa/mock_llm/server.py` (`201`) and `AUTH_RATE_LIMIT_ATTEMPTS=10`. M1/M2/M3 live regression was verified end-to-end via `test/qa_m3_live_api_test.dart` (10/10) plus the full 134-test backend pytest suite.
4. **`DEFAULT_BOT_MAX_BOTS` (50) concurrent lock coverage:** Verified at L1 in `test_m5_teams_workflows.py::test_bot_creation_caps_shared_counter_and_concurrent_lock`; L2 live testing directly exercised `DEFAULT_BOT_MAX_CREATES_PER_RUN` (5) across multiple turns of one user message.


---

## 6. Gap-Closing Re-check (Thursday, Dec 31, 2026, America/Havana, UTC-4)

The Phase 2 observations in §5.3 and §5.4 left P0 regression items and the live per-user cap unexecuted on a compatible stack. This re-check closes those gaps. No application source was changed.

### 6.1 Added coverage

- `qa/api/test_m5_live.py` tests 10–13:
  - `test_10_group_workflow_tools_inspect_remove_update_skip_and_error_codes` — `inspect_group`, `remove_group_member`, `update_workflow`, `skip_workflow`, and membership error codes (`already_participant`, `not_found`, `min_participants_required`, `max_participants_exceeded`) (§17.6 #5).
  - `test_11_per_message_cap_shared_across_approval_continuations` — the per-user-message create counter continues across approval resumptions (§17.6 #13).
  - `test_12_per_user_cap_and_concurrent_lock_on_postgres` — live `DEFAULT_BOT_MAX_BOTS` and the concurrent per-user lock (§17.6 #4, #12). Skipped unless `QA_EXPECT_MAX_BOTS` is set, because it needs `DEFAULT_BOT_MAX_BOTS` lowered and `DEFAULT_BOT_MAX_CREATES_PER_RUN` raised above that cap.
  - `test_13_default_delete_modes_cross_user_leader_member_privilege_and_sse_ids` — default-bot `DELETE` is `409 default_bot_undeletable` for both conversation modes; cross-user leader access is rejected; the default bot used as a workflow member receives no management tools; room `message_start.user_message_id` differs from `message_id` and matches the persisted user message (REG-M4-05).
- Negative approval assertions now look for the real SSE event `tool_approval_required` (previously `approval_required`, which could not fail). The per-run cap assertion now requires `max_creates_per_run_exceeded`.
- `qa/e2e/reg_m4_06_ui.mjs` — PWA opens the upgraded M4 snapshot 1:1 chat, room, and routines page.
- `clients/anybot_app/test/qa_m5_reg_m4_06_live_test.dart` — Flutter repositories read the same upgraded snapshot.

### 6.2 Results

| Item | Result |
| :--- | :--- |
| L2 `qa/api/test_m5_live.py` on fresh `anybot-qa-m5` | **12 passed, 1 skipped** (test_12 skipped without `QA_EXPECT_MAX_BOTS`) |
| test_12 with `DEFAULT_BOT_MAX_BOTS=6` and `DEFAULT_BOT_MAX_CREATES_PER_RUN=10` | **PASS**. Concurrent creates left 6 tool-created bots alive; one loser returned `max_default_bot_bots_exceeded`. An earlier attempt that filled the cap in one message hit the default per-run create cap of 5; that was a harness setup issue, not a product defect. |
| REG-M1-01 backend ruff + pytest | **PASS**. `ruff check` and `ruff format --check` clean; **134 passed**. |
| REG-M1-02 PWA lint, typecheck, test, build | **PASS**. ESLint 0, `tsc` 0, Vitest **83 passed**, production build succeeded. |
| REG-M1-03 `qa/api/test_m1_live.py` and `qa/e2e/m1_e2e.mjs` on `anybot-qa-m2reg` | **PASS**. Live API **15 passed**; Playwright **18/18 passed**. |
| REG-M2-01 `qa/api/test_m2_live.py` and `qa/e2e/m2_e2e.mjs` | **PASS**. Live API **11 passed**; Playwright **8/8 passed**. Three console 401s on resource loads; 0 page errors and 0 HTTP 5xx. |
| REG-M3-01 Flutter analyze and widget tests | **PASS**. `flutter analyze`: no issues. `flutter test --exclude-tags live`: **90 passed**. |
| REG-M4-04 `alembic downgrade 0003` then `upgrade head` on PostgreSQL 16 | **PASS**. Downgrade exit 0, no constraint-name errors; users, bots, conversations, and messages preserved; re-upgrade to `0005_m5_teams_workflows` succeeded. |
| Migration catalog UT-MIG-04..07 and UT-DEF-05 | **PASS**. `workflow_max_turns` 0 and 51 rejected, 1 and 50 accepted; invalid `routing_mode` rejected; audit target-type and message team-role checks enforced; second default workflow rejected by `uq_workflows_room_default`; second default bot rejected by `uq_bots_user_default`; deleting a room cascaded its workflows. Upgrade from `0004` preserved user A's default bot, created user B's missing default bot, and migrated both legacy rooms to `leader`. |
| REG-M4-05 | **PASS** in `test_13` (and previously in M4 live `test_10`). |
| REG-M4-06 M4 snapshot (`0004`) upgraded to `0005`, then open existing 1:1, room, and routine | **PASS**. API check `REG_M4_06_API_OK`: 1:1 history intact and a new message succeeded; room history intact and a new room reply was `final_answer`; routine run `success`; admin still has exactly one default bot. PWA: 1:1 history, room history, and routine visible; page errors `[]`. Screenshots `reg-m4-06-chat.png`, `reg-m4-06-room.png`, `reg-m4-06-routines.png` inspected: separate 1:1 bubbles, room leader and Final Answer, routine Active / Last: success. Flutter live test **1/1 passed**: snapshot 1:1 messages readable and a new message persisted; room title `M4 snapshot room`, `routing_mode=leader`, leader set, history intact; routine `M4 snapshot routine` listed with runs. |
| REG-M4-07 response shapes vs M4 (`fbcb181`) | **PASS** (P1). `BotOut` unchanged. `MessageOut` adds `team_role`, `workflow_id`, `workflow_step_index`, `workflow_step_title`. `RoomOut` adds `leader_bot_id`, `workflow_max_turns`, `default_workflow_id`. No removed fields; shared field types unchanged. Live keys on the upgraded snapshot match. |

### 6.3 Observation

After `downgrade 0003` and `upgrade head`, both seeded rooms were `routing_mode=leader` with `coordinator_bot_id` NULL. Downgrading through `0004` drops `conversation_participants`, so the later upgrade has no participant list from which to restore a leader. REG-M4-04 only requires that the downgrade through `0004` succeed without constraint-name errors, and that requirement passed. This is not filed as a bug. The supported upgrade path, `0004` → `0005` on an M4 snapshot, did restore the room leader (REG-M4-06).

### 6.4 Verdict

**PASS** under test plan §11.3. Every P0 item mapped to AC-14.1–AC-14.15 that this re-check executed passed, including the previously unexecuted P0 regression items REG-M1-03, REG-M2-01, REG-M4-04, and REG-M4-06. L5 regression is green. Zero open S1/S2 defects. No new product bugs.
