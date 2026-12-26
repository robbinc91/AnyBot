# AnyBot — Milestone 1 QA Verification Report

- **Date:** 2026-12-25 (UTC-4, America/Havana)
- **Tested commit:** `main` at `4b1a080` (includes `T1-DEVOPS-1`, `T1-BE-1`, `T1-BE-2`, `T1-FE-1`, `T1-BE-FIX-1`)
- **QA branch:** `qa/m1-test-suite` (local only; not pushed)
- **Environment:** Docker 26.1.5 / Compose 2.26.1 (`pgvector/pgvector:pg16`, `redis:7-alpine`, `anybot-backend:local`, `anybot-nginx:local`), Node 24.24.0, Python 3.12.16 / 3.13.5, Google Chrome 157.0.8103.78 + `playwright-core`

## Executive Verdict: **FAIL**

Per `docs/test-plan-m1.md` §9.2, Milestone 1 **FAILS** release gate due to **1 open S1 Blocker (`BUG-001`)**:
- `alembic upgrade head` crashes on a fresh PostgreSQL 16 database during `CREATE TABLE bots`, preventing Docker Compose clean startup (`backend` crash-loops `unhealthy`; `nginx` never starts).

All other layers passed after applying a temporary read-only bind-mount migration workaround strictly inside the QA test container (zero repo application code modified) to complete full verification in one pass. Additionally, 3 S3 (Major) and 2 S4 (Minor) defects were identified.

---

## Test Execution Summary

| Layer | Suite | Passed | Failed | Skipped | Notes |
| :--- | :--- | ---: | ---: | ---: | :--- |
| **Baseline (Backend)** | `backend/tests/` (`pytest`) + `ruff` | 35 | 0 | 0 | `ruff check .` clean (runs on SQLite + fakeredis) |
| **Baseline (Frontend)** | `typecheck`, `lint`, `vitest`, `vite build` | 17 | 0 | 0 | After `npm ci` refreshed stale `node_modules`; 1 chunk >500 kB warning |
| **Layer 1 (Docker Compose Smoke)** | Clean `compose up -d --build` + Nginx/security checks | Partial | **1 (S1)** | 0 | Clean start blocked by `BUG-001`. With temporary QA DB init workaround: all 4 containers healthy, non-root (`10001`/`101`), `/data/` 404, `client_max_body_size 28m`, `X-Accel-Buffering: no`, zero secrets in logs |
| **Layer 2 (Live API Integration & Security)** | `qa/api/test_m1_live.py` (against Nginx + FastAPI + Postgres 16 + Redis 7 + `mock-llm`) | 11 | 0 | 0 | Plus 12 additional edge-case probes (caught `BUG-002`; confirmed all 5 provider types stream, SSE unbuffered spread `0.901s` across 6 slow tokens, path traversal sanitized, extracted text sent to LLM) |
| **Layer 3 (Playwright E2E + PWA)** | `qa/e2e/m1_e2e.mjs` (Desktop `1440x900` + Mobile `375x812`) | 14 | 0 | 0 | Manifest, icons, active SW with zero `/api/` cache entries, theme persistence, setup, providers + Test Connection, bots, streaming Markdown + code copy, upload, Stop + reload persistence, seeded tool-call card, offline banner + reconnect, mobile drawer, zero console/page/5xx errors |

---

## Acceptance Criteria Verification Matrix (M1)

| AC / NFR | Status | Evidence |
| :--- | :--- | :--- |
| **AC-1.1** First-run admin setup | **PASS** | `test_02`, `E2E-AUTH-01`: Setup creates admin + default bot; second setup rejected; public registration disabled by default |
| **AC-1.2** Login, access/refresh tokens | **PASS** | `test_03`: Email/username CITEXT login, `httpOnly; SameSite=Lax; Path=/api/v1/auth` cookie, refresh rotation, family reuse revocation, JSON body fallback, logout revocation |
| **AC-1.3** Password hashing | **PASS** | `test_02`: Verified `$argon2id$` hash in Postgres; zero plaintext passwords in API or container logs |
| **AC-1.4** Admin user mgmt & `must_change_password` | **PASS** | `test_04`: Bare array `GET /admin/users`, create/disable/re-enable/reset-password, `403 {"code":"password_change_required"}` until `/auth/change-password`, registration toggle |
| **AC-1.5** Strict cross-user isolation | **PASS** | `test_10`, EDGE-7: User B gets `404` on User A's bots, conversations, messages, personal providers, files (including seeded tool file), stop, stream reconnect, and cross-attach |
| **AC-2.1** 5 provider types | **PASS** | `test_06`, EDGE-3: `openai`, `anthropic`, `xai`, `ollama`, `openai-compatible` all CRUD + Test Connection + live SSE stream |
| **AC-2.2** Key encryption & masking | **PASS** | `test_06`, `E2E-PROV-01`: `api_key_ciphertext` encrypted in Postgres; masked hint returned; raw key never in API, DOM, or logs |
| **AC-2.3** Test Connection | **PASS** | `test_06`, `E2E-PROV-01`: Success + 401 bad-key + unreachable error messages verified |
| **AC-2.4** Model switching / per-conversation override | **PASS** | `test_08`: Per-conversation `model_id_override` & `provider_id_override` preserve history |
| **AC-3.1** Custom bot CRUD & duplicate | **PASS** | `test_07`, `E2E-BOT-01` (see `BUG-003` for default bot `avatar_icon`) |
| **AC-3.2** Default bot auto-created | **PASS** | `test_02`, `test_04` (see `BUG-003`) |
| **AC-3.3** Bot delete semantics (§13.2) | **PASS** | `test_07`: Omitted `?conversations=` defaults to `archive`; `delete` removes threads; invalid value returns `422`; default bot deletable and not auto-recreated; archived threads readable |
| **AC-4.1** Conversation CRUD/rename/search/delete | **PASS** | `test_08`, `E2E-CHAT-01` (see `BUG-006` minor header title refresh) |
| **AC-4.2** SSE streaming + Stop cancellation | **PASS** | `test_08`, EDGE-4, `E2E-CHAT-02`: `X-Accel-Buffering: no`, incremental 6-token spread `0.901s` through Nginx, Stop persists partial `status="stopped"` across reload |
| **AC-4.3** Markdown, tables, fenced code + Copy | **PASS** | `E2E-CHAT-01`: Heading, list, table, inline code, highlighted Python block, Copy button confirmed (`✓ Copied`) |
| **AC-4.4** Tool-call cards (§13.1 seeded) | **PASS** | `test_08`, `E2E-TOOL-01`: QA-seeded `tool_calls` JSONB returned intact and rendered as collapsible card showing arguments/status/output |
| **AC-4.5** Persistence across restart & refetch | **PASS** | `test_11`: History and files persist across `docker compose restart backend postgres redis` |
| **AC-5.1** File uploads & 25 MB limit | **PASS** | `test_09`, `E2E-FILE-01`: TXT/MD/CSV/JSON/PY/PDF/PNG accepted; exact `26,214,400` B returns `201`; `26,214,401` B returns FastAPI JSON `413`; spoofed ELF/MZ/HTML/SVG return `415`; `FileOut` omits `storage_path` |
| **AC-5.2** Extraction & vision gating (§13.5) | **PASS** | `test_09`, EDGE-5c: TXT/PDF text extracted and verified in mock LLM payload; vision model receives image; non-vision model omits image and emits non-fatal notice |
| **AC-5.3** Tool-generated file download (§13.1 seeded) | **PASS** | `test_09`, `test_10`: QA-seeded `source='tool'`/`kind='generated'` downloadable by owner (`200`), blocked for User B (`404`) |
| **AC-5.4** User-isolated storage & downloads | **PASS** | `test_09`, `test_10`, EDGE-5a/b: Path traversal sanitized (`passwd.txt`), `nosniff` header set, cross-user access `404` |
| **AC-6.1** PWA manifest, icons & SW | **PASS** | `PWA-01`, `PWA-02`: Valid manifest, all 5 icons + SVG return `200`, SW active, zero `/api/` entries in CacheStorage |
| **AC-6.2** Responsive mobile & desktop | **PASS** | `E2E-RESP-01`, `E2E-RESP-02`: Zero horizontal overflow at `1440x900` and `375x812`; mobile drawer works (see `BUG-004`) |
| **AC-6.3** Light/dark theme persistence | **PASS** | `E2E-THEME-01`: Toggle updates DOM/colors and persists across reload |
| **AC-6.4** Offline banner & reconnect | **PASS** | `E2E-OFFLINE-01`: Banner appears when offline and clears on reconnect with messages intact |
| **NFR-DEP-1** Clean Docker Compose start + migrations | **FAIL** | **Blocked by `BUG-001` (S1)** |
| **NFR-SEC (Rate limit)** 10 req/min/IP + `X-Real-IP` | **PARTIAL** | `test_05` passed for valid payloads & spoofed `X-Real-IP`; **bypassed on `422` validation errors (`BUG-002`)** |
| **NFR-SEC (SSRF)** Link-local blocked; RFC1918 gated | **PASS** | `test_06`, EDGE-11: `169.254.169.254`, `[::ffff:169.254.169.254]`, `[fe80::1]`, `metadata.google.internal`, decimal `2852039166`, hex `0xa9fea9fe`, octal `0251.0376.0251.0376`, `0.0.0.0`, `file://`, embedded creds all blocked; chat-time re-check blocks revoked user local providers |

---

## Bug Reports

### BUG-001 — `alembic upgrade head` crashes on fresh PostgreSQL 16 (`CREATE TABLE bots`)
- **Severity:** **S1 — Blocker**
- **Owner:** Backend Engineer
- **Affected:** NFR-DEP-1, SMK-DEP-02, SMK-DEP-03, AC-3.1
- **Location:** `backend/alembic/versions/0001_m1_initial_schema.py` lines 205–207 (and `backend/app/db/models.py` lines 216–218)
- **Steps to Reproduce:**
  1. Copy `.env.example` to `.env` and fill generated `POSTGRES_PASSWORD`, `JWT_SECRET`, and standard base64 `MASTER_ENCRYPTION_KEY`.
  2. Run `docker compose up -d --build`.
- **Expected:** Alembic applies revision `0001_m1_initial_schema` cleanly against PostgreSQL 16 and `backend` becomes healthy.
- **Actual:** `backend` fails on startup and crash-loops `unhealthy`; `nginx` never starts. SQLAlchemy's `sa.text()` parses `:false` inside the JSON string literal as named bind parameters, emitting `NULL`:
  ```text
  sqlalchemy.exc.DataError: (sqlalchemy.dialects.postgresql.asyncpg.DataError) invalid input syntax for type json
  [SQL: ...
    enabled_tools JSONB DEFAULT '{"memory"NULL,"shell"NULL,"web_search"NULL,"mcp_server_ids":[]}' NOT NULL,
  ...]
  ```
- **Why missed earlier:** `backend/tests/test_migrations.py` executes live DDL only on SQLite (which does not validate JSON syntax in `DEFAULT` clauses) and only renders offline SQL (`sql=True`) for PostgreSQL.
- **Recommended Fix:** Add spaces after colons (`'{"memory": false, "shell": false, "web_search": false, "mcp_server_ids": []}'`), escape them (`\:`), or use `sa.literal_column`. Add a real PostgreSQL migration smoke test to CI.

### BUG-002 — Auth rate limiting bypassed by requests failing Pydantic validation (`422`)
- **Severity:** **S3 — Major**
- **Owner:** Backend Engineer
- **Affected:** Architecture §13.4, API-AUTH-34
- **Location:** `backend/app/api/v1/auth.py` (`/login`, `/register`, `/setup`)
- **Steps to Reproduce:**
  1. Flush Redis rate-limit keys.
  2. Send 15 consecutive `POST /api/v1/auth/login` requests with `{"bad": 1}` (or `POST /api/v1/auth/register` with an invalid email like `bad@x.local`).
- **Expected:** Requests 11–15 return `429 Too Many Requests` with `Retry-After`.
- **Actual:** All 15 requests return `422 Unprocessable Entity` (`429_seen: False`), because `enforce_auth_rate_limit` runs inside the route handler after FastAPI validates the request body.
- **Recommended Fix:** Move `enforce_auth_rate_limit` into a FastAPI dependency (`Depends(...)`) executed prior to body parsing/validation (or middleware on those paths).

### BUG-003 — Default bot `avatar_icon = "sparkles"` renders as overflowing literal text
- **Severity:** **S3 — Major**
- **Owner:** Backend Engineer / Frontend Engineer
- **Affected:** AC-3.1, AC-3.2
- **Steps to Reproduce:**
  1. Complete first-run setup (creates default bot `AnyBot` with `avatar_icon = "sparkles"`).
  2. View Sidebar bot selector, `/bots`, and any chat message sent by `AnyBot`.
- **Expected:** A sparkle icon (or emoji) fits neatly inside the avatar circle/square and dropdown.
- **Actual:** The literal word `"sparkles"` renders in the dropdown (`sparkles AnyBot`) and overflows the rounded avatar badge on `/bots` and every chat message bubble.
- **Evidence:** Postgres `SELECT avatar_icon FROM bots;` returned `sparkles`; observed in screenshots `03-providers-desktop.png`, `04-bots-desktop.png`, `06-chat-upload-desktop.png`, `09-chat-mobile.png`.
- **Recommended Fix:** Seed an emoji (e.g. `✨`) for the default bot in the backend, or map Lucide slug names (`"sparkles"` → `<Sparkles />`) in the frontend avatar renderer.

### BUG-004 — Mobile composer placeholder text clips vertically at `375x812`
- **Severity:** **S4 — Minor**
- **Owner:** Frontend Engineer
- **Affected:** AC-6.2
- **Steps to Reproduce:** Open a conversation at `375x812` viewport with an empty composer.
- **Expected:** Placeholder text fits cleanly without clipping.
- **Actual:** `"Message AnyBot... (Shift+Enter for new line)"` wraps to a second line and `"new line)"` is vertically clipped inside the textarea.
- **Evidence:** Screenshot `09-chat-mobile.png`.
- **Recommended Fix:** Use a shorter placeholder on narrow viewports (e.g. `"Message AnyBot..."`).

### BUG-005 — Sidebar bot selector does not indicate active conversation stays bound to original bot
- **Severity:** **S3 — Major**
- **Owner:** Frontend Engineer
- **Affected:** AC-3.1, AC-4.1 UX
- **Location:** `frontend/src/components/layout/Sidebar.tsx` lines 35, 54, 144–160
- **Steps to Reproduce:**
  1. Click `+ New chat` while `AnyBot` (no provider configured) is selected.
  2. Change the sidebar `<select>` dropdown to `E2E Helper Bot` (provider configured).
  3. Send a message in the open chat pane.
- **Expected:** Either the empty new conversation switches to `E2E Helper Bot`, or the UI clearly shows the dropdown only applies to the next `+ New chat` while the header shows the active conversation's bot (`AnyBot`).
- **Actual:** Sidebar dropdown displays `E2E Helper Bot`, while messages are silently sent to `AnyBot` and fail with `"No LLM provider is configured."`.
- **Evidence:** Screenshot `06-chat-upload-desktop.png`.

### BUG-006 — Chat header stays `"New conversation"` after auto-titling until reload
- **Severity:** **S4 — Minor**
- **Owner:** Frontend Engineer
- **Affected:** AC-4.1
- **Steps to Reproduce:** Start a new chat and send the first message.
- **Expected:** Top header updates from `"New conversation"` to match the auto-generated title in the sidebar.
- **Actual:** Sidebar updates immediately to `[markdown] show me formatting`, while the chat header remains `"New conversation"` until page reload.
- **Evidence:** Screenshots `05-chat-markdown-desktop.png` vs `07-chat-toolcard-desktop.png`.

---

## Non-Blocking Observations

1. **OBS-1 (Frontend bundle size):** Vite warns `dist/assets/index-BnQd5v4w.js` is `755.37 kB` (>500 kB); consider code-splitting.
2. **OBS-2 (Nginx header inheritance):** `location /api/` and `location = /manifest.webmanifest` define local `add_header` rules, which suppress server-level `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `X-Frame-Options` on those responses. (FastAPI itself still sends `nosniff` on `/api/v1/files/{id}/content`.)
3. **OBS-3 (Constraint naming):** `bots` table check constraint has double prefix `ck_bots_ck_bots_valid_execution_policy`.
4. **OBS-4 (Stale local `.env`):** Pre-existing gitignored `.env` had `AUTH_RATE_LIMIT_WINDOW_SECONDS=300` vs `.env.example`'s `60`. QA left it untouched and tested with a clean copy of `.env.example`.
5. **OBS-5 (Stale `frontend/node_modules`):** Shared tree had outdated `frontend/node_modules` missing `react-router-dom`, `lucide-react`, and `rehype-highlight` until `npm ci` was run.

---

## QA Suite Deliverables

- `qa/mock_llm/server.py` — Multi-provider mock LLM HTTP/SSE/NDJSON server (OpenAI, Anthropic, xAI, Ollama, OpenAI-compatible + `/_qa/requests` inspection)
- `qa/api/test_m1_live.py` — Automated live API integration, isolation, contract & security pytest suite
- `qa/e2e/m1_e2e.mjs` & `qa/e2e/package.json` — Playwright E2E + PWA verification suite
- `docs/qa-report-m1.md` — This report

---

## Re-Verification Addendum (on `main` @ `a43e2f2`)

- **Date:** 2026-12-26 (UTC-4, America/Havana)
- **Tested commit:** `main` at `a43e2f2` (includes `T1-BE-FIX-2` `85b1638`, `T1-FE-FIX-1` `d150148`, and `qa/m1-test-suite` `e74dc2c`)
- **QA branch:** `qa/m1-reverify` (local only; not pushed)
- **Environment:** fresh Docker Compose project `anybot` (old `anybot_pgdata`/`uploads`/`workspaces` volumes removed first), temporary gitignored `.env` generated from `.env.example` with fresh random secrets, `HTTP_PORT=18080`, `AUTH_RATE_LIMIT_ATTEMPTS=10`, `AUTH_RATE_LIMIT_WINDOW_SECONDS=60`. `mock-llm` (`qa/mock_llm/server.py`) run as a container on the `anybot_anybot` network. No bind mounts or migration workarounds.

### Updated Verdict: **PASS**

The S1 blocker `BUG-001` is fixed: `docker compose up -d --build` on fresh volumes ran `alembic upgrade head` to `0001_m1_initial_schema (head)` with no errors, and all 4 containers reached `healthy` with 0 restarts. `BUG-002` through `BUG-006` are fixed and covered by new automated regression assertions. No new defects found.

### Bug Fix Verification

| Bug | Severity | Status | Evidence |
| :--- | :--- | :--- | :--- |
| **BUG-001** `alembic upgrade head` crash on fresh PG 16 | S1 | **VERIFIED FIXED** | Clean `compose up -d --build` from empty volumes: backend log `Running upgrade  -> 0001_m1_initial_schema`; `alembic current` = `0001_m1_initial_schema (head)`; `bots.enabled_tools` default is valid JSON `'{"shell": false, "memory": false, "web_search": false, "mcp_server_ids": []}'::jsonb`; all 9 tables created; postgres/redis/backend/nginx all `healthy`, `RestartCount=0`; backend mounts are named volumes only |
| **BUG-002** Rate limit bypassed by `422` bodies | S3 | **VERIFIED FIXED** | After Redis `FLUSHDB`, 15 malformed requests each: `/auth/login` `{"bad":1}`, `/auth/register` invalid email, `/auth/setup` `{"bad":1}` → requests 1–10 `422`, requests 11–15 `429` with `Retry-After: 60`. Malformed JSON `{not json` on login: same pattern. Valid-shape wrong password: 1–10 `401`, 11–12 `429`. Automated as `test_12` (3 params) + `test_13` |
| **BUG-003** `"sparkles"` avatar rendered as literal text | S3 | **VERIFIED FIXED** | `REG-BUG-003`: zero text nodes/options matching `/sparkles/i` on `/bots` + sidebar, AnyBot chat message (QA-seeded assistant reply), and mobile drawer; AnyBot avatar `data-avatar-kind="icon"` with Lucide `<svg class="lucide lucide-sparkles …">`, empty text content, no overflow (40×40 on `/bots`, 32×32 in chat). Screenshots `11-reg-bug003-anybot-avatar.png` |
| **BUG-004** Mobile composer placeholder clipped | S4 | **VERIFIED FIXED** | `REG-BUG-004` at `375x812`: placeholder `"Message AnyBot…"`, `scrollHeight 40 == clientHeight 40`, text width `115px` ≤ available `237px`. Screenshot `14-reg-bug004-mobile-placeholder.png` |
| **BUG-005** Sidebar bot selector didn't switch active chat target | S3 | **VERIFIED FIXED** | `REG-BUG-005`: `+ New chat` with unconfigured AnyBot created draft bound to AnyBot; switching the sidebar `<select>` to E2E Helper Bot navigated to a new conversation bound to E2E Helper Bot (empty AnyBot draft cleaned up); sent message + streamed reply `"Hello from mock LLM! (echo: …)"` stored on E2E Helper Bot; no `"No LLM provider is configured."`. Screenshot `12-reg-bug005-bot-switch.png` |
| **BUG-006** Header stayed `"New conversation"` until reload | S4 | **VERIFIED FIXED** | `REG-BUG-006`: header `"New conversation"` → `"BUG-006 auto title check"` after the first message, matching DB title and sidebar, with a `window` marker proving no reload. Screenshot `13-reg-bug006-header-autotitle.png` |
| **OBS-3** Double-prefixed constraint name | Obs. | **VERIFIED FIXED** | `pg_constraint`: `ck_bots_valid_execution_policy` (all 7 check constraints use a single `ck_<table>_` prefix) |

### Updated Test Counts

| Layer | Suite | Passed | Failed | Skipped | Notes |
| :--- | :--- | ---: | ---: | ---: | :--- |
| **Baseline (Backend)** | `backend/tests/` pytest + `ruff check .` | 36 | 0 | 0 | ruff: All checks passed |
| **Baseline (Frontend)** | `npm test` (vitest) | 48 | 0 | 0 | 8 files |
| **Layer 1 (Clean Docker Compose)** | Fresh-volume `compose up -d --build`, migrations, health, smoke | All | 0 | 0 | 4/4 healthy; `/` 200; `/api/v1/health` `db: ok, redis: ok`; `/data/` 404; `client_max_body_size 28m`; non-root `10001`/`101`; security headers on `/`; 0 secrets in container logs |
| **Layer 2 (Live API)** | `qa/api/test_m1_live.py` | 15 | 0 | 0 | Original 11 + 4 new BUG-002 regression tests (`test_12` ×3, `test_13`); standalone BUG-002 probe script also PASS |
| **Layer 3 (Playwright E2E + PWA)** | `qa/e2e/m1_e2e.mjs` | 18 | 0 | 0 | Original 14 + 4 new regression checks (`REG-BUG-003/004/005/006`); zero console/page/5xx errors |

### Notes

- `qa/api/test_m1_live.py` has 7 pre-existing ruff findings (identical on `main`; the backend ruff config only ignores `tests/**`). Not a product defect; left unchanged.
- Non-blocking observations OBS-1 (bundle size), OBS-2 (Nginx header inheritance on `/api/`), OBS-4 (stale local `.env` had `AUTH_RATE_LIMIT_WINDOW_SECONDS=300`) remain as previously recorded; OBS-4's original `.env` was preserved and restored after testing.
- Teardown: `docker compose down -v`, `mock-llm` container removed, temporary `.env` replaced by the original.
