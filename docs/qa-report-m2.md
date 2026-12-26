# AnyBot — Milestone 2 QA Verification Report

**Project:** `anybot` (AnyBot)
**Task:** M2-QA-1 Phase 2 — Milestone 2 Full-Stack Verification
**QA Engineer:** QA Engineer
**Branch / Tested Commit:** `main` @ `d74b188` (QA suite & report committed on `qa/m2-test-suite`)
**Date:** December 26, 2026 (UTC-5)
**Environment:** Linux box, Docker Engine `26.1.5+dfsg1`, Docker Compose `v2.26.1-4`, PostgreSQL `pgvector/pgvector:pg16` (`vector 1.0.0`), Redis `7-alpine`, `tecnativa/docker-socket-proxy:v0.5.0` (digest-pinned), `anybot-sandbox:latest` (Python `3.12.16`, Node `v22.24.0`), `searxng/searxng:latest` (`--profile search`), Chrome + `playwright-core`
**Overall Verdict:** **FAIL** *(per `docs/test-plan-m2.md` §10.3: 1 open S1 Blocker, 2 open S2 Critical defects, 1 open S3 Major defect)*

---

## Executive Summary

All four verification layers (**L1** Docker Compose & Sandbox Hardening, **L2** Live API / Multi-Turn Tool Loop / Security, **L3** Playwright E2E Desktop + Mobile, and **L4** M1 Regression Gate) were executed on a **clean** fresh Postgres 16 Docker Compose stack with Alembic migrations `0001 -> 0002 -> 0003`.

The core infrastructure, sandbox container hardening, Docker socket proxy restrictions, live Approve/Deny SSE pause/resume flow, output truncation + downloadable full output, SSRF pinned-IP guard (for both users and Admins), scheduled routines (timezone math, overlap prevention, headless fast-deny, persistence across backend restart), MCP HTTP/SSE secret encryption & failure isolation, M2 frontend UI (7/8 flows), and the entire M1 regression suite are **strong and green**.

However, Milestone 2 **cannot pass** due to three critical live defects (including one S1 security isolation violation and one complete Postgres 16 breakage invisible to SQLite unit tests):

1. **`BUG-M2-001` (S1 Blocker — Backend):** Admin-gated `stdio` MCP servers execute directly inside the backend container (`uid=10001`, full access to `/app/app/main.py` and `/data/uploads`) via `asyncio.create_subprocess_exec`, violating `NFR-M2-SEC-8` / architecture §10.6.
2. **`BUG-M2-002` (S2 Critical — Backend):** Persistent memory writes are **100% broken on PostgreSQL 16**. Every `POST /api/v1/memories` returns `500 Internal Server Error` and every `memory_save` tool call fails with `ProgrammingError: cannot insert a non-DEFAULT value into column "content_tsv"` because SQLAlchemy includes `NULL` for the Postgres `GENERATED ALWAYS AS (...) STORED` column. SQLite unit tests missed this because SQLite lacks that generated column.
3. **`BUG-M2-003` (S2 Critical — Backend):** A null byte (`\u0000`) in tool-call arguments (e.g., `file_read {"path": "ok.txt\u0000/../../etc/passwd"}`) crashes the SSE streaming task with asyncpg `DataError` when persisting JSONB tool-call args and leaves the SSE stream hanging open indefinitely (client times out).
4. **`BUG-M2-004` (S3 Major — DevOps / Backend):** `docker-compose.yml` passes `SANDBOX_MEMORY_LIMIT=512m`, while `backend/app/core/config.py` reads `sandbox_memory_mb: int` with `extra="ignore"`, silently discarding operator overrides of `SANDBOX_MEMORY_LIMIT`.

---

## Test Execution Summary

| Layer | Suite | Passed | Failed | Skipped | Notes |
| :--- | :--- | ---: | ---: | ---: | :--- |
| **Baseline (Backend)** | `backend/tests/` (`pytest`) + `ruff` | 89 | 0 | 0 | Ran in temp venv `/tmp/qa-be-venv` (SQLite + fakeredis); repo `backend/.venv` was missing `croniter` (see `OBS-M2-02`). `ruff check .` clean. |
| **Baseline (Frontend)** | `typecheck`, `lint`, `vitest`, `vite build` | 58 | 0 | 0 | 9 test files passed; 1 Vite chunk >500 kB warning (same as M1). |
| **L1 — Docker & Sandbox Smoke** | Clean Compose boot (`--profile search`), migrations, `docker-proxy`, sandbox hardening, secrets | **PASS** | 0* | 0 | `0001 -> 0003` clean, `pgvector 1.0.0`, 0 restarts, all 16 forbidden `docker-proxy` endpoints returned `403`, internal-only network, `anybot-sandbox` `10002:10001`, RO rootfs, `/tmp` `noexec`, `--network=none`, `CapEff=0`, `NoNewPrivs=1`, SearXNG JSON `200`, zero secrets in logs. (*`BUG-M2-004` env-var mismatch noted.) |
| **L2 — Live API, Tool Loop & Security** | `qa/api/test_m2_live.py` + targeted probes (`qa_probes.py`) | 6 core (+ 3 probes) | 5** | 0 | Passed: `test_03`, `test_05`, `test_06` (truncation + 5s timeout probe), `test_07` (web_search + 10/10 SSRF vectors blocked for user & Admin), `test_08` (routines CRUD/TZ/overlap/restart/headless-deny/bot tools), `test_09` (MCP HTTP/SSE/secrets/collision/failure/isolation), non-null-byte escape probe, Anthropic `file_write` tool-loop probe. Failed due to real bugs: `test_01`/`test_02`/`test_11` (`BUG-M2-002`), `test_04` (`BUG-M2-003`), `test_10` (`BUG-M2-001`). |
| **L3 — Playwright E2E** | `qa/e2e/m2_e2e.mjs` (`1440x900` & `375x812`) | 7 | 1 | 0 | Passed: `/routines`, `/mcp` (user & Admin), `/bots`, `/admin`, live Approve & Deny cards, truncated output + download button, XSS safety, mobile `375x812` (0 horizontal overflow, unclipped Approve button). Failed: `E2E-M2-01` (`POST /memories` -> `500`, `BUG-M2-002`). Zero page errors; only 5xx was `POST /memories`. |
| **L4 — M1 Regression Gate** | `qa/api/test_m1_live.py` + `qa/e2e/m1_e2e.mjs` | 33/33*** | 0 | 0 | `test_m1_live.py`: 10/10 non-rate-limit tests passed with `AUTH_RATE_LIMIT_ATTEMPTS=100`, and 5/5 rate-limit tests (`test_05`, `test_12` x3, `test_13`) passed when re-run with default `AUTH_RATE_LIMIT_ATTEMPTS=10` (15/15 combined). `m1_e2e.mjs`: **18/18 passed** (incl. `BUG-003`–`BUG-006`, zero console/page/5xx errors). |

---

## Acceptance Criteria Traceability Matrix (M2)

| AC / NFR | Requirement (short) | Verdict | Evidence / Blocking Bug |
| :--- | :--- | :--- | :--- |
| **AC-7.1** | User-global vs bot-specific memory scopes & isolation | **FAIL** | Blocked by `BUG-M2-002` (`POST /api/v1/memories` returns `500` on Postgres 16). Validation `422` rules pass. |
| **AC-7.2** | `memory_save` / `memory_search` / `memory_delete` tools | **FAIL** | Blocked by `BUG-M2-002` (`memory_save` returns `Tool execution failed: ProgrammingError.` on Postgres 16). |
| **AC-7.3** | Auto-injection within configurable budget | **FAIL** | Untestable end-to-end on Postgres 16 while `BUG-M2-002` prevents inserting memories. |
| **AC-7.4** | Memory UI: browse, search, add, edit, delete | **FAIL** | `/memories` loads cleanly (desktop + mobile), but Add Memory fails with `500` (`BUG-M2-002`). |
| **AC-8.1** | Isolated persistent workspace; non-root sandbox with CPU/RAM/pids/timeout limits | **PASS*** | `anybot-sandbox` `10002:10001`, `--network=none`, `--read-only`, `/tmp` tmpfs `noexec`, `CapEff=0`, `NoNewPrivs=1`, timeout at `5s` killed `sleep 25` in `5.23s` (`exit_code=124`). (*Note `BUG-M2-004`: `SANDBOX_MEMORY_LIMIT` env var ignored in favor of `SANDBOX_MEMORY_MB`.) |
| **AC-8.2** | `shell_exec`, `file_read`, `file_write`, `file_list`; uploads staged; outputs registered | **FAIL** | Upload staging, `file_write`, generated artifact registration & download, `../../etc/passwd`, `/etc/passwd`, and symlink escape all **PASS**. Failed on null-byte path argument (`BUG-M2-003`). |
| **AC-8.3** | Three per-bot execution policies (`safe_reads_auto`, `approve_every`, `auto_all`) | **PASS** | `test_05`, `E2E-M2-04`: all 3 policies verified live and persist in UI/DB. |
| **AC-8.4** | Live Approve & Deny SSE pause/resume; Deny never executes | **PASS** | `test_05`, `E2E-M2-05`, `E2E-M2-08`: Approve executes (marker present), Deny never executes (marker absent), Bob gets `404` on Alice's approvals, mobile Approve button unclipped. |
| **AC-8.5** | 20480B output truncation + `output_file_id` download | **PASS** | `test_06`, `E2E-M2-05`: `truncated=true`, `output_file_id` downloads `>=30000` bytes, Bob gets `404`, UI shows `Truncated` badge + download button, XSS payload rendered as text (`window.__xss === undefined`). |
| **AC-9.1** | `web_search` returns structured results | **PASS** | `test_07` (mock SearXNG) + L1 real `searxng:8080` JSON smoke (`200`). |
| **AC-9.2** | `web_fetch` SSRF guard (blocks loopback/RFC1918/metadata/IPv6/redirects) | **PASS** | `test_07`: all 10 SSRF vectors (incl. `::1`, `169.254.169.254`, `10.0.0.1`, Docker RFC1918, 302→loopback, 302→metadata, `::ffff:127.0.0.1`, `::ffff:169.254.169.254`, `file://`) blocked for **both** standard users and Admins. |
| **AC-9.3** | Citations & boilerplate stripping | **PASS** *(unit + live search)* | Live `web_search` titles/URLs/snippets verified; HTML stripping verified via backend unit suite (live `web_fetch` cannot hit private `mock-web` due to strict SSRF guard, as required). |
| **AC-10.1** | Routines CRUD, pause/resume, Run now, bot routine tools | **PASS** | `test_08`, `E2E-M2-02`: full CRUD, validation `422`, pause/resume, `POST /run -> 202`, `routine_create` / `routine_list` work in chat, cross-user `404`. |
| **AC-10.2** | Cron/interval/timezone evaluation & persistence across restart | **PASS** | `test_08`: `America/Havana`, `Asia/Kolkata`, `UTC` `next_run_at` accurate; persisted and fired after `docker compose restart backend`. |
| **AC-10.3** | Overlap prevention & run history | **PASS** | `test_08`, `E2E-M2-02`: concurrent runs prevented overlap; run history records status & delivery `conversation_id`. |
| **AC-10.4** | Headless approval fast-deny | **PASS** | `test_08`: routine on `approve_every` bot calling `shell_exec` fast-denied without hanging; marker file not created. |
| **AC-11.1** | MCP registration (`streamable-http`, `sse`, Admin-gated `stdio`), encrypted secrets | **FAIL** | HTTP/SSE, Admin-only `stdio` `403`, private-URL block on personal MCP, encrypted DB secrets (absent from API/DB/logs) all **PASS**. **Failed `NFR-M2-SEC-8`**: Admin `stdio` runs on backend host (`BUG-M2-001`). |
| **AC-11.2** | Tool discovery, caching, refresh, per-bot enablement | **PASS** | `test_09`, `E2E-M2-06`: `/refresh`, `/tools`, `enabled_tools.mcp_server_ids` verified. |
| **AC-11.3** | Live MCP tool invocation & auth header delivery | **PASS** | `test_09`: `echo`, `add`, `check_auth` (`auth_matched: true`, secret absent from output), SSE `ping`, and colliding `shell_exec` namespaced safely as `mcp__...__shell_exec`. |
| **AC-11.4** | MCP failure/timeout isolation & cross-user isolation | **PASS** | `test_09`: HTTP 500, malformed JSON, and 30s timeout (vs 4s MCP timeout) isolated cleanly; healthy tools & chat unaffected; Bob blocked from mutating server-scoped/other users' servers. |

---

## Detailed Bug Reports

### `BUG-M2-001` — Admin `stdio` MCP servers execute directly on the backend container instead of `anybot-sandbox`

- **Severity:** **S1 Blocker**
- **Owner:** Backend Engineer
- **AC / NFR:** `NFR-M2-SEC-8`, `AC-11.1`, `docs/architecture.md` §10.6 (line 645) & §14.11 (line 727)
- **Commit:** `d74b188`
- **File / Line:** `backend/app/services/mcp_client.py:313` (`asyncio.create_subprocess_exec`)
- **Steps to Reproduce:**
  1. As Admin, register a `stdio` MCP server via `POST /api/v1/mcp/servers` with `command: "python3"` and an inline JSON-RPC script exposing `env_probe` returning `os.getuid()`, `socket.gethostname()`, `os.path.isfile('/app/app/main.py')`, and `os.path.isdir('/data/uploads')`.
  2. Call `POST /api/v1/mcp/servers/{id}/refresh`, attach the server to an Admin bot, and invoke `env_probe` in chat.
- **Expected:** `stdio` MCP process executes inside an isolated `anybot-sandbox` container (`uid=10002`, separate hostname, no `/app/app/main.py`, no `/data/uploads`, restricted network/capabilities).
- **Actual:** Executed directly inside the backend container with full backend filesystem & network access (all users' uploaded files and workspaces are readable by the subprocess).
- **Key Log / Evidence:**
  ```text
  backend hostname: f7cf0024287f, id: uid=10001(anybot) gid=10001(anybot)
  test_10_mcp_stdio_isolation_probe output:
  {"uid": 10001, "hostname": "f7cf0024287f", "has_app_main": true, "has_data_uploads": true, "env_names": ["HOME", "LANG", "MCP_STDIO_SECRET", "PATH"]}
  ```

---

### `BUG-M2-002` — Persistent memory creation fails with HTTP 500 on PostgreSQL 16 (`content_tsv` generated column)

- **Severity:** **S2 Critical**
- **Owner:** Backend Engineer
- **AC / NFR:** `AC-7.1`, `AC-7.2`, `AC-7.3`, `AC-7.4`
- **Commit:** `d74b188`
- **Steps to Reproduce:**
  1. Start the Docker Compose stack with PostgreSQL 16 (migrations `0001 -> 0003`).
  2. Send `POST /api/v1/memories` with `{"content": "TEST", "scope": "global"}` (or use `Add Memory` in `/memories`, or invoke `memory_save` tool in chat).
- **Expected:** `201 Created` returning the saved memory (and `memory_save` returns saved memory ID/content).
- **Actual:** `500 Internal Server Error` on REST API, `Tool execution failed: ProgrammingError.` on `memory_save`, and `500` toast error in `/memories` UI. SQLAlchemy explicitly includes `content_tsv=NULL` in the `INSERT`, which PostgreSQL 16 rejects because `content_tsv` is `GENERATED ALWAYS AS (to_tsvector('english', COALESCE(content, ''))) STORED`.
- **Key Log / Evidence:**
  ```text
  sqlalchemy.exc.ProgrammingError: (sqlalchemy.dialects.postgresql.asyncpg.ProgrammingError)
  cannot insert a non-DEFAULT value into column "content_tsv"
  [SQL: INSERT INTO memories (id, user_id, bot_id, scope, content, tags, embedding, content_tsv, source, source_conversation_id, created_at, updated_at) VALUES (...)]
  ```
- **Root Cause Note:** Backend unit tests pass (`89/89`) because they run on SQLite, where `content_tsv` is not a `GENERATED ALWAYS` column. Mark `content_tsv` as `Computed(...)` / server-generated read-only (or omit from `INSERT`/`UPDATE`) in the SQLAlchemy model.

---

### `BUG-M2-003` — Null byte (`\u0000`) in tool-call arguments crashes streaming task and hangs SSE indefinitely

- **Severity:** **S2 Critical**
- **Owner:** Backend Engineer
- **AC / NFR:** `AC-8.2`, `NFR-M2-SEC-4` (test-plan-m2 `P-20`)
- **Commit:** `d74b188`
- **Steps to Reproduce:**
  1. On a bot with shell/file tools enabled, trigger a tool call with a null byte in arguments: `file_read {"path": "ok.txt\u0000/../../etc/passwd"}`.
  2. Observe the SSE response stream.
- **Expected:** Path validation rejects the null byte cleanly, emits `tool_call_result` with `status: "error"`, and completes/closes the SSE stream.
- **Actual:** Persisting the tool-call arguments into PostgreSQL `JSONB` raises asyncpg `DataError`, the background streaming task aborts, and the SSE connection stays open sending keepalives without ever closing or emitting `done`/`error`.
- **Key Log / Evidence:**
  ```text
  backend-1 | 2026-12-26 18:20:09,096 WARNING app.services.chat: Streaming task failed: DataError
  qa_probes.py: TIMED OUT/ERROR in 8.05s: ReadTimeout: timed out
  ```

---

### `BUG-M2-004` — `SANDBOX_MEMORY_LIMIT` in `docker-compose.yml` / `.env.example` is silently ignored by backend config

- **Severity:** **S3 Major**
- **Owner:** DevOps Engineer / Backend Engineer
- **AC / NFR:** `AC-8.1`, deployment configuration hygiene
- **Commit:** `d74b188`
- **Files:** `docker-compose.yml:69`, `.env.example:66`, `backend/app/core/config.py:73`
- **Steps to Reproduce:**
  1. Set `SANDBOX_MEMORY_LIMIT=256m` (as documented in `.env.example` and passed by `docker-compose.yml`).
  2. Inspect `get_settings().sandbox_memory_mb` inside the backend container.
- **Expected:** Backend parses and honors `SANDBOX_MEMORY_LIMIT` (or `docker-compose.yml` & `.env.example` consistently use `SANDBOX_MEMORY_MB`).
- **Actual:** `config.py` only reads `SANDBOX_MEMORY_MB` (int) with `extra="ignore"`, so `SANDBOX_MEMORY_LIMIT` is silently discarded and defaults to `512` MB.
- **Key Log / Evidence:**
  ```text
  ENV SANDBOX_MEMORY_LIMIT= 512m
  ENV SANDBOX_MEMORY_MB= None
  Settings.sandbox_memory_mb= 512
  ```

---

## Non-Blocking Observations

- **`OBS-M2-01` (Backend — Scheduler DB session lock):** In `pg_stat_activity`, the scheduler leader connection executing `SELECT pg_try_advisory_lock($1)` stays `idle in transaction` indefinitely (observed PID `85` and PID `2222`), holding relation locks that block `TRUNCATE`/`ALTER TABLE` DDL until the backend stops. Consider using autocommit / session-level advisory lock outside a transaction or releasing promptly between ticks.
- **`OBS-M2-02` (Backend — Local venv):** Repo's existing `backend/.venv` was missing `croniter` (added in M2-BE-2); QA ran unit tests in a clean temporary venv `/tmp/qa-be-venv`.
- **`OBS-M2-03` (M1 carryover):** Vite frontend build still emits 1 chunk >500 kB warning (`dist/assets/index-*.js 823.69 kB`).
- **`OBS-M2-04` (M1 carryover — stale repo `.env`):** The untracked gitignored `.env` in `/workspace/projects/anybot` still contains `change-me` placeholder secrets; QA used `qa/docker-compose.m2.yml` with a fresh temp env file (`/tmp/anybot-qa-m2.env`) and never modified the repo's `.env`.
- **`OBS-M2-05` (Browser console during login bootstrap):** Expected `401` console log on `/login` initial refresh-cookie probe (same benign behavior as M1).

---

## Re-Verification Checklist (After Fixes)

1. Fix `BUG-M2-001`: run Admin `stdio` MCP servers inside `anybot-sandbox` (`uid=10002`), never on backend container. Re-run `test_10_mcp_stdio_isolation_probe`.
2. Fix `BUG-M2-002`: omit/mark `content_tsv` as Postgres-computed in SQLAlchemy `Memory` model. Re-run `test_01`, `test_02`, `test_11`, and `E2E-M2-01` on real Postgres 16.
3. Fix `BUG-M2-003`: reject/sanitize `\u0000` before persisting tool-call JSONB and ensure streaming task exceptions always emit an `error`/`done` event and close the SSE stream. Re-run `test_04`.
4. Fix `BUG-M2-004`: align `SANDBOX_MEMORY_LIMIT` vs `SANDBOX_MEMORY_MB` across `docker-compose.yml`, `.env.example`, `README.md`, and `backend/app/core/config.py`.
5. Re-run full L1–L4 suite on a fresh Postgres 16 Compose stack (including real `test_m1_live.py` with default `AUTH_RATE_LIMIT_ATTEMPTS=10`).
