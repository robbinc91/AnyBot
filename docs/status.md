# Project Status — AnyBot

**Current Phase:** Milestone 1 COMPLETE (QA PASS, signed off) — ready for Milestone 2 (Agentic Capabilities)
**Last Updated:** 2026-12-26

## Completed
- [x] Product Requirements Document written (`docs/requirements.md`) — Product Manager
- [x] System architecture (`docs/architecture.md`) — Tech Lead
- [x] Architecture Decision Records, ADR-001 – ADR-008 (`docs/decisions.md`) — Tech Lead
- [x] Milestone 1 task breakdown and assignments — Tech Lead

## Milestone 1 — Core Platform & PWA MVP: Tasks

| Task ID | Branch | Owner | Scope / ACs | Dependencies | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| T1-DEVOPS-1 | `devops/project-scaffold` | DevOps Engineer | Repo skeleton (`backend/`, `frontend/`, `deploy/nginx/`, `clients/` placeholder), `docker-compose.yml` (nginx, backend, postgres `pgvector/pgvector:pg16`, redis), `.env.example`, `deploy/nginx/nginx.conf` (SSE buffering off), backend + frontend/nginx Dockerfiles, `Makefile`, CI workflow (`.github/workflows/ci.yml`), README quick start. NFRs: Docker deployment, reverse proxy/SSE, health endpoint, volumes. | Architecture | Done (merged `67c40a8`) |
| T1-BE-1 | `backend/auth-and-providers` | Backend Engineer | FastAPI core, SQLAlchemy + Alembic M1 schema, `/api/v1/health`, auth (setup, login, JWT access + rotated refresh, Argon2id, Redis rate limiting), admin user management + settings, tenant isolation, encrypted LLM providers (`openai`, `anthropic`, `xai`, `ollama`, `openai-compatible`) with masked keys + Test Connection, unit/integration tests. AC-1.1–1.5, AC-2.1–2.3. | T1-DEVOPS-1 (scaffold) | Done (merged `f8254dc`) |
| T1-BE-2 | `backend/bots-chat-files` | Backend Engineer | Bots CRUD + default bot + duplicate + delete/archive choice; conversations CRUD + search + per-conversation model override; SSE streaming chat + Redis cancellation (stop) + re-attach stream; file upload/validation/extraction/vision/download with per-user storage; tests. AC-2.4, AC-3.1–3.3, AC-4.1–4.5, AC-5.1–5.4. | T1-BE-1 | Done (merged `cdb56b5`) |
| T1-FE-1 | `frontend/pwa-core-chat` | Frontend Engineer | Vite React TS PWA (`manifest.webmanifest`, service worker, icons); setup/login/token refresh; responsive mobile drawer + desktop multi-pane layout; light/dark theme; reconnect banner + catch-up; Admin, Providers, Bots, Chat and File Upload UI; SSE streaming + Stop button; Markdown + syntax highlighting + copy; collapsible tool-call cards; component tests. AC-1.1–6.4. | T1-DEVOPS-1; API contract in `docs/architecture.md` §6 (mock until T1-BE-1/T1-BE-2 land) | Done (merged `2ab10ad`) |
| T1-QA-1 | `qa/m1-test-plan-and-suite` | QA Engineer | M1 test plan (`docs/test-plan-m1.md`) mapped to AC-1.1–6.4 + NFRs; automated API + cross-user isolation tests; E2E and PWA installability verification (Chrome/Edge, Android + desktop viewports); final M1 pass/fail verdict. | Test plan: none. Execution: T1-DEVOPS-1, T1-BE-1, T1-BE-2, T1-FE-1 | Done — PASS (merged `e74dc2c` & `56c3cde`) |

Suggested order: T1-DEVOPS-1 first; T1-BE-1 and T1-FE-1 (against the documented contract) in parallel; T1-BE-2 after T1-BE-1; QA writes the test plan in parallel and executes once features are merged.

## Milestone 2 — Agentic Capabilities: Planned Tasks

| Task ID | Owner | Scope / ACs |
| :--- | :--- | :--- |
| M2-BE-1 Memory | Backend Engineer | `memories` table (pgvector + full-text), `memory_save`/`memory_search`/`memory_delete`, auto-injection with budget, memory API. AC-7.1–7.4 |
| M2-DEVOPS-1 / M2-BE-2 Sandbox & Tools | DevOps Engineer + Backend Engineer | Sandbox image, restricted socket proxy, per-user non-root sandbox runner, `shell_exec`/`file_read`/`file_write`/`file_list`, approval policies + approve/deny flow, output capture/truncation. AC-8.1–8.5 |
| M2-BE-3 Web Search/Fetch | Backend Engineer | `web_search` (optional SearXNG profile, Brave/Tavily/Serper), `web_fetch` with SSRF protection, citations. AC-9.1–9.3 |
| M2-BE-4 Routines | Backend Engineer | Routines CRUD, scheduler with advisory locks, run history, restart persistence. AC-10.1–10.4 |
| M2-BE-5 MCP | Backend Engineer | MCP server registration (HTTP/SSE, Admin-gated stdio), encrypted secrets, tool discovery/cache, invocation, failure isolation. AC-11.1–11.4 |
| M2-FE-1 Agentic UI | Frontend Engineer | Memory management view, approval cards, routines UI, MCP settings, tool-call cards wired to live tool events. AC-7.4, AC-8.4, AC-10.1, AC-11.2 |
| M2-QA-1 M2 Verification | QA Engineer | M2 test plan and verification against AC-7.1–11.4, incl. sandbox isolation and SSRF tests. |

## Milestone 3 — Native Clients (P1): Planned
- Flutter Android app (APK), then Windows desktop (MSIX/EXE), same `/api/v1` contract. AC-12.1–12.3

## Milestones
- **Milestone 1 (P0):** Core Platform & PWA MVP (Auth, Multi-user, Cloud+Local LLMs, Custom Bots, Streaming Chat, File Uploads, Docker, PWA) — **DONE (QA PASS, 2026-12-26)**
- **Milestone 2 (P0):** Agentic Capabilities (Persistent Memory, Sandboxed Shell/Tools, Web Search/Fetch, Scheduled Routines, MCP Integrations)
- **Milestone 3 (P1):** Native Clients (Android first, then Windows Desktop)

## Notes
- 2026-12-25: Merged `devops/project-scaffold` (`67c40a8`) and `qa/m1-test-plan-and-suite` (`95c5b31`) into `main`. Nginx default `client_max_body_size` raised from 26m to 28m. M1 edge-case rulings recorded in `docs/architecture.md` §13. `T1-BE-1` works in `/workspace/projects/anybot-be` on `backend/auth-and-providers`; `T1-FE-1` works in `/workspace/projects/anybot-fe` on `frontend/pwa-core-chat`.
- 2026-12-25: Reviewed and merged `backend/auth-and-providers` (`f8254dc`, T1-BE-1) into `main`; ruff clean, 24 pytest passed. Aligned `.env.example` `AUTH_RATE_LIMIT_WINDOW_SECONDS` to `60` (10 req/min per §13). T1-BE-2 starts in `/workspace/projects/anybot-be` on `backend/bots-chat-files`.
- 2026-12-25: Reviewed and merged `frontend/pwa-core-chat` (`2ab10ad`, T1-FE-1) into `main`; tsc, ESLint, vitest (17 passed) and production build passed; PWA service worker keeps `/api/` network-only and Markdown rendering skips raw HTML.
- 2026-12-25: Reviewed and merged `backend/bots-chat-files` (`cdb56b5`, T1-BE-2) into `main`; ruff clean, 35 pytest passed (SQLite + fakeredis). Chat/stream/stop/file routes and `avatar_icon`, `provider_id_override`, `model_id_override`, `status="stopped"`, embedded `files` match the frontend; `/auth/refresh` with a `{}` body falls back to the `anybot_refresh_token` cookie. Contract mismatch found (from T1-BE-1): `GET /api/v1/providers`, `GET /api/v1/providers/{id}/models` and `GET /api/v1/admin/users` return wrapped objects (`{items,...}` / `{models,...}`) while the frontend expects bare arrays. Needs a fix before QA Phase 2 sign-off. Also noted: `FileOut` exposes `storage_path`.
- 2026-12-25: Reviewed and merged `backend/m1-contract-fixes` (`aa0234b`, T1-BE-FIX-1) into `main` (`c2ab8c9`): unwrapped `/providers`, `/providers/{id}/models`, `/admin/users` to bare arrays and removed `storage_path` from `FileOut`; 35/35 pytest + ruff clean. Kicking off QA Phase 2 (`T1-QA-1`).
- 2026-12-26: Merged `qa/m1-test-suite` (`e74dc2c`), `backend/m1-qa-fixes` (`85b1638`, T1-BE-FIX-2: BUG-001, BUG-002, constraint naming; 36/36 pytest + ruff clean), and `frontend/m1-qa-fixes` (`d150148`, T1-FE-FIX-1: BUG-003–006; 48/48 vitest + typecheck/lint/build clean) into `main`. Starting QA M1 re-verification on clean Postgres 16 Docker Compose stack.
- 2026-12-26: QA M1 re-verification **PASS** (`56c3cde`, `docs/qa-report-m1.md`): clean Postgres 16 Docker Compose startup, 36/36 backend pytest, 48/48 frontend vitest, 15/15 live API/security tests, 18/18 Playwright E2E/PWA tests; all 6 bugs (`BUG-001`–`BUG-006`) verified fixed. Tagged `v0.1.0-m1`.
- 2026-12-26: Milestone 2 implementation merged to `main`: `M2-QA-1` Phase 1 (`ad3d9c8`, 285-case test plan + §14 rulings), `M2-FE-1` (`e74042c`, 58/58 vitest), `M2-DEVOPS-1` (`bc4785d`, `anybot-sandbox` + restricted `docker-proxy` + SearXNG), `M2-BE-1` (`7b859d2`, schema/5-adapter tool loop/memory/approvals/web), and `M2-BE-2` (`c182ac2`, routines + MCP + FE enum alignment; 78/78 pytest + ruff clean). Only `backend/app/services/sandbox.py` remains pending user go-ahead after Auto-review card expiry, then M2 QA Phase 2 runs.
- 2026-12-26: Merged `backend/m2-sandbox` (`aeb8750`, `sandbox.py` + 11 tests; 89/89 pytest + ruff clean) into `main`. All Milestone 2 implementation is now on `main`; kicking off `M2-QA-1` Phase 2 full-stack verification.
