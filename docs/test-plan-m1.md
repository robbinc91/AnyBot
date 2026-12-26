# AnyBot — Milestone 1 Test Plan

**Project:** `anybot` (AnyBot)
**Task:** T1-QA-1 (Phase 1 — test plan; Phase 2 — execution & verdict)
**Owner:** QA Engineer
**Branch:** `qa/m1-test-plan-and-suite` (from `main` @ `f5b4807`)
**Sources:** [`docs/requirements.md`](requirements.md) (AC-1.1 – AC-6.4, §5 NFRs), [`docs/architecture.md`](architecture.md) (§4–§9, §11), [`docs/decisions.md`](decisions.md) (ADR-001 – ADR-008), [`docs/status.md`](status.md)
**Status:** Ready for Tech Lead review

---

## 1. Purpose & Scope

This plan defines how Milestone 1 (Core Platform & PWA MVP) is verified before it is declared done. It maps **every** M1 acceptance criterion (`AC-1.1` … `AC-6.4`, 25 criteria) and **every** Non-Functional Requirement to concrete, executable test cases across three layers:

| Layer | Tooling | Target |
| :--- | :--- | :--- |
| **L1 — API integration** | `pytest` + `pytest-asyncio` + `httpx` (ASGI transport) against real PostgreSQL 16 + Redis 7, with a mock LLM server | Backend contract `/api/v1`, DB state, isolation, encryption, SSE, files |
| **L2 — Frontend & E2E** | `Playwright` (Chromium, WebKit, mobile emulation) + Lighthouse (PWA category / installability audits) + manifest/service-worker checks; Vitest component tests where useful | PWA journeys, streaming UI, Markdown, themes, responsive layouts, reconnect, installability |
| **L3 — Docker Compose smoke** | `docker compose`, `curl`, `psql`, shell scripts | Clean start, healthchecks, migrations, persistence, proxy/SSE, secret hygiene |

**In scope:** auth & multi-user isolation, LLM providers (cloud + local), custom bots, SSE chat streaming, file uploads, PWA, Docker deployment, all NFRs.
**Out of scope (M2/M3):** memory (AC-7.x), sandbox/tool execution & approvals (AC-8.x), web search/fetch & SSRF (AC-9.x), routines (AC-10.x), MCP (AC-11.x), native clients (AC-12.x). Where an M1 criterion depends on M2 (AC-4.4 tool-call cards, AC-5.3 tool-generated files), M1 verifies **schema/UI readiness** (see §4.4, §4.5 and §10).

### 1.1 Test case ID convention

`<LAYER>-<AREA>-<nn>`

- Layer: `API` (pytest), `E2E` (Playwright), `PWA` (Lighthouse/manifest/SW), `SMK` (Docker smoke), `SEC` (security checks that may span layers).
- Area: `AUTH`, `ISO`, `PROV`, `BOT`, `CHAT`, `FILE`, `UI`, `NFR`, `DEP`.
- Priority: **P0** = blocking for M1 release; **P1** = should pass, non-blocking if a documented workaround exists; **P2** = informational / nice-to-have.

---

## 2. Test Environment

### 2.1 Components

| Component | Version / image | Notes |
| :--- | :--- | :--- |
| Docker Engine + Compose v2 | current stable | Linux x86_64 (primary); arm64 build check if a runner is available |
| PostgreSQL | `pgvector/pgvector:pg16` | test DB `anybot_test` for pytest; compose `pgdata` volume for smoke |
| Redis | `redis:7-alpine` | rate limits, cancel signals |
| Backend | Python 3.12, FastAPI, uvicorn | `backend/` |
| Frontend | React 19 + Vite + vite-plugin-pwa, served by Nginx | entrypoint `http://localhost:${HTTP_PORT:-8080}` |
| Mock LLM server | `qa/mock_llm/` (QA-owned, see §5.3) | emulates OpenAI, Anthropic, xAI, Ollama, OpenAI-compatible |
| Browsers | Playwright Chromium + WebKit; Lighthouse CLI (Chrome) | real Chrome/Edge manual install check on Android + Windows if devices are available |

### 2.2 Environment variables (test)

Derived from `.env.example` (architecture §9.3). Test-only values, never production secrets:

~~~bash
HTTP_PORT=8080
POSTGRES_DB=anybot
POSTGRES_USER=anybot
POSTGRES_PASSWORD=qa-test-password
DATABASE_URL=postgresql+asyncpg://anybot:qa-test-password@postgres:5432/anybot
REDIS_URL=redis://redis:6379/0
JWT_SECRET=<generated: openssl rand -base64 32>
MASTER_ENCRYPTION_KEY=<generated: openssl rand -base64 32>
ACCESS_TOKEN_TTL_MINUTES=15
REFRESH_TOKEN_TTL_DAYS=30
AUTH_RATE_LIMIT_ATTEMPTS=10
AUTH_RATE_LIMIT_WINDOW_SECONDS=300
MAX_UPLOAD_BYTES=26214400
UPLOADS_DIR=/data/uploads
CORS_ORIGINS=
# ADMIN_EMAIL / ADMIN_USERNAME / ADMIN_PASSWORD left empty except in the seed test
~~~

### 2.3 Phase 2 execution commands (proposed; adjust to the final Makefile)

~~~bash
# 0. Checkout the integration candidate in a separate worktree (never switch the shared main tree)
git -C /workspace/projects/anybot worktree add /tmp/anybot-qa-run <integration-branch-or-main>
cd /tmp/anybot-qa-run

# 1. Docker smoke (clean environment)
cp .env.example .env   # then fill JWT_SECRET / MASTER_ENCRYPTION_KEY / POSTGRES_PASSWORD
docker compose down -v --remove-orphans   # only on the QA project name, e.g. COMPOSE_PROJECT_NAME=anybot-qa
docker compose up -d --build
docker compose ps
./qa/smoke/smoke.sh                        # L3 checks, §8

# 2. Backend API integration tests
cd backend
pip install -e ".[dev]"
export TEST_DATABASE_URL=postgresql+asyncpg://anybot:qa-test-password@localhost:55432/anybot_test
export TEST_REDIS_URL=redis://localhost:56379/1
pytest -q tests --junitxml=../qa/results/pytest.xml

# 3. Mock LLM server (for E2E and compose-level checks)
python ../qa/mock_llm/server.py --port 9099 &

# 4. Frontend E2E + PWA
cd ../frontend
npm ci
npm run build
npx playwright install --with-deps chromium webkit
npx playwright test --reporter=junit
npx lighthouse http://localhost:8080/ --only-categories=pwa --output=json --output-path=../qa/results/lighthouse-pwa.json --chrome-flags="--headless=new"
~~~

If the scaffold does not expose Postgres/Redis ports to the host, pytest runs inside the compose network (`docker compose exec backend pytest`) or against disposable service containers started by QA with `docker run` on ports 55432/56379.

---

## 3. Fixtures & Test Data

### 3.1 Accounts

| Fixture | Role | Login | Password | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `admin` | admin | `admin@example.test` / `admin` | `Admin-Pass-123` | first Admin via `POST /api/v1/auth/setup` |
| `user_a` | user | `alice@example.test` / `alice` | `Alice-Pass-123` | created by Admin via `POST /api/v1/admin/users` |
| `user_b` | user | `bob@example.test` / `bob` | `Bob-Pass-123` | cross-tenant attacker/victim pair with User A |
| `user_disabled` | user | `carol@example.test` / `carol` | `Carol-Pass-123` | disabled-account checks |
| `seed_admin` | admin | from `ADMIN_EMAIL`/`ADMIN_USERNAME`/`ADMIN_PASSWORD` | env | env-seed path of AC-1.1 |

Each user owns (created in fixtures): 1 default bot, 1 extra custom bot, 1 personal provider, 2 conversations with ≥ 4 messages, 1 uploaded image, 1 uploaded PDF.

### 3.2 Providers (pointing at the mock LLM)

| Fixture | type | base_url | api_key |
| :--- | :--- | :--- | :--- |
| `prov_openai` | `openai` | mock `/openai/v1` | `sk-test-openai-ABCD1234` |
| `prov_anthropic` | `anthropic` | mock `/anthropic` | `sk-ant-test-WXYZ9876` |
| `prov_xai` | `xai` | mock `/xai/v1` | `xai-test-KEY5555` |
| `prov_ollama` | `ollama` | mock `/ollama` | none |
| `prov_compat` | `openai-compatible` | mock `/compat/v1` | optional (test both with and without) |
| `prov_server` | `openai`, scope server-wide (`owner_user_id IS NULL`) | mock | `sk-server-wide-0000` |
| `prov_shortkey` | `openai-compatible` | mock | `abc` (short-key masking) |
| `prov_badkey` | `openai` | mock | `sk-invalid` (mock returns 401) |
| `prov_down` | `ollama` | `http://127.0.0.1:9` (closed port) | none |

### 3.3 Sample upload files (`qa/fixtures/files/`)

| File | Type | Purpose |
| :--- | :--- | :--- |
| `image.png`, `photo.jpg`, `pic.webp` | images | vision path, inline preview |
| `doc.pdf` (text layer, contains marker `PDF-MARKER-7731`) | PDF | text extraction |
| `scanned.pdf` (image-only) | PDF | extraction edge case (empty text, no crash) |
| `notes.txt`, `readme.md`, `data.csv`, `config.json`, `script.py`, `main.ts` | documents/code | extraction + allow-list |
| `exactly_25mb.txt` (26 214 400 bytes) | boundary | size limit inclusive |
| `over_25mb.txt` (26 214 401 bytes) | boundary | `413` |
| `over_26mb.bin` | boundary | Nginx `client_max_body_size 26m` |
| `malware.exe`, `page.html`, `archive.zip` | disallowed | type rejection |
| `fake.png` (EXE/HTML bytes renamed `.png`) | spoofed | MIME sniffing vs extension |
| `../../etc/passwd`-style name, `..\..\win.ini`, `ünïcödé <script>.txt`, 300-char name | hostile names | filename sanitization |
| `empty.txt` (0 bytes) | edge | empty upload handling |

### 3.4 Mock LLM behaviour (see §5.3)

Deterministic replies, e.g. `Hello from mock` streamed as tokens `Hello`, ` from`, ` mock` with 200 ms gaps; a Markdown reply containing headings, lists, a GFM table, inline code and a fenced ```python` block; a long reply (200 tokens, 100 ms apart) for Stop tests; records every received request (headers, body) so tests can assert the system prompt, history, image parts and extracted document text actually sent to the provider.

---

## 4. Traceability Matrix

### 4.1 Acceptance criteria → test cases

| AC | Requirement (short) | API (pytest) | E2E / PWA | Docker smoke | Priority |
| :--- | :--- | :--- | :--- | :--- | :--- |
| AC-1.1 | First Admin via setup or env seed | API-AUTH-01 … API-AUTH-06 | E2E-AUTH-01, E2E-AUTH-02 | SMK-DEP-06, SMK-DEP-07 | P0 |
| AC-1.2 | Login (email/username) + access & refresh tokens | API-AUTH-07 … API-AUTH-18 | E2E-AUTH-03 … E2E-AUTH-06 | SMK-DEP-08 | P0 |
| AC-1.3 | Argon2id hashing; no plaintext in logs/responses | API-AUTH-19 … API-AUTH-21 | — | SMK-DEP-12 | P0 |
| AC-1.4 | Admin create/disable/reset; registration off by default | API-AUTH-22 … API-AUTH-33 | E2E-AUTH-07 … E2E-AUTH-09 | — | P0 |
| AC-1.5 | Cross-user access → 403/404 on every resource | API-ISO-01 … API-ISO-16 | E2E-ISO-01, E2E-ISO-02 | — | P0 |
| AC-2.1 | Provider types openai/anthropic/xai/ollama/openai-compatible | API-PROV-01 … API-PROV-08 | E2E-PROV-01, E2E-PROV-02 | — | P0 |
| AC-2.2 | Keys encrypted at rest, masked in responses | API-PROV-09 … API-PROV-16 | E2E-PROV-03 | SMK-DEP-13 | P0 |
| AC-2.3 | Test Connection → models or clear error | API-PROV-17 … API-PROV-25 | E2E-PROV-04, E2E-PROV-05 | — | P0 |
| AC-2.4 | Switch bot model / per-conversation override, keep history | API-PROV-26 … API-PROV-31 | E2E-PROV-06, E2E-PROV-07 | — | P0 |
| AC-3.1 | Bot CRUD, duplicate, all fields | API-BOT-01 … API-BOT-09 | E2E-BOT-01 … E2E-BOT-03 | — | P0 |
| AC-3.2 | Default bot auto-created per new user | API-BOT-10 … API-BOT-13 | E2E-BOT-04 | SMK-DEP-07 | P0 |
| AC-3.3 | Delete bot: confirm + delete or archive conversations | API-BOT-14 … API-BOT-19 | E2E-BOT-05, E2E-BOT-06 | — | P0 |
| AC-4.1 | Conversation create/rename/search/delete | API-CHAT-01 … API-CHAT-08 | E2E-CHAT-01, E2E-CHAT-02 | — | P0 |
| AC-4.2 | SSE token streaming + Stop cancels cleanly | API-CHAT-09 … API-CHAT-18 | E2E-CHAT-03 … E2E-CHAT-06 | SMK-DEP-09 | P0 |
| AC-4.3 | Markdown, syntax highlighting, code copy | — (content stored verbatim: API-CHAT-19) | E2E-CHAT-07 … E2E-CHAT-10 | — | P0 |
| AC-4.4 | Collapsible tool-call cards (M1: schema/UI readiness) | API-CHAT-20 … API-CHAT-22 | E2E-CHAT-11, E2E-CHAT-12 | — | P1 (readiness) |
| AC-4.5 | History persisted + syncs across devices | API-CHAT-23 … API-CHAT-26 | E2E-CHAT-13, E2E-CHAT-14 | SMK-DEP-10 | P0 |
| AC-5.1 | Upload types + configurable 25 MB limit | API-FILE-01 … API-FILE-12 | E2E-FILE-01 … E2E-FILE-03 | SMK-DEP-11 | P0 |
| AC-5.2 | Vision images to model; text extraction for docs | API-FILE-13 … API-FILE-20 | E2E-FILE-04, E2E-FILE-05 | — | P0 |
| AC-5.3 | Tool-generated files downloadable (M1: download path readiness) | API-FILE-21, API-FILE-22 | E2E-FILE-06 | — | P1 (readiness) |
| AC-5.4 | User-isolated storage, owner-only serving | API-FILE-23 … API-FILE-29 | E2E-FILE-07 | SMK-DEP-14 | P0 |
| AC-6.1 | Manifest, icons, service worker, installability | — | PWA-01 … PWA-08, E2E-UI-01 | SMK-DEP-15 | P0 |
| AC-6.2 | Responsive mobile drawer / desktop multi-pane | — | E2E-UI-02 … E2E-UI-06 | — | P0 |
| AC-6.3 | Light/dark theme, system default, manual toggle | — | E2E-UI-07 … E2E-UI-10 | — | P0 |
| AC-6.4 | Network drop banner + reload missed messages | API-CHAT-27 … API-CHAT-30 | E2E-UI-11 … E2E-UI-14 | — | P0 |

### 4.2 Non-functional requirements → test cases

| NFR ID | NFR (source) | Test cases | Priority |
| :--- | :--- | :--- | :--- |
| NFR-DEP-1 | Full stack starts with `docker compose up -d` on Linux x86_64/arm64, configured via `.env` with documented `.env.example` (req §5) | SMK-DEP-01, SMK-DEP-02, SMK-DEP-03, SMK-DEP-16 | P0 |
| NFR-DEP-2 | Reverse proxy & TLS ready; SSE not buffered (req §5, arch §9.2, ADR-007) | SMK-DEP-09, SMK-DEP-17, API-CHAT-10 | P0 |
| NFR-SEC-1 | Secrets (LLM API keys) encrypted at rest with master key from env (req §5, arch §5.3) | API-PROV-09 … API-PROV-12, API-PROV-16, SMK-DEP-04, SMK-DEP-13 | P0 |
| NFR-SEC-2 | SSRF protection on web fetch / webhook / MCP URLs (req §5) | Deferred to M2 (AC-9.2, AC-11.1). M1 advisory check: SEC-NFR-01 (provider `base_url` handling, see §10) | P2 in M1 |
| NFR-SEC-3 | Strict tenant isolation across DB queries, file storage, workspaces (req §5, arch §5.2) | API-ISO-01 … API-ISO-16, API-FILE-23 … API-FILE-29, SMK-DEP-14 | P0 |
| NFR-SEC-4 | Rate limiting on auth endpoints (req §5, arch §5.1) | API-AUTH-34 … API-AUTH-39 | P0 |
| NFR-SEC-5 | Passwords hashed with Argon2id; never logged/returned (arch §5.1) | API-AUTH-19 … API-AUTH-21, SMK-DEP-12 | P0 |
| NFR-SEC-6 | Refresh rotation + reuse detection; revocation on disable/reset/logout (arch §5.1) | API-AUTH-12 … API-AUTH-17, API-AUTH-27, API-AUTH-30 | P0 |
| NFR-SEC-7 | CORS same-origin via Nginx; configurable `CORS_ORIGINS` (arch §5.4) | SEC-NFR-02, SEC-NFR-03 | P1 |
| NFR-SEC-8 | Logs never contain passwords, tokens, API keys or decrypted secrets (arch §5.4) | SMK-DEP-12, API-AUTH-21, API-PROV-15 | P0 |
| NFR-SEC-9 | Containers run as non-root where possible (arch §5.4) | SMK-DEP-18 | P1 |
| NFR-SEC-10 | Upload validation: size, MIME sniffing, extension allow-list, filename sanitization (arch §5.2, §5.4) | API-FILE-05 … API-FILE-12, API-FILE-27 | P0 |
| NFR-SEC-11 | Markdown raw HTML disabled (XSS-safe) (arch §8.1) | E2E-CHAT-10 | P0 |
| NFR-SEC-12 | Startup fails fast if `MASTER_ENCRYPTION_KEY`/`JWT_SECRET` missing or invalid (arch §5.3) | SMK-DEP-04, SMK-DEP-05 | P0 |
| NFR-API-1 | Versioned `/api/v1` REST + SSE, OpenAPI documented, error shape `{"detail","code"}` (req §5, arch §6) | API-NFR-01 … API-NFR-05 | P0 |
| NFR-REL-1 | Persistent volumes for DB, uploads, workspaces (req §5, arch §9.1) | SMK-DEP-10, SMK-DEP-14 | P0 |
| NFR-REL-2 | `/api/v1/health` for container health checks (req §5, arch §6.1) | SMK-DEP-03, API-NFR-06, API-NFR-07 | P0 |
| NFR-REL-3 | Backup/restore documented (`pg_dump` + uploads tar) (arch §9.4) | SMK-DEP-19 | P1 |
| NFR-PERF-1 | Streaming latency / responsiveness — **no numeric targets in specs** (see §10) | API-CHAT-10, SMK-DEP-09 (incremental delivery), API-NFR-08 (baseline timings recorded) | P1 |
| NFR-CI-1 | CI: ruff + pytest, frontend typecheck/lint/tests/build, `docker compose config` (arch §9.4) | SMK-DEP-20 | P1 |

---


## 5. Layer L1 — Automated API Integration Tests (pytest)

### 5.1 Layout & conventions

~~~
backend/tests/                      # or qa/api-tests/ if backend tests already occupy names
  conftest.py                       # DB/Redis lifecycle, app client, fixtures admin/user_a/user_b, mock LLM
  test_auth_setup.py                # API-AUTH-01..06
  test_auth_login_tokens.py         # API-AUTH-07..21
  test_admin_users.py               # API-AUTH-22..33
  test_auth_rate_limit.py           # API-AUTH-34..39
  test_isolation.py                 # API-ISO-01..16
  test_providers_crud.py            # API-PROV-01..16
  test_providers_test_connection.py # API-PROV-17..25
  test_model_override.py            # API-PROV-26..31
  test_bots.py                      # API-BOT-01..19
  test_conversations.py             # API-CHAT-01..08, 19
  test_chat_streaming.py            # API-CHAT-09..18
  test_tool_calls_schema.py         # API-CHAT-20..22
  test_chat_persistence_sync.py     # API-CHAT-23..30
  test_files_upload.py              # API-FILE-01..12
  test_files_extraction_vision.py   # API-FILE-13..22
  test_files_isolation.py           # API-FILE-23..29
  test_nfr_api_contract.py          # API-NFR-01..08, SEC-NFR-02..03
~~~

Conventions:
- Each test is independent: schema created by `alembic upgrade head` once per session; tables truncated (or transaction rollback) between tests; Redis `FLUSHDB` on the test DB between tests so rate-limit counters do not leak.
- HTTP via `httpx.AsyncClient(transport=ASGITransport(app))`. **Streaming tests must also run against a real uvicorn server** (session fixture `live_server`) because ASGI transport may buffer the whole response and hide incremental delivery.
- SSE parsing helper `parse_sse(lines)` yields `(event, data_json, id)` and records arrival timestamps per event; ignores `: ping` comments but counts them in heartbeat tests.
- DB assertions use a direct asyncpg/SQLAlchemy session (`db` fixture).
- Every error assertion checks the HTTP status **and** the error body shape `{"detail": ..., "code": ...}` (architecture §6).
- Cross-tenant checks accept `404` (architecture §5.2 chooses 404) — `403` is also acceptable per AC-1.5, but the response must not leak the resource's existence or content.

### 5.2 Common assertions for cross-tenant tests

For each resource owned by User B, User A performs GET/PATCH/DELETE (and nested actions). Expected:
1. Status `404` (or `403`).
2. Body contains no field of B's resource (name, title, content, file bytes, key hint).
3. B's row is unchanged afterwards (re-read as B).
4. The same request for a random non-existent UUID returns the **same** status and body shape (indistinguishability).

### 5.3 Mock LLM server strategy

A small aiohttp/FastAPI app (`qa/mock_llm/server.py`) started as a pytest session fixture on a free port, and standalone for E2E/compose checks. It emulates:

| Route | Emulates | Behaviour |
| :--- | :--- | :--- |
| `POST /openai/v1/chat/completions`, `GET /openai/v1/models` | OpenAI | SSE `data: {choices:[{delta:{content}}]}` chunks, `data: [DONE]`; requires `Authorization: Bearer <valid>`, else 401 |
| `POST /anthropic/v1/messages`, `GET /anthropic/v1/models` | Anthropic | `message_start`/`content_block_delta`/`message_stop` events; requires `x-api-key` + `anthropic-version` |
| `POST /xai/v1/chat/completions`, `GET /xai/v1/models` | xAI | OpenAI-compatible |
| `POST /ollama/api/chat`, `GET /ollama/api/tags` | Ollama native | NDJSON streaming lines `{"message":{"content":...},"done":false}` |
| `POST /compat/v1/chat/completions`, `GET /compat/v1/models` | vLLM/LM Studio etc. | OpenAI-compatible; works without key |

Control knobs (via request content markers or a `POST /mock/config` admin route):
- `delay_ms` between tokens (default 200) and `token_count` for long replies.
- `mode=markdown` returns the Markdown fixture reply.
- `mode=error_mid_stream` drops the connection after N tokens.
- `mode=401`, `mode=404_model`, `mode=429`, `mode=500`.
- `mode=hang` never sends tokens (timeout handling).
- Records `GET /mock/requests`: method, path, headers (auth header presence, not value in logs), JSON body — used to assert system prompt, history order, image parts (`image_url` data URL / base64 `source` / Ollama `images`), extracted document text, `temperature`, and that the upstream connection was **closed** after Stop.
- Optional: emit tool-call deltas (OpenAI `tool_calls` / Anthropic `tool_use`) for AC-4.4 readiness if the M1 backend forwards them.

No real cloud API keys are used. Optional manual smoke against a real Ollama/cloud key is listed as exploratory only (§9).

### 5.4 Auth & admin — AC-1.1 … AC-1.4, rate limiting

| ID | AC | Preconditions | Steps / request | Expected result | DB / state assertions | Pri |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| API-AUTH-01 | AC-1.1 | Empty `users` | `GET /api/v1/auth/setup-status` | 200 `{"needs_setup": true, "allow_registration": false}` | — | P0 |
| API-AUTH-02 | AC-1.1 | Empty `users` | `POST /api/v1/auth/setup` with admin email/username/password | 200/201 with `access_token`, `refresh_token`, `token_type`, `expires_in`, `user.role == "admin"` | 1 user, role `admin`; `setup-status.needs_setup == false` | P0 |
| API-AUTH-03 | AC-1.1 | Admin exists | `POST /api/v1/auth/setup` again | `409` | user count unchanged | P0 |
| API-AUTH-04 | AC-1.1 | Empty `users` | 5 concurrent `POST /api/v1/auth/setup` with different emails | Exactly one success; others `409` (advisory lock) | exactly 1 admin row | P0 |
| API-AUTH-05 | AC-1.1 | Empty DB, `ADMIN_EMAIL/ADMIN_USERNAME/ADMIN_PASSWORD` set | Start app (lifespan) | Admin seeded; login with seeded credentials works; `needs_setup == false` | admin row exists, Argon2id hash | P0 |
| API-AUTH-06 | AC-1.1 | Users exist, seed env set | Restart app | No new/overwritten admin; existing password unchanged | user count unchanged | P1 |
| API-AUTH-07 | AC-1.2 | admin exists | `POST /api/v1/auth/login` `{"login": "admin@example.test", "password": ...}` | 200 token pair; `expires_in` ≈ 900 | `last_login_at` updated; refresh row stored | P0 |
| API-AUTH-08 | AC-1.2 | admin exists | Login with `"login": "admin"` (username) | 200 token pair | — | P0 |
| API-AUTH-09 | AC-1.2 | — | Login with wrong password; login with unknown user | `401` both; identical generic message (no user enumeration) | no refresh row created | P0 |
| API-AUTH-10 | AC-1.2 | — | Login email with different case `Admin@Example.Test` | 200 (citext) | — | P1 |
| API-AUTH-11 | AC-1.2 | Logged in | Decode access JWT with `JWT_SECRET` | HS256; claims `sub`, `role`, `exp`, `iat`, `jti`; `exp-iat` ≈ 15 min | — | P1 |
| API-AUTH-12 | AC-1.2 | Have refresh token R1 | `POST /api/v1/auth/refresh` with R1 | 200 new pair; new refresh R2 ≠ R1 | R1 `revoked_at` set, `replaced_by` = R2; only SHA-256 hash stored (raw token not in DB) | P0 |
| API-AUTH-13 | AC-1.2 | R1 rotated to R2 | Refresh again with R1 (reuse) | `401`; family revoked | all tokens in `family_id` revoked; R2 also rejected afterwards | P0 |
| API-AUTH-14 | AC-1.2 | Logged in | `POST /api/v1/auth/logout` then refresh with that token | logout 2xx; refresh `401` | `revoked_at` set | P0 |
| API-AUTH-15 | AC-1.2 | Expired/garbage/tampered access token; token signed with other secret; `alg=none` | `GET /api/v1/users/me` | `401` for each | — | P0 |
| API-AUTH-16 | AC-1.2 | Valid token | `GET /api/v1/users/me`, `PATCH /api/v1/users/me` (timezone, change own password) | 200; old password no longer logs in; new one does | password hash changed | P1 |
| API-AUTH-17 | AC-1.2, AC-1.4 | user_disabled | Admin disables user; disabled user logs in; uses existing access token; refreshes | login `401`/`403`; existing access token rejected on next request (active-user check); refresh `401` | `is_active=false`; all refresh tokens revoked | P0 |
| API-AUTH-18 | AC-1.2 | — | Missing/short password (< 8) on setup/create | `422` | — | P1 |
| API-AUTH-19 | AC-1.3 | Any user | Read `users.password_hash` | Starts with `$argon2id$` (or `$2b$` if bcrypt chosen — record which) | hash ≠ plaintext | P0 |
| API-AUTH-20 | AC-1.3 | — | Inspect all auth responses (setup, login, me, admin list/create/reset) | No `password`/`password_hash` field anywhere | — | P0 |
| API-AUTH-21 | AC-1.3 | Log capture at DEBUG | Perform login (success + failure), setup, password change/reset | Captured logs contain neither plaintext password nor tokens | — | P0 |
| API-AUTH-22 | AC-1.4 | Fresh install | `GET /auth/setup-status` | `allow_registration: false` | `app_settings.allow_registration` false or absent (default false) | P0 |
| API-AUTH-23 | AC-1.4 | Registration disabled | `POST /api/v1/auth/register` | `403` | no user created | P0 |
| API-AUTH-24 | AC-1.4 | Admin enables registration via `PATCH /api/v1/admin/settings` `{"allow_registration": true}` | Register new user | 200/201; new user role `user`; can log in; gets default bot | settings persisted | P0 |
| API-AUTH-25 | AC-1.4 | Admin | `POST /api/v1/admin/users` `{email, username, password, role:"user"}` | 201; user can log in | row created | P0 |
| API-AUTH-26 | AC-1.4 | Admin | Create user with duplicate email/username | `409` | — | P1 |
| API-AUTH-27 | AC-1.4 | user_a logged in | `PATCH /api/v1/admin/users/{a}` disable, then enable | Disabled → cannot log in; re-enabled → can log in | refresh tokens revoked on disable | P0 |
| API-AUTH-28 | AC-1.4 | user_a | `POST /api/v1/admin/users/{a}/reset-password` | 200; old password fails; new password works; A's refresh tokens rejected | `must_change_password` set; refresh revoked | P0 |
| API-AUTH-29 | AC-1.4 | Admin | `GET /api/v1/admin/users` | 200 list without password hashes | — | P1 |
| API-AUTH-30 | AC-1.4 | user_a (non-admin) | Call every `/api/v1/admin/*` endpoint | `403` each | no change | P0 |
| API-AUTH-31 | AC-1.4 | No token | Call every `/api/v1/admin/*` endpoint | `401` | — | P0 |
| API-AUTH-32 | AC-1.4 | Admin | Non-admin attempts to set `allow_registration` / `max_upload_bytes` | `403` | unchanged | P0 |
| API-AUTH-33 | AC-1.4 | Admin | Admin creates user with `role: "admin"`; invalid role value | admin created / `422` | — | P2 |
| API-AUTH-34 | NFR-SEC-4 | Default limits 10 / 5 min | 11 failed logins for same IP + identifier within window | 11th → `429` with `Retry-After` header | Redis counter key exists | P0 |
| API-AUTH-35 | NFR-SEC-4 | Limit reached | Correct password during lockout | Still `429` (record behaviour) | — | P1 |
| API-AUTH-36 | NFR-SEC-4 | Limit reached | Wait for window expiry (or shrink `AUTH_RATE_LIMIT_WINDOW_SECONDS` in test config) | Login succeeds again | counter expired | P1 |
| API-AUTH-37 | NFR-SEC-4 | — | Exceed limit on `/auth/setup` and `/auth/register` | `429` | — | P1 |
| API-AUTH-38 | NFR-SEC-4 | User A limited | User B from different identifier logs in | Not blocked by A's counter (per IP + identifier keying; record exact key) | — | P1 |
| API-AUTH-39 | NFR-SEC-4 | Redis stopped | Repeated failed logins | Limiter still enforced by in-process fallback (not fail-open) | — | P1 |

### 5.5 Multi-user isolation — AC-1.5

All as User A against resources owned by User B (and mirrored B → A for a sample). Apply §5.2 assertions.

| ID | Resource | Requests | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-ISO-01 | Bots | `GET/PATCH/DELETE /api/v1/bots/{b_bot}`, `POST /api/v1/bots/{b_bot}/duplicate` | 404/403; B's bot unchanged; no copy created for A | P0 |
| API-ISO-02 | Bot lists | `GET /api/v1/bots` as A | Only A's bots (incl. A's default), never B's | P0 |
| API-ISO-03 | Conversations | `GET/PATCH/DELETE /api/v1/conversations/{b_conv}` | 404/403; unchanged | P0 |
| API-ISO-04 | Conversation list/search | `GET /api/v1/conversations?q=<text only in B's messages>` | Empty result for A | P0 |
| API-ISO-05 | Conversation create | `POST /api/v1/conversations` `{"bot_id": b_bot}` | 404/403; nothing created | P0 |
| API-ISO-06 | Messages | `GET /api/v1/conversations/{b_conv}/messages` | 404/403 | P0 |
| API-ISO-07 | Send message | `POST /api/v1/conversations/{b_conv}/messages` | 404/403; no message persisted; mock LLM not called | P0 |
| API-ISO-08 | Stop | `POST /api/v1/conversations/{b_conv}/messages/{b_msg}/stop` while B streams | 404/403; B's stream completes normally | P0 |
| API-ISO-09 | Re-attach stream | `GET /api/v1/conversations/{b_conv}/stream` | 404/403 | P0 |
| API-ISO-10 | Message id mismatch | A calls stop on `/conversations/{a_conv}/messages/{b_msg}/stop` | 404/403; B unaffected | P0 |
| API-ISO-11 | Providers | `GET/PATCH/DELETE /api/v1/providers/{b_personal}`, `POST .../test`, `GET .../models` | 404/403; B's key untouched | P0 |
| API-ISO-12 | Provider list | `GET /api/v1/providers` as A | Server-wide + A's own only; never B's personal | P0 |
| API-ISO-13 | Server-wide provider write | A (non-admin) `PATCH/DELETE` server-wide provider, or creates with server scope | `403` | P0 |
| API-ISO-14 | Files | `GET /api/v1/files/{b_file}`, `GET /api/v1/files/{b_file}/content`, `DELETE /api/v1/files/{b_file}` | 404/403; no bytes; file still on disk | P0 |
| API-ISO-15 | Attach foreign file | A sends message with `file_ids: [b_file]`; A uploads with `conversation_id = b_conv` | 404/403; file not linked; mock LLM request contains no B content | P0 |
| API-ISO-16 | Bot/provider references | A sets bot `provider_id = b_personal_provider`; A sets conversation override to B's provider | 404/403/422; cannot use B's key | P0 |
| API-ISO-17 | Admin scope | Admin calls user-data endpoints for B's conversation/file ids | 404/403 (admin endpoints manage accounts only, arch §5.2) | P1 |
| API-ISO-18 | Unauthenticated | Every protected M1 endpoint without token | `401` | P0 |

### 5.6 LLM providers — AC-2.1 … AC-2.4

| ID | AC | Steps | Expected | DB / state | Pri |
| :--- | :--- | :--- | :--- | :--- | :--- |
| API-PROV-01 | AC-2.1 | Create `openai` provider | 201; `type == openai` | row stored | P0 |
| API-PROV-02 | AC-2.1 | Create `anthropic` | 201 | — | P0 |
| API-PROV-03 | AC-2.1 | Create `xai` | 201 | — | P0 |
| API-PROV-04 | AC-2.1 | Create `ollama` with `base_url`, no key | 201; `api_key_hint` null | ciphertext null | P0 |
| API-PROV-05 | AC-2.1 | Create `openai-compatible` with custom `base_url`, with and without key | 201 both | — | P0 |
| API-PROV-06 | AC-2.1 | Invalid type `foo`; `ollama`/`openai-compatible` without `base_url`; malformed URL | `422`/`400` | — | P1 |
| API-PROV-07 | AC-2.1 | `PATCH` name/base_url/`is_enabled`; `DELETE` provider | 200/204; deleted provider → 404 afterwards | bots referencing it get `provider_id = NULL` (ON DELETE SET NULL) | P0 |
| API-PROV-08 | AC-2.1 | Admin creates server-wide provider; A and B list providers | Both see it; neither can modify | `owner_user_id IS NULL` | P0 |
| API-PROV-09 | AC-2.2 | Create provider with `sk-test-openai-ABCD1234`; read `api_key_ciphertext` | ciphertext ≠ plaintext bytes; plaintext not found anywhere in row or DB dump | nonce 12 bytes, unique per row | P0 |
| API-PROV-10 | AC-2.2 | Create/list/get/patch responses | No `api_key`/ciphertext/nonce fields; `api_key_hint == "sk-...1234"` | — | P0 |
| API-PROV-11 | AC-2.2 | `prov_shortkey` (`abc`) | hint fully masked (no characters of key) | — | P1 |
| API-PROV-12 | AC-2.2 | Two providers with same key | Different ciphertexts (fresh nonce) | nonces differ | P1 |
| API-PROV-13 | AC-2.2 | `PATCH` provider without `api_key` | Stored key kept: Test Connection still authenticates with original key | ciphertext unchanged | P0 |
| API-PROV-14 | AC-2.2 | `PATCH` with new `api_key` | hint updated; mock sees new key | ciphertext changed | P0 |
| API-PROV-15 | AC-2.2 | Chat + test connection with log capture | Logs contain no key, no decrypted secret | — | P0 |
| API-PROV-16 | AC-2.2 | Swap ciphertexts between two provider rows directly in DB, then test | Decryption fails safely (AAD binds table+row id); no key leak in error | — | P1 |
| API-PROV-17 | AC-2.3 | `POST /providers/{openai}/test` | 200 `{ok: true, models: [{id,name}...], latency_ms}` | — | P0 |
| API-PROV-18 | AC-2.3 | Test anthropic, xai | `ok: true` + models; mock confirms correct auth header scheme | — | P0 |
| API-PROV-19 | AC-2.3 | Test ollama (no key) and openai-compatible | `ok: true` + models from `/api/tags` / `/models` | — | P0 |
| API-PROV-20 | AC-2.3 | Test `prov_badkey` | `{ok: false, error: <clear unauthorized message>}` (200 or 4xx — record); error text has no key | — | P0 |
| API-PROV-21 | AC-2.3 | Test `prov_down` | `ok: false`, unreachable message; returns within timeout (≤ 30 s) | — | P0 |
| API-PROV-22 | AC-2.3 | `POST /api/v1/providers/test` unsaved config (valid + invalid) | Same result shape; nothing persisted | provider count unchanged | P1 |
| API-PROV-23 | AC-2.3 | `GET /providers/{id}/models` twice | Same list; second call served from cache or provider (record) | — | P2 |
| API-PROV-24 | AC-2.3 | Mock returns 500 / invalid JSON on model list | `ok: false` with clear error, no 500 traceback | — | P1 |
| API-PROV-25 | AC-2.3 | Test a server-wide provider as standard user | Allowed (users may read/use server-wide) or documented otherwise | — | P2 |
| API-PROV-26 | AC-2.4 | Conversation with 4 messages; `PATCH /bots/{id}` `{provider_id, model_id}`; send next message | History unchanged (same ids/content/seq); next mock request uses new model and includes prior history | `messages.model_id` of new reply = new model | P0 |
| API-PROV-27 | AC-2.4 | `PATCH /conversations/{id}` `{provider_id_override, model_id_override}` | Next reply uses override; bot default unchanged | override columns set | P0 |
| API-PROV-28 | AC-2.4 | Clear override (null) | Falls back to bot model | override null | P1 |
| API-PROV-29 | AC-2.4 | Resolution order: override → bot → server default (`default_provider_id`/`default_model_id`) | Mock request `model` matches expected at each level | — | P1 |
| API-PROV-30 | AC-2.4 | No provider resolvable | Clear error event/response, no crash; message `status = error` | — | P1 |
| API-PROV-31 | AC-2.4 | Override to a model that does not exist | `error` event `code` mapped to model error; history intact | — | P2 |

### 5.7 Custom bots — AC-3.1 … AC-3.3

| ID | AC | Steps | Expected | DB / state | Pri |
| :--- | :--- | :--- | :--- | :--- | :--- |
| API-BOT-01 | AC-3.1 | `POST /api/v1/bots` with `name, description, avatar_icon, system_prompt, provider_id, model_id, temperature, enabled_tools{memory, shell, web_search, mcp_server_ids}` | 201; all fields echoed | row matches | P0 |
| API-BOT-02 | AC-3.1 | `GET /bots/{id}`, `GET /bots` | 200; fields present | — | P0 |
| API-BOT-03 | AC-3.1 | `PATCH` each field individually | 200; only that field changes | — | P0 |
| API-BOT-04 | AC-3.1 | Validation: missing name, temperature out of range (e.g. 5 or −1), invalid `enabled_tools` type | `422` | — | P1 |
| API-BOT-05 | AC-3.1 | `POST /bots/{id}/duplicate` | 201; name `"<name> (copy)"`; all config fields copied; `is_default == false`; new id | separate row | P0 |
| API-BOT-06 | AC-3.1 | Duplicate the default bot | Copy is not default | partial unique index intact | P1 |
| API-BOT-07 | AC-3.1 | Edit duplicated bot | Original unchanged | — | P1 |
| API-BOT-08 | AC-3.1 | `DELETE /bots/{id}` on bot without conversations | 200/204; subsequent GET 404 | row gone | P0 |
| API-BOT-09 | AC-3.1 | Chat with bot; mock records request | System prompt sent equals bot `system_prompt`; `temperature` equals bot value | — | P0 |
| API-BOT-10 | AC-3.2 | Admin creates user_a | user_a `GET /bots` contains exactly one `is_default: true` bot | 1 default row | P0 |
| API-BOT-11 | AC-3.2 | Setup admin, env-seeded admin, self-registered user | Each has a default bot | default created in same transaction | P0 |
| API-BOT-12 | AC-3.2 | New user sends a message in a conversation under the default bot without configuring anything beyond a server default provider | Reply streams (chat works right after sign-in) — or clear "configure provider" error if no default provider exists (record) | — | P1 |
| API-BOT-13 | AC-3.2 | Delete default bot (if allowed) | Record behaviour; must not break bot list; at most one default per user | partial unique index | P2 |
| API-BOT-14 | AC-3.3 | Bot with 2 conversations; `DELETE /bots/{id}?conversations=delete` | 200/204; conversations and their messages gone | cascade verified | P0 |
| API-BOT-15 | AC-3.3 | Bot with 2 conversations; `DELETE /bots/{id}?conversations=archive` | Conversations remain readable, `bot_id NULL`, `is_archived true`; messages intact | verified | P0 |
| API-BOT-16 | AC-3.3 | `GET /conversations?archived=true` / default list | Archived visible with flag / hidden by default (record) | — | P1 |
| API-BOT-17 | AC-3.3 | `DELETE /bots/{id}` without `conversations` param, bot has conversations | Documented default or `400/422` requiring choice; must not silently destroy data contrary to spec (see §10) | — | P1 |
| API-BOT-18 | AC-3.3 | Invalid `conversations=foo` | `422` | unchanged | P2 |
| API-BOT-19 | AC-3.3 | Send message to archived conversation | Defined behaviour (read-only or error); no 500 | — | P2 |


### 5.8 Conversations & chat — AC-4.1 … AC-4.5, AC-6.4

| ID | AC | Steps | Expected | DB / state | Pri |
| :--- | :--- | :--- | :--- | :--- | :--- |
| API-CHAT-01 | AC-4.1 | `POST /api/v1/conversations` `{bot_id}` | 201; `title == "New conversation"` (default); `bot_id` set | row owned by caller | P0 |
| API-CHAT-02 | AC-4.1 | Create with explicit title | 201 title echoed | — | P1 |
| API-CHAT-03 | AC-4.1 | `PATCH /conversations/{id}` `{title: "Renamed"}` | 200 renamed | — | P0 |
| API-CHAT-04 | AC-4.1 | `GET /conversations?bot_id=<bot>` | Only conversations of that bot, caller's only | — | P0 |
| API-CHAT-05 | AC-4.1 | Search by title `?q=renamed` (case-insensitive) | Matching conversation returned | — | P0 |
| API-CHAT-06 | AC-4.1 | Search by message content `?q=<phrase in a message>` | Conversation containing phrase returned | — | P0 |
| API-CHAT-07 | AC-4.1 | Search with SQL/LIKE wildcards `%`, `_`, `'` | Treated literally / safe; no error, no injection | — | P1 |
| API-CHAT-08 | AC-4.1 | `DELETE /conversations/{id}` | 200/204; GET → 404 | messages cascade-deleted | P0 |
| API-CHAT-09 | AC-4.2 | `POST /conversations/{id}/messages` `{content: "hi"}` (live server) | 200; `Content-Type: text/event-stream`; `Cache-Control: no-cache`; `X-Accel-Buffering: no` | user msg + assistant msg rows | P0 |
| API-CHAT-10 | AC-4.2 | Mock streams 3 tokens 200 ms apart; record arrival times | `message_start` → ≥ 2 separate `token` events → `message_end`; tokens arrive incrementally (first token ≥ 150 ms before last), not all at end; each event has `id: <seq>` | — | P0 |
| API-CHAT-11 | AC-4.2 | Inspect event payloads | `message_start` has `conversation_id, message_id, user_message_id, model_id, provider_id, created_at`; `token` has `message_id, delta`; `message_end` has `finish_reason: "stop"`, `usage` | assistant `content` = concatenation of deltas; `status = complete` | P0 |
| API-CHAT-12 | AC-4.2 | Multi-turn: send 3 messages | Each mock request contains prior turns in order with roles | `seq` strictly increasing, unique per conversation | P0 |
| API-CHAT-13 | AC-4.2 | Same flow for each provider type (openai, anthropic, xai, ollama, openai-compatible) | Identical client-facing SSE schema for all | — | P0 |
| API-CHAT-14 | AC-4.2 | Long reply (200 tokens); after ~5 tokens `POST .../messages/{assistant_id}/stop` | Stop returns 2xx; stream ends promptly (< 2 s) with `message_end` `finish_reason: "stopped"` | `status = stopped`; partial content saved = tokens delivered | P0 |
| API-CHAT-15 | AC-4.2 | After Stop | Mock reports upstream connection closed (generation actually cancelled) | Redis `cancel:<message_id>` key set with TTL ≤ 5 min | P0 |
| API-CHAT-16 | AC-4.2 | Stop an already finished message; stop unknown id | Idempotent 2xx or 404/409 (record); no crash | — | P2 |
| API-CHAT-17 | AC-4.2 | Stop with backend running 2 uvicorn workers (live server `--workers 2`) | Cancellation still works (Redis pub/sub across workers) | — | P1 |
| API-CHAT-18 | AC-4.2 | Provider failures: mock 401, connection refused, drop mid-stream, hang | `error` event with `code` ∈ `provider_unauthorized` / `provider_unreachable` / `internal`; safe message (no key, no stack) | assistant `status = error`, `error` set; partial content kept on mid-stream drop | P0 |
| API-CHAT-19 | AC-4.3 | Mock `mode=markdown`; read history | Stored content byte-identical to Markdown sent (no stripping) | — | P1 |
| API-CHAT-20 | AC-4.4 | Insert assistant message with `tool_calls` = `[{id, name: "web_search", arguments, status: "done", output, error: null, started_at, finished_at}]` directly; `GET .../messages` | `tool_calls` returned with all fields | JSONB round-trip | P1 |
| API-CHAT-21 | AC-4.4 | New assistant message default | `tool_calls == []` | default `'[]'` | P1 |
| API-CHAT-22 | AC-4.4 | OpenAPI schema | `tool_call_start`, `tool_approval_required`, `tool_call_result` documented or message schema includes `tool_calls` (readiness) | — | P2 |
| API-CHAT-23 | AC-4.5 | Complete a chat; restart backend process | `GET .../messages` returns all messages in `seq` order | persisted | P0 |
| API-CHAT-24 | AC-4.5 | Login as same user from two clients (two token pairs); client 1 sends message | Client 2 `GET .../messages` sees user + assistant messages; `GET /conversations` shows updated `last_message_at` | — | P0 |
| API-CHAT-25 | AC-4.5 | Client 1 disconnects mid-stream (close connection) | Generation continues server-side; final message `complete`; client 2 sees full reply | `status = complete` | P0 |
| API-CHAT-26 | AC-4.5 | `GET .../messages?after_seq=N&limit=k` | Only messages with `seq > N`, at most k, ordered | — | P0 |
| API-CHAT-27 | AC-6.4 | Start long stream; disconnect; reconnect `GET /conversations/{id}/stream?after_seq=` while still streaming | Replays persisted partial content, then continues live until `message_end`; no duplicated or missing text | — | P0 |
| API-CHAT-28 | AC-6.4 | Re-attach after completion | Returns final content (replay) and ends cleanly | — | P1 |
| API-CHAT-29 | AC-6.4 | Heartbeats | On a stream idle > 15 s (mock `hang` briefly), `: ping` comment observed | — | P2 |
| API-CHAT-30 | AC-6.4 | Catch-up after stopped/errored message | History shows `stopped`/`error` status and partial content | — | P1 |

### 5.9 Files — AC-5.1 … AC-5.4

| ID | AC | Steps | Expected | DB / state | Pri |
| :--- | :--- | :--- | :--- | :--- | :--- |
| API-FILE-01 | AC-5.1 | `POST /api/v1/files` multipart `image.png`, `photo.jpg`, `pic.webp` | 201 each; `kind == image`; detected `mime_type` correct | row + file on disk | P0 |
| API-FILE-02 | AC-5.1 | Upload `doc.pdf`, `notes.txt`, `readme.md`, `data.csv`, `config.json`, `script.py`, `main.ts` | 201 each; `kind == document` | — | P0 |
| API-FILE-03 | AC-5.1 | Upload with `conversation_id` and with `bot_id` | Linked accordingly | FK set | P1 |
| API-FILE-04 | AC-5.1 | `exactly_25mb.txt` | 201 (limit inclusive — record if exclusive) | — | P1 |
| API-FILE-05 | AC-5.1 | `over_25mb.txt` | `413` | no row, no file left on disk | P0 |
| API-FILE-06 | AC-5.1 | Admin sets `max_upload_bytes` to 1 MB; upload 2 MB | `413`; restore 25 MB → 201 | setting persisted | P0 |
| API-FILE-07 | AC-5.1 | `malware.exe`, `archive.zip`, `page.html` | `415`/`400`/`422` | nothing stored | P0 |
| API-FILE-08 | AC-5.1 | `fake.png` (non-image bytes) | Rejected by MIME sniffing | nothing stored | P0 |
| API-FILE-09 | AC-5.1 | `empty.txt` | Defined response (201 or 4xx), no 500 | — | P2 |
| API-FILE-10 | AC-5.1 | Missing `file` part | `422` | — | P2 |
| API-FILE-11 | AC-5.1 | Unauthenticated upload | `401` | — | P0 |
| API-FILE-12 | AC-5.1 | Attach uploaded file: send message `{content, file_ids:[id]}` | File linked to user message; history returns attachment metadata | `files.message_id` set | P0 |
| API-FILE-13 | AC-5.2 | Send image to vision-capable mock model | Mock request contains image part in provider format (OpenAI `image_url` data URL; Anthropic base64 `source`; Ollama `images`) | — | P0 |
| API-FILE-14 | AC-5.2 | Send image to non-vision model | Clear notice/error (not silently dropped) | — | P1 |
| API-FILE-15 | AC-5.2 | Upload `doc.pdf` | `extracted_text` contains `PDF-MARKER-7731` | column populated | P0 |
| API-FILE-16 | AC-5.2 | Attach PDF/TXT/MD/CSV/JSON/code to a message | Mock request contains extracted text (marker) | — | P0 |
| API-FILE-17 | AC-5.2 | `scanned.pdf` | Upload succeeds; empty extraction handled gracefully | — | P2 |
| API-FILE-18 | AC-5.2 | Corrupt PDF | No 500; clear error or empty extraction | — | P2 |
| API-FILE-19 | AC-5.2 | Large text file near limit | Context trimmed to model window; request succeeds | — | P2 |
| API-FILE-20 | AC-5.2 | Follow-up turn after attachment | Attachment content still available in later turns' context (record expected behaviour) | — | P2 |
| API-FILE-21 | AC-5.3 | Insert `files` row `kind = generated`, `source = tool` with bytes on disk (simulating M2 tool output); owner `GET /files/{id}/content` | 200 bytes identical; `Content-Disposition` download filename = original/sanitized name | — | P1 |
| API-FILE-22 | AC-5.3 | Same generated file requested by other user | 404/403 | — | P1 |
| API-FILE-23 | AC-5.4 | Upload as A | File stored at `/data/uploads/<A_id>/<file_id>_<sanitized_name>` | `storage_path` prefix = A id | P0 |
| API-FILE-24 | AC-5.4 | Owner `GET /files/{id}/content` | 200; bytes and sha256 match upload | — | P0 |
| API-FILE-25 | AC-5.4 | Other user / unauthenticated `GET /files/{id}/content` | 404/403 / `401` | — | P0 |
| API-FILE-26 | AC-5.4 | `GET /files?conversation_id=`, `GET /files/{id}`, `DELETE /files/{id}` | Only own files listed; delete removes row and disk file (record) | — | P0 |
| API-FILE-27 | AC-5.4 | Upload hostile filenames (traversal, backslash, unicode/script, 300 chars) | `sanitized_name` basename only, chars in `[A-Za-z0-9._-]`, length-limited; stored path stays inside user dir | no file outside `/data/uploads` | P0 |
| API-FILE-28 | AC-5.4 | Direct static access `GET /data/uploads/...` or guessed path via Nginx | 404 (Nginx never serves `/data`) | — | P0 |
| API-FILE-29 | AC-5.4 | Image content response headers | Correct `Content-Type`; `X-Content-Type-Options: nosniff` recommended; SVG/HTML never served inline as active content | — | P1 |

### 5.10 API contract, health & security NFRs

| ID | NFR | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-NFR-01 | NFR-API-1 | `GET /api/v1/openapi.json` | 200 valid OpenAPI; every M1 endpoint in architecture §6.1 present | P0 |
| API-NFR-02 | NFR-API-1 | `GET /api/v1/docs` | 200 Swagger UI | P2 |
| API-NFR-03 | NFR-API-1 | Trigger 400/401/403/404/409/413/422/429 | Body `{"detail": ..., "code": ...}` | P1 |
| API-NFR-04 | NFR-API-1 | Unversioned path `/api/bots` | 404 | P2 |
| API-NFR-05 | NFR-API-1 | List endpoints with `limit`/`offset` | Pagination respected; invalid values 422 | P2 |
| API-NFR-06 | NFR-REL-2 | `GET /api/v1/health` | 200 `{status: ok, db: ok, redis: ok, version}` | P0 |
| API-NFR-07 | NFR-REL-2 | Stop Postgres (then Redis) | Health reports degraded/unhealthy (non-200 or status not ok) | P1 |
| API-NFR-08 | NFR-PERF-1 | Time 20 logins, 50 list calls, time-to-first-token with mock delay 0 | Record baseline (p50/p95); flag if TTFT overhead > 1 s vs mock | P2 |
| SEC-NFR-01 | NFR-SEC-2 | Create provider with `base_url` pointing to internal services (`http://postgres:5432`, `http://169.254.169.254/`) and run Test Connection | Record behaviour; SSRF formally M2, but Test Connection must not echo raw internal responses/secrets (advisory) | P2 |
| SEC-NFR-02 | NFR-SEC-7 | Cross-origin request from origin not in `CORS_ORIGINS` | No `Access-Control-Allow-Origin` for it; no wildcard with credentials | P1 |
| SEC-NFR-03 | NFR-SEC-7 | Preflight from allowed origin in `CORS_ORIGINS` | Allowed origin echoed; `Authorization` permitted | P2 |
| SEC-NFR-04 | NFR-SEC | Response headers via Nginx | Record presence of `X-Content-Type-Options`, `X-Frame-Options`/`frame-ancestors`, `Referrer-Policy` (not specified — advisory) | P2 |


## 6. Layer L2 — Frontend & E2E Tests (Playwright + Lighthouse / manifest checks)

### 6.1 Setup

- Target: full stack via Docker Compose (`http://localhost:8080`), providers pointed at the mock LLM reachable from the backend container (mock on the compose network or `host.docker.internal:9099`).
- Playwright projects (viewport matrix):

| Project | Browser | Viewport | Represents |
| :--- | :--- | :--- | :--- |
| `mobile-android` | Chromium (Pixel 7 emulation) | 412 × 915 | Android phone PWA |
| `mobile-small` | Chromium | 360 × 740 | small phone |
| `mobile-webkit` | WebKit (iPhone emulation) | 390 × 844 | Safari engine sanity |
| `tablet` | Chromium | 768 × 1024 and 820 × 1180 | breakpoint boundary (arch §8.1: mobile < 768 px) |
| `desktop` | Chromium | 1280 × 800 | Windows/desktop |
| `desktop-wide` | Chromium | 1920 × 1080 | wide desktop, inspector pane |

- Selectors: prefer `data-testid` attributes; ask Frontend to add them if missing (list needed ids in the Phase 2 report).
- Each spec starts from a reset DB state (API setup calls) to stay independent.
- Clipboard tests grant `clipboard-read`/`clipboard-write` permissions (Chromium).

### 6.2 Auth & admin journeys

| ID | AC | Journey | Assertions | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-AUTH-01 | AC-1.1 | Open app on fresh DB | Redirected to Setup screen; create admin form | P0 |
| E2E-AUTH-02 | AC-1.1 | Submit setup form | Lands in chat, signed in as admin; reload keeps session | P0 |
| E2E-AUTH-03 | AC-1.2 | Log in with email; log out; log in with username | Both succeed; logout returns to login | P0 |
| E2E-AUTH-04 | AC-1.2 | Wrong password | Visible error, no crash, stays on login | P0 |
| E2E-AUTH-05 | AC-1.2 | Expire access token (set short TTL or manipulate clock/storage) and navigate | Client refreshes once (single-flight; count `/auth/refresh` calls on parallel 401s ≤ 1) and retries | P1 |
| E2E-AUTH-06 | AC-1.2 | Refresh token invalid | Redirect to login | P1 |
| E2E-AUTH-07 | AC-1.4 | Login screen on default config | No public "Sign up" option (or it is rejected) | P0 |
| E2E-AUTH-08 | AC-1.4 | Admin → Users: create user, disable, reset password | New user can log in; disabled user cannot; reset password works | P0 |
| E2E-AUTH-09 | AC-1.4 | Standard user | Admin navigation not shown; direct `/admin` URL blocked | P0 |
| E2E-ISO-01 | AC-1.5 | User A opens URL `/c/<B's conversation id>` | Not-found/forbidden view; no B content rendered | P0 |
| E2E-ISO-02 | AC-1.5 | A opens B's file download URL | Error; no file | P0 |

### 6.3 Providers & bots journeys

| ID | AC | Journey | Assertions | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-PROV-01 | AC-2.1 | Providers → add each type (openai, anthropic, xai, ollama, openai-compatible) | All saved and listed with type | P0 |
| E2E-PROV-02 | AC-2.1 | Add local Ollama with base URL, no key | Saved | P0 |
| E2E-PROV-03 | AC-2.2 | Enter API key, save, reopen | Key input empty/masked; only hint `sk-...1234` shown; network responses contain no key; key not in `localStorage` | P0 |
| E2E-PROV-04 | AC-2.3 | Click "Test Connection" on valid provider | Success + model list displayed | P0 |
| E2E-PROV-05 | AC-2.3 | Test bad key / unreachable provider | Clear error message shown | P0 |
| E2E-PROV-06 | AC-2.4 | Change bot's model in bot settings; continue existing conversation | Old messages still visible; new reply from new model (mock log) | P0 |
| E2E-PROV-07 | AC-2.4 | Set per-conversation model override in chat | Override indicator; history intact | P1 |
| E2E-BOT-01 | AC-3.1 | Create bot filling all fields incl. tool toggles | Bot appears in list with avatar/name/description | P0 |
| E2E-BOT-02 | AC-3.1 | Edit bot fields | Changes persist after reload | P0 |
| E2E-BOT-03 | AC-3.1 | Duplicate bot | `"<name> (copy)"` appears | P0 |
| E2E-BOT-04 | AC-3.2 | New user logs in first time | Default general-purpose bot present; can start a chat | P0 |
| E2E-BOT-05 | AC-3.3 | Delete bot → confirmation dialog with choice delete/archive conversations → choose archive | Dialog shown; cancel leaves bot; archive keeps conversations accessible as archived | P0 |
| E2E-BOT-06 | AC-3.3 | Same, choose delete conversations | Conversations removed from list | P0 |

### 6.4 Chat journeys

| ID | AC | Journey | Assertions | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-CHAT-01 | AC-4.1 | New conversation, rename, delete | Reflected in sidebar | P0 |
| E2E-CHAT-02 | AC-4.1 | Search conversations by title and by message text | Matching results only | P0 |
| E2E-CHAT-03 | AC-4.2 | Send message; mock streams tokens 200 ms apart | Assistant text grows incrementally (≥ 2 distinct intermediate lengths observed before completion) | P0 |
| E2E-CHAT-04 | AC-4.2 | During long reply click "Stop generating" | Streaming stops promptly; partial text remains; Stop button reverts to Send | P0 |
| E2E-CHAT-05 | AC-4.2 | Reload after Stop | Partial message persisted with stopped state | P1 |
| E2E-CHAT-06 | AC-4.2 | Provider error (mock 401) | Error shown in chat; input usable again | P0 |
| E2E-CHAT-07 | AC-4.3 | Markdown reply | `h1–h3`, `ul/ol`, `table`, inline `code`, fenced block rendered as elements | P0 |
| E2E-CHAT-08 | AC-4.3 | Fenced ```python` block | Syntax highlight spans present (token classes) | P0 |
| E2E-CHAT-09 | AC-4.3 | Click copy button on code block | Clipboard equals code text; copied feedback shown | P0 |
| E2E-CHAT-10 | NFR-SEC-11 | Reply/user message containing `<img src=x onerror=window.__xss=1>` and `<script>` | Rendered as text; `window.__xss` undefined | P0 |
| E2E-CHAT-11 | AC-4.4 | Seed assistant message with `tool_calls` (running/done/error) via DB or test hook; open conversation | Collapsible cards show tool name, arguments, status, output; expand/collapse works | P1 |
| E2E-CHAT-12 | AC-4.4 | Mock SSE emits `tool_call_start`/`tool_call_result` (if M1 client parses them) | Card appears live and updates status; otherwise record as M2 | P2 |
| E2E-CHAT-13 | AC-4.5 | Two browser contexts logged in as same user; context 1 sends message | Context 2 sees conversation + messages after reload/navigation (or live if supported) | P0 |
| E2E-CHAT-14 | AC-4.5 | Context 1 starts long reply and closes; context 2 opens conversation | Completed reply visible | P1 |

### 6.5 Files journeys

| ID | AC | Journey | Assertions | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-FILE-01 | AC-5.1 | Attach image via button and via drag-and-drop | Upload progress; preview thumbnail | P0 |
| E2E-FILE-02 | AC-5.1 | Attach `.exe` | Clear rejection message | P0 |
| E2E-FILE-03 | AC-5.1 | Attach `over_25mb.txt` | Clear "too large" message; no stuck spinner | P0 |
| E2E-FILE-04 | AC-5.2 | Send PDF with question | Reply streams; mock log shows extracted marker | P0 |
| E2E-FILE-05 | AC-5.2 | Send image | Preview in message; mock log shows image part | P0 |
| E2E-FILE-06 | AC-5.3 | Seed generated file (`source = tool`) linked to a message | Download link rendered; download succeeds with correct filename | P1 |
| E2E-FILE-07 | AC-5.4 | Copy image/file content URL; open in context logged in as other user | Denied | P0 |

### 6.6 PWA, responsive, theme, reconnect

| ID | AC | Check | Assertions | Pri |
| :--- | :--- | :--- | :--- | :--- |
| PWA-01 | AC-6.1 | `GET /manifest.webmanifest` (or linked manifest) | 200; correct `Content-Type`; valid JSON | P0 |
| PWA-02 | AC-6.1 | Manifest fields | `name`, `short_name`, `start_url`, `display: standalone`, `theme_color`, `background_color`, icons 192 and 512, ≥ 1 `maskable` | P0 |
| PWA-03 | AC-6.1 | Icon URLs | Each 200, correct dimensions (decode PNG) | P0 |
| PWA-04 | AC-6.1 | `<link rel="manifest">` and `<meta name="theme-color">` in `index.html` | Present | P0 |
| PWA-05 | AC-6.1 | Service worker registration | `navigator.serviceWorker.ready` resolves; SW controls page after reload | P0 |
| PWA-06 | AC-6.1 | SW caching policy | App shell precached; `/api/` requests are network-only (offline API call fails rather than returning stale cached data) | P1 |
| PWA-07 | AC-6.1 | Lighthouse `--only-categories=pwa` (and installability audits) | No installability errors (manifest, SW, icons, viewport meta); record score | P0 |
| PWA-08 | AC-6.1 | Manual install check in Chrome/Edge on Windows and Chrome on Android (if devices available; else CDP `Page.getInstallabilityErrors` returns empty) | Install prompt available; installed app opens standalone | P1 |
| E2E-UI-01 | AC-6.1 | SPA deep link `/c/<id>` reload | Served by Nginx fallback, app loads | P1 |
| E2E-UI-02 | AC-6.2 | Mobile 360/412 | Top bar + drawer; sidebar hidden; drawer opens/closes; no horizontal scroll | P0 |
| E2E-UI-03 | AC-6.2 | Mobile drawer | Lists bots + conversations; selecting closes drawer and opens chat | P0 |
| E2E-UI-04 | AC-6.2 | Desktop 1280/1920 | Multi-pane: sidebar + chat + optional inspector | P0 |
| E2E-UI-05 | AC-6.2 | Tablet 768 / 820 | Usable layout at breakpoint; no overlap/clipping (screenshot review) | P1 |
| E2E-UI-06 | AC-6.2 | Composer on mobile | Input and send visible above keyboard area; touch targets ≥ 40 px (advisory) | P2 |
| E2E-UI-07 | AC-6.3 | `colorScheme: 'dark'` first visit, no saved preference | Dark theme applied | P0 |
| E2E-UI-08 | AC-6.3 | `colorScheme: 'light'` first visit | Light theme applied | P0 |
| E2E-UI-09 | AC-6.3 | Toggle theme manually | Switches immediately | P0 |
| E2E-UI-10 | AC-6.3 | Manual choice then reload / new page | Choice persisted (overrides system) | P0 |
| E2E-UI-11 | AC-6.4 | `context.setOffline(true)` | Connection/offline banner visible | P0 |
| E2E-UI-12 | AC-6.4 | Go offline mid-stream, other device/API adds messages, go online | Banner clears; missed messages loaded (`after_seq` request observed) without duplicates | P0 |
| E2E-UI-13 | AC-6.4 | Drop connection while assistant still generating, reconnect | Client re-attaches to stream (`/stream`) and completes reply | P1 |
| E2E-UI-14 | AC-6.4 | Backend restarted during session | Banner shown, recovers after backend is back | P2 |

---


## 7. Exploratory Testing (manual, time-boxed ~2 h)

- Rapid double-submit of Send; sending while a reply streams; switching conversations mid-stream.
- Very long messages, emoji/RTL text, code with unusual languages, huge Markdown tables.
- Browser back/forward across chats; multiple tabs logging out in one tab.
- Mobile viewport rotation; zoom 200 %.
- Optional: one real local Ollama model and one real cloud key, only if the user provides them (no spending without approval).

---

## 8. Layer L3 — Docker Compose Smoke Checks

Run on a clean QA compose project (`COMPOSE_PROJECT_NAME=anybot-qa`) so other teammates' stacks/volumes are untouched. `down -v` is used **only** on the QA project.

| ID | NFR / AC | Check | Command / method | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- | :--- |
| SMK-DEP-01 | NFR-DEP-1 | Config valid | `docker compose config -q` | exit 0 | P0 |
| SMK-DEP-02 | NFR-DEP-1 | Clean build & start | `cp .env.example .env` (fill secrets), `docker compose up -d --build` | all services up | P0 |
| SMK-DEP-03 | NFR-REL-2 | Healthchecks | `docker compose ps`; `curl -s localhost:8080/api/v1/health` | nginx, backend, postgres, redis `healthy`; health JSON all `ok` | P0 |
| SMK-DEP-04 | NFR-SEC-12 | Missing `MASTER_ENCRYPTION_KEY` | start backend with it empty | backend exits non-zero with clear error | P0 |
| SMK-DEP-05 | NFR-SEC-12 | Missing/invalid `JWT_SECRET`; `MASTER_ENCRYPTION_KEY` not 32 bytes base64 | start | fail fast | P0 |
| SMK-DEP-06 | AC-1.1 | Fresh DB setup status | `curl /api/v1/auth/setup-status` | `needs_setup: true` | P0 |
| SMK-DEP-07 | AC-1.1, AC-3.2 | Env-seeded admin | start with `ADMIN_*` set | admin exists, can log in, has default bot | P1 |
| SMK-DEP-08 | AC-1.2 | Login through Nginx | `curl -X POST localhost:8080/api/v1/auth/login` | token pair | P0 |
| SMK-DEP-09 | AC-4.2, NFR-DEP-2 | SSE through Nginx not buffered | `curl -N` send message with mock delay; timestamp lines | tokens printed incrementally; headers `text/event-stream`, `X-Accel-Buffering: no` | P0 |
| SMK-DEP-10 | AC-4.5, NFR-REL-1 | Restart persistence | create data; `docker compose restart`; then `docker compose down` + `up -d` (volumes kept) | users, bots, conversations, messages, providers still present; provider keys still decrypt (Test Connection ok) | P0 |
| SMK-DEP-11 | AC-5.1 | Upload limits at proxy | upload 25 MB ok; 25 MB + 1 → 413 from backend; > 26 MB → 413 from Nginx | as stated | P1 |
| SMK-DEP-12 | AC-1.3, NFR-SEC-8 | Log hygiene | `docker compose logs` after logins, failed logins, provider create/test, chat | no passwords, tokens, API keys, `MASTER_ENCRYPTION_KEY` | P0 |
| SMK-DEP-13 | AC-2.2, NFR-SEC-1 | DB at rest | `docker compose exec postgres psql -c "select api_key_ciphertext, api_key_hint from llm_providers"`; grep volume/dump for known test key | plaintext key absent; hint masked | P0 |
| SMK-DEP-14 | AC-5.4, NFR-REL-1 | Upload volume layout & persistence | `docker compose exec backend ls -R /data/uploads` | per-user directories; files survive restart | P0 |
| SMK-DEP-15 | AC-6.1 | Static PWA assets served | `curl -I` `/`, manifest, `sw.js`, icons | 200; SW served with JS content type; sensible cache headers for `sw.js` | P0 |
| SMK-DEP-16 | NFR-DEP-1 | `.env.example` completeness & repo hygiene | compare variables used by compose/backend with `.env.example`; `git ls-files` filtered for tracked `.env` files | all documented; no real `.env` or secrets committed | P0 |
| SMK-DEP-17 | NFR-DEP-2 | Port exposure | `docker compose ps --format` / `docker ps` | only nginx publishes a host port; postgres/redis/backend internal | P1 |
| SMK-DEP-18 | NFR-SEC-9 | Non-root | `docker compose exec backend id -u` | ≠ 0 | P1 |
| SMK-DEP-19 | NFR-REL-3 | Backup/restore | follow README: `pg_dump` + uploads tar; restore into fresh QA volumes | data and files restored; keys decrypt with same master key | P1 |
| SMK-DEP-20 | NFR-CI-1 | CI definition | inspect `.github/workflows/ci.yml`; run equivalent steps locally | lint, tests, builds, compose config present and pass | P1 |
| SMK-DEP-21 | NFR-DEP-1 | Migrations | `docker compose exec backend alembic current`; `\dt` | at head; M1 tables `users, refresh_tokens, app_settings, llm_providers, bots, conversations, messages, files`; extensions `citext` (and `vector`) | P0 |
| SMK-DEP-22 | NFR-DEP-1 | Migrations idempotent | restart backend twice | `alembic upgrade head` no-op, no errors | P1 |
| SMK-DEP-23 | NFR-DEP-1 | arm64 | `docker buildx build --platform linux/arm64` (if buildx available) | images build | P2 |
| SMK-DEP-24 | AC-1.1 | Startup ordering | `depends_on: condition: service_healthy` | backend waits for healthy postgres/redis | P1 |

---

## 9. Milestone 1 Release Gate — Pass/Fail Criteria

### 9.1 Severity definitions

| Severity | Definition | Examples |
| :--- | :--- | :--- |
| **S1 — Blocker** | Security/isolation breach, data loss, core flow unusable, stack won't start | Cross-user read of chats/files; plaintext API key or password in response/DB/logs; login bypass; SSE not streaming; compose fails to start |
| **S2 — Critical** | An M1 acceptance criterion fails, no reasonable workaround | Stop button doesn't cancel; default bot missing; upload limit not enforced; theme not persisted; no reconnect catch-up |
| **S3 — Major** | AC partially met or significant UX/robustness defect with workaround | Wrong error message on Test Connection; pagination off; layout glitch on tablet |
| **S4 — Minor** | Cosmetic, copy, non-blocking polish | Spacing, icon alignment, wording |

### 9.2 Verdict rules

**PASS** only if all hold:
1. Every P0 test case mapped to AC-1.1 … AC-6.4 passes (AC-4.4 and AC-5.3 assessed at M1 readiness level, see §10).
2. Every P0 NFR test passes (NFR-DEP-1, NFR-DEP-2, NFR-SEC-1, 3, 4, 5, 6, 8, 10, 11, 12, NFR-API-1, NFR-REL-1, NFR-REL-2).
3. Zero open S1 or S2 defects.
4. All three layers executed: pytest suite, Playwright matrix + PWA checks, Docker smoke on a clean start.
5. No secrets committed; `.env.example` complete.

**CONDITIONAL PASS:** no S1/S2; only S3/S4 or P1/P2 failures, each listed with owner and agreed follow-up; Tech Lead decides acceptance.

**FAIL:** any S1 or S2 open, any P0 test failing, any AC not demonstrably met, or a layer that could not be executed (reported as blocked, not passed).

### 9.3 Blocking vs non-blocking

- **Blocking:** any isolation failure (API-ISO-*, API-FILE-23…28, E2E-ISO-*), any secret exposure (API-AUTH-19…21, API-PROV-09…15, SMK-DEP-12/13), auth bypass or missing rate limit (API-AUTH-34), broken streaming/Stop (API-CHAT-09…15, SMK-DEP-09), data loss on restart (SMK-DEP-10), failed clean startup/migrations (SMK-DEP-02/03/21), PWA not installable (PWA-01…07).
- **Non-blocking:** P2 checks, advisory header checks (SEC-NFR-04), performance baselines (API-NFR-08), arm64 build if no runner (SMK-DEP-23), manual device install if no devices (PWA-08, substituted by CDP installability check), M2-dependent readiness items beyond schema/UI presence.

### 9.4 Defect reporting & verdict output

Each bug: ID, title, severity, AC/NFR, environment/commit, steps to reproduce, expected vs actual, logs/screenshots, owner (Backend/Frontend/DevOps). Bugs go to the responsible engineer; the verdict (PASS / CONDITIONAL PASS / FAIL with evidence links and results summary) goes to the Tech Lead. Fixes are re-verified with the failing case plus a regression run of the affected area.

---

## 10. Spec Gaps, Ambiguities & Risks for Tech Lead

1. **AC-4.4 tool-call cards in M1:** architecture §6.3 says M1 emits only `message_start`, `token`, `message_end`, `error`; tools arrive in M2. M1 can only verify schema readiness (`messages.tool_calls`) and card rendering from seeded data. Please confirm this is acceptable for the M1 verdict.
2. **AC-5.3 tool-generated files:** generation is M2 (§10.3). M1 verifies the download path for `source = tool` rows seeded by QA and UI download links.
3. **AC-3.3 delete default:** `DELETE /bots/{id}?conversations=delete|archive` — behaviour when the query param is omitted is unspecified (default choice vs error). Also unspecified: whether the default bot may be deleted and whether it is recreated.
4. **AC-1.1 invites:** requirements mention Admin can "create or invite" users; architecture only defines direct creation (`POST /admin/users`). Assume direct creation satisfies M1 unless invites are required.
5. **AC-1.2 `must_change_password`:** column exists after admin reset, but no endpoint/flow enforces or clears it. Clarify expected behaviour.
6. **Cross-tenant status code:** AC-1.5 allows 403 or 404; architecture standardizes on 404. Tests accept both but check indistinguishability.
7. **Rate limiting details:** key is "per IP + identifier"; behaviour behind Nginx depends on trusting `X-Forwarded-For` correctly (spoofing risk if blindly trusted). Also unclear whether successful logins count toward the limit.
8. **No performance targets:** neither requirements nor architecture define latency/throughput numbers. Plan records baselines only (API-NFR-08). Suggest targets if needed (e.g. server TTFT overhead).
9. **Upload boundary:** whether exactly 25 MB (26 214 400 bytes) is allowed, and the error code for disallowed types (415 vs 400 vs 422) are unspecified. Nginx `client_max_body_size 26m` uses MiB-ish units — verify a 25 MB file plus multipart overhead passes Nginx.
10. **Vision capability detection:** AC-5.2 requires a clear notice for non-vision models, but no field marks a model as vision-capable. Clarify how the backend decides.
11. **Provider `base_url` SSRF:** users can set arbitrary base URLs (Ollama/compatible) and trigger server-side requests via Test Connection; SSRF protection is scoped to M2 web fetch/MCP. Advisory only for M1, but worth a decision for multi-user servers.
12. **Security headers / TLS:** no required HTTP security headers are specified; TLS is delegated to an outer proxy. Advisory checks only.
13. **Cross-device sync mechanism:** AC-4.5 says history "syncs across all devices"; architecture relies on persistence + refetch/catch-up, no live push to other devices. Tests assume reload/navigation/refetch is sufficient unless live sync is intended.
14. **Redis loss and cancellation:** ADR-002 says Redis loss degrades cancellation. Expected Stop behaviour when Redis is down is unspecified.
15. **Token storage in browser:** architecture returns tokens in JSON bodies; where the PWA stores refresh tokens (memory vs localStorage) is unspecified — relevant to XSS risk.

---

## 11. Deliverables for Phase 2

- Automated suites: `backend/tests/` (or `qa/api-tests/`), `frontend/e2e/` Playwright specs, `qa/mock_llm/`, `qa/smoke/smoke.sh`, `qa/fixtures/files/`.
- Results: JUnit XML + logs under `qa/results/`, bug reports, and `docs/qa-report-m1.md` with the AC-by-AC verdict table.

