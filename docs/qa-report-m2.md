# AnyBot — Milestone 2 QA Verification Report

**Project:** `anybot` (AnyBot)
**Task:** M2-QA-1 Re-Verification — Milestone 2 Full-Stack Verification (after blocker fixes)
**QA Engineer:** QA Engineer
**Branch / Tested Commit:** `main` @ `7173b20` (fixes `4be66de` + `7173b20`; QA suite updates & report committed on `qa/m2-reverify`)
**Previous Baseline Report:** `main` @ `d74b188` (`qa/m2-test-suite` @ `23716c2`) — **FAIL** (4 blockers open)
**Date:** December 26, 2026 (UTC-5)
**Environment:** Linux box, Docker Engine `26.1.5+dfsg1`, Docker Compose `v2.26.1-4`, PostgreSQL `pgvector/pgvector:pg16` (`vector 1.0.0`), Redis `7-alpine`, `tecnativa/docker-socket-proxy:v0.5.0` (digest-pinned), `anybot-sandbox:latest` (Python `3.12.16`, Node `v22.24.0`), `searxng/searxng:latest` (`--profile search`), Chrome + `playwright-core`
**Overall Verdict:** **PASS** *(0 open S1/S2/S3 defects; all 4 blockers `BUG-M2-001`–`BUG-M2-004` and `OBS-M2-01` verified fixed on a clean Postgres 16 stack; L1–L4 100% green)*

---

## Executive Summary (Re-Verification @ `7173b20`)

All four verification layers (**L1** Clean Postgres 16 Docker Compose & Hardening, **L2** Live API / Tool Loop / Security, **L3** Playwright E2E Desktop + Mobile, and **L4** M1 Regression Gate) plus Baseline unit/static checks were re-run from scratch against `main` @ `7173b20` (containing `4be66de` for `BUG-M2-004` and `7173b20` for `BUG-M2-001`–`003` + `OBS-M2-01`).

Every blocker and observation targeted by the fix commits is **verified FIXED live on PostgreSQL 16**:

1. **`BUG-M2-001` (S1 — FIXED):** Admin-gated `stdio` MCP servers execute inside ephemeral hardened `anybot-sandbox:latest` containers (`uid=10002:10001`, `NetworkMode=none`, `ReadonlyRootfs=True`, `CapDrop=["ALL"]`, `SecurityOpt=["no-new-privileges:true"]`, distinct hostname from backend, `has_app_main=false`, `has_data_uploads=false`, zero backend secret env vars leaked, zero stray containers left behind).
2. **`BUG-M2-002` (S2 — FIXED):** Persistent memory writes, updates, deletes, and Postgres FTS `content_tsv` queries all succeed on PostgreSQL 16 (`POST /api/v1/memories -> 201`, `memory_save`/`memory_search`/`memory_delete`, auto-injection budget cap, Anthropic tool loop, and UI Add/Search/Edit/Delete CRUD in `/memories`).
3. **`BUG-M2-003` (S2 — FIXED):** Null-byte tool-call argument (`file_read {"path": "ok.txt\u0000/../../etc/passwd"}`) is rejected/sanitized cleanly with zero `DataError`/traceback in backend logs and cleanly completes/closes the SSE stream with all 5 tool results returned.
4. **`BUG-M2-004` (S3 — FIXED):** `SANDBOX_MEMORY_MB` is standardized across `docker-compose.yml`, `.env.example`, `README.md`, and `docs/architecture.md`; overriding `SANDBOX_MEMORY_MB=256` via Compose env-file renders `SANDBOX_MEMORY_MB: "256"` and `get_settings().sandbox_memory_mb == 256` inside the live backend container.
5. **`OBS-M2-01` (FIXED):** In `pg_stat_activity` + `pg_locks`, the scheduler `SELECT pg_try_advisory_lock($1)` connection holds `granted=t` in state `idle` (NOT `idle in transaction`), both immediately after boot (PID `86`) and after full L2 execution (PID `356`), `advisory_lock_idle_in_transaction_count=0`.

Zero new application defects were found. All test Docker containers, networks, and QA volumes were torn down cleanly (`docker ps -a` empty).

---

## Re-Verification Test Execution Summary (`7173b20`)

| Layer | Suite | Passed | Failed | Skipped | Notes |
| :--- | :--- | ---: | ---: | ---: | :--- |
| **Baseline (Backend)** | `backend/tests/` (`pytest -q`) + `ruff check .` | **98** | 0 | 0 | Clean temp venv `/tmp/qa-be-venv` (Python 3.12.16, includes `croniter==8.0.1`); +9 regression tests from `test_m2_qa_fixes.py`. `ruff check .`: `All checks passed!` |
| **Baseline (Frontend)** | `typecheck`, `lint`, `vitest`, `vite build` | **58** | 0 | 0 | 9 test files passed (3.37s); `tsc -b`, `eslint .`, and `vite build` all clean (1 chunk >500 kB warning, same as M1). |
| **L1 — Docker & Sandbox Smoke** | Clean Compose boot (`--profile search`), migrations, `docker-proxy`, sandbox hardening, `BUG-M2-004`, `OBS-M2-01`, secrets | **PASS** | 0 | 0 | `0001 -> 0002 -> 0003`, `pgvector 1.0.0`, 0 restarts across all 9 services, `docker-proxy` blocked 15/16 forbidden endpoints with `403` (`/containers/*/exec` allowed per design `EXEC: "1"`), `anybot-sandbox` `10002:10001` RO rootfs `/tmp` `noexec` `CapEff=0` `NoNewPrivs=1`, SearXNG JSON `200`, 0 secrets in logs, `SANDBOX_MEMORY_MB=256` honored, advisory lock `idle`. |
| **L2 — Live API, Tool Loop & Security** | `qa/api/test_m2_live.py` (`test_01`–`test_11`) | **11** | 0 | 0 | First pass: 9/11 (`test_06` and `test_10` failed only on brittle QA test assertions, see below). After updating those 2 QA assertions: `test_04`, `test_06`, `test_10` re-run **3/3 passed** (**11/11** total). Zero `DataError`/`ProgrammingError`/tracebacks in backend logs. |
| **L3 — Playwright E2E** | `qa/e2e/m2_e2e.mjs` (`1440x900` & `375x812`) | **8** | 0 | 0 | `E2E-M2-01` extended to verify full **Add / Search / Edit / Delete** CRUD on `/memories` — **8/8 passed**. 0 page errors, 0 server 5xx, 0 mobile horizontal overflow. (3 expected initial `401` console logs from `/auth/refresh` on `/login`.) |
| **L4 — M1 Regression Gate** | `qa/api/test_m1_live.py` + `qa/e2e/m1_e2e.mjs` | **33** | 0 | 0 | `test_m1_live.py`: **15/15 passed** in one run with default `AUTH_RATE_LIMIT_ATTEMPTS=10` (10.99s). `m1_e2e.mjs`: **18/18 passed** (0 console/page/5xx errors, incl. `BUG-003`–`BUG-006`). |

### QA Suite Adjustments Made on `qa/m2-reverify` (No App Source Modified)

- **`qa/api/test_m2_live.py` — `test_06_output_truncation_20480_and_timeout`:** `backend/app/schemas/auth.py:162` validates `sandbox_timeout_seconds` with `ge=5, le=600`, so the original `3` correctly returned `422`. Updated test to assert `3 -> 422` and `5 -> 200`, verifying live timeout kill at 5s.
- **`qa/api/test_m2_live.py` — `test_10_mcp_stdio_isolation_probe`:** Original raw substring assertion failed on triple-escaped JSON inside `TOOL_RESULTS` (`\\\"has_app_main\\\": false`). Updated to parse nested JSON and explicitly assert `uid == 10002`, `hostname != backend_hostname`, `has_app_main is False`, `has_data_uploads is False`, `MCP_STDIO_SECRET` present, and zero backend secret env vars (`JWT_SECRET`, `MASTER_ENCRYPTION_KEY`, `DATABASE_URL`, `POSTGRES_PASSWORD`, `REDIS_URL`).
- **`qa/e2e/m2_e2e.mjs` — `E2E-M2-01`:** Extended from Add-only to full **Add, Search (Postgres FTS), Edit, and Delete** CRUD lifecycle on `/memories`.

---

## Acceptance Criteria Traceability Matrix (M2 — Re-Verified @ `7173b20`)

| AC / NFR | Requirement (short) | Verdict | Evidence |
| :--- | :--- | :--- | :--- |
| **AC-7.1** | User-global vs bot-specific memory scopes & isolation | **PASS** | `test_01` passed live on Postgres 16: `POST /api/v1/memories -> 201`, validation `422`, global vs bot scoping, cross-user isolation. (`BUG-M2-002` verified fixed.) |
| **AC-7.2** | `memory_save` / `memory_search` / `memory_delete` tools | **PASS** | `test_02` + `test_11` passed: `memory_save`, Postgres FTS `content_tsv` search, and `memory_delete` work across both OpenAI-compat and Anthropic adapters. |
| **AC-7.3** | Auto-injection within configurable budget | **PASS** | `test_02` passed live on Postgres 16 with budget enforcement verified. |
| **AC-7.4** | Memory UI: browse, search, add, edit, delete | **PASS** | `E2E-M2-01` passed full Add -> FTS Search -> Edit -> Delete CRUD on `/memories` with 0 page errors and 0 5xx. |
| **AC-8.1** | Isolated persistent workspace; non-root sandbox with CPU/RAM/pids/timeout limits | **PASS** | L1 hardening (`10002:10001`, `--network=none`, `--read-only`, `/tmp` `noexec`, `CapEff=0`, `NoNewPrivs=1`), `test_06` timeout at 5s (`3 -> 422`), and `BUG-M2-004` (`SANDBOX_MEMORY_MB=256` honored live). |
| **AC-8.2** | `shell_exec`, `file_read`, `file_write`, `file_list`; uploads staged; outputs registered | **PASS** | `test_03` & `test_04` passed: upload staging, artifact registration/download, traversal/symlink escapes blocked, and `\u0000` path arg rejected cleanly without SSE hang (`BUG-M2-003` fixed). |
| **AC-8.3** | Three per-bot execution policies (`safe_reads_auto`, `approve_every`, `auto_all`) | **PASS** | `test_05`, `E2E-M2-04`: all 3 policies verified live and persist in UI/DB. |
| **AC-8.4** | Live Approve & Deny SSE pause/resume; Deny never executes | **PASS** | `test_05`, `E2E-M2-05`, `E2E-M2-08`: Approve executes (marker present), Deny never executes (marker absent), Bob gets `404` on Alice's approvals, mobile Approve button unclipped. |
| **AC-8.5** | 20480B output truncation + `output_file_id` download | **PASS** | `test_06`, `E2E-M2-05`: `truncated=true`, `output_file_id` downloads `>=30000` bytes, Bob gets `404`, UI shows `Truncated` badge + download button, XSS safe. |
| **AC-9.1** | `web_search` returns structured results | **PASS** | `test_07` (mock SearXNG) + L1 real `searxng:8080` JSON smoke (`200`). |
| **AC-9.2** | `web_fetch` SSRF guard (blocks loopback/RFC1918/metadata/IPv6/redirects) | **PASS** | `test_07`: all 10 SSRF vectors blocked for both standard users and Admins. |
| **AC-9.3** | Citations & boilerplate stripping | **PASS** *(unit + live search)* | Live `web_search` titles/URLs/snippets verified; HTML stripping verified via backend unit suite. |
| **AC-10.1** | Routines CRUD, pause/resume, Run now, bot routine tools | **PASS** | `test_08`, `E2E-M2-02`: full CRUD, validation `422`, pause/resume, `POST /run -> 202`, `routine_create`/`routine_list`, cross-user `404`. |
| **AC-10.2** | Cron/interval/timezone evaluation & persistence across restart | **PASS** | `test_08`: `America/Havana`, `Asia/Kolkata`, `UTC` accurate; persisted and fired after restart. |
| **AC-10.3** | Overlap prevention & run history | **PASS** | `test_08`, `E2E-M2-02`: overlap prevented; run history records status & delivery `conversation_id`. |
| **AC-10.4** | Headless approval fast-deny | **PASS** | `test_08`: routine on `approve_every` bot calling `shell_exec` fast-denied without hanging; marker absent. |
| **AC-11.1** | MCP registration (`streamable-http`, `sse`, Admin-gated `stdio`), encrypted secrets | **PASS** | `test_09`, `test_10`, `E2E-M2-03`, `E2E-M2-06`: HTTP/SSE, Admin-only `stdio` `403`, private-URL block on personal MCP, encrypted secrets, and **`NFR-M2-SEC-8` PASS** (`BUG-M2-001` fixed). |
| **AC-11.2** | Tool discovery, caching, refresh, per-bot enablement | **PASS** | `test_09`, `E2E-M2-06`: `/refresh`, `/tools`, `enabled_tools.mcp_server_ids` verified. |
| **AC-11.3** | Live MCP tool invocation & auth header delivery | **PASS** | `test_09`: `echo`, `add`, `check_auth` (`auth_matched: true`, secret absent), SSE `ping`, colliding `shell_exec` namespaced safely. |
| **AC-11.4** | MCP failure/timeout isolation & cross-user isolation | **PASS** | `test_09`: HTTP 500, malformed JSON, and 30s timeout isolated cleanly; cross-user mutation blocked. |

---

## Defect Verification Status

### `BUG-M2-001` — **FIXED** (was S1 Blocker — `NFR-M2-SEC-8`)
- **Fix Commit:** `7173b20` (`backend/app/services/mcp_client.py`)
- **Re-Verification Evidence (`test_10_mcp_stdio_isolation_probe` + code config inspection):**
  - Backend hostname: `4d6e53142147`
  - Stdio MCP probe result: `uid: 10002`, `hostname: "d2ea8caf3545"` (distinct container), `has_app_main: false`, `has_data_uploads: false`
  - `env_names`: `["GIT_CONFIG_NOSYSTEM", "GPG_KEY", "HOME", "HOSTNAME", "LANG", "MCP_STDIO_SECRET", "PATH", "PIP_DISABLE_PIP_VERSION_CHECK", "PIP_NO_CACHE_DIR", "PYTHONDONTWRITEBYTECODE", "PYTHONUNBUFFERED", "PYTHON_SHA256", "PYTHON_VERSION", "TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "npm_config_cache", "npm_config_update_notifier"]` — zero backend secrets leaked.
  - Hardening options in `mcp_client.py`: `User: "10002:10001"`, `NetworkMode: "none"`, `ReadonlyRootfs: True`, `CapDrop: ["ALL"]`, `SecurityOpt: ["no-new-privileges:true"]`, `Tmpfs: {"/tmp": ...}`.
  - Ephemeral cleanup: `sudo -n docker ps -a --filter "ancestor=anybot-sandbox:latest"` returned 0 containers.

### `BUG-M2-002` — **FIXED** (was S2 Critical — Postgres `content_tsv`)
- **Fix Commit:** `7173b20` (`backend/app/db/models.py`)
- **Re-Verification Evidence:** `test_01`, `test_02`, `test_11`, and extended `E2E-M2-01` (Add/Search/Edit/Delete on `/memories`) all passed live on PostgreSQL 16. Zero `ProgrammingError` or `cannot insert a non-DEFAULT` lines in backend logs.

### `BUG-M2-003` — **FIXED** (was S2 Critical — `\u0000` JSONB crash + SSE hang)
- **Fix Commit:** `7173b20` (`backend/app/services/chat.py`, `backend/app/services/approvals.py`, `backend/app/services/tools.py`)
- **Re-Verification Evidence:** `test_04_sandbox_path_and_symlink_escape_rejected` (including `e3: file_read {"path": "ok.txt\u0000/../../etc/passwd"}`) passed cleanly with all 5 tool results returned and SSE closed within timeout. Zero `DataError` or `Traceback` lines in backend logs.

### `BUG-M2-004` — **FIXED** (was S3 Major — `SANDBOX_MEMORY_MB` config mismatch)
- **Fix Commit:** `4be66de` (`docker-compose.yml`, `.env.example`, `README.md`, `docs/architecture.md`)
- **Re-Verification Evidence:**
  - Base `docker-compose.yml` with clean env-file override `SANDBOX_MEMORY_MB=256` rendered `SANDBOX_MEMORY_MB: "256"`.
  - Inside live backend container with `SANDBOX_MEMORY_MB=256`: `get_settings().sandbox_memory_mb == 256`.

### `OBS-M2-01` — **FIXED** (Scheduler advisory lock `idle in transaction`)
- **Fix Commit:** `7173b20` (`backend/app/services/routines.py`)
- **Re-Verification Evidence:**
  - Post-boot `pg_stat_activity` + `pg_locks`: `pid 86 | state=idle | query=SELECT pg_try_advisory_lock($1) | locktype=advisory | granted=t` (`advisory_lock_idle_in_transaction_count=0`).
  - Post-L2 `pg_stat_activity` + `pg_locks`: `pid 356 | state=idle | query=SELECT pg_try_advisory_lock($1) | locktype=advisory | granted=t`.

---

## Remaining Non-Blocking Observations

- **`OBS-M2-02` (Backend — Local venv):** Repo's existing `backend/.venv` is still missing `croniter`; QA used a clean temporary venv `/tmp/qa-be-venv`.
- **`OBS-M2-03` (M1 carryover):** Vite frontend build still emits 1 chunk >500 kB warning (`dist/assets/index-gTI297xk.js 823.69 kB`).
- **`OBS-M2-04` (M1 carryover — stale untracked `.env`):** The pre-existing untracked gitignored `.env` in `/workspace/projects/anybot` still contains `change-me` placeholders and the legacy `SANDBOX_MEMORY_LIMIT` key (ignored by `docker-compose.yml`). QA left it untouched and used `/tmp/anybot-qa-m2.env`.
- **`OBS-M2-05` (Browser console during login bootstrap):** Expected `401` console log on `/login` initial refresh-cookie probe (benign M1 behavior).
- **Note on `docker-proxy` check:** `EXEC: "1"` is intentionally enabled in `docker-compose.yml` (lines 105–114) to allow sandbox `/containers/*/exec` and `/exec/*`. All 15 other checked forbidden endpoints (`images`, `volumes`, `networks`, `build`, `secrets`, `configs`, `swarm`, `services`, `nodes`, `tasks`, `events`, `info`) returned `403 Forbidden`.

---

## Environment Cleanup Confirmation

- `anybot-qa-m2` Compose stack torn down with `down -v --remove-orphans`.
- Temporary `/tmp/anybot-qa-m2.env` and `/tmp/anybot-m2-reverify-screenshots` removed.
- `sudo -n docker ps -a`: empty (0 containers, 0 stray `anybot-sandbox` containers).
- `sudo -n docker network ls | grep anybot`: empty.
- No `anybot-qa-*` or `anybot_qa_workspaces` volumes remaining. (Pre-existing `anybot-devops_pgdata`, `anybot-devops_uploads`, `anybot_workspaces` were left untouched.)
