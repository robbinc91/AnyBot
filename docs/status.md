# Project Status — AnyBot

**Current Phase:** Milestone 5 IN PROGRESS (Default Bot, Teams & Workflows). Milestone 4 `v0.4.0-m4` pushed to GitHub.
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

## Milestone 2 — Agentic Capabilities: Tasks

| Task ID | Branch | Owner | Scope / ACs | Status |
| :--- | :--- | :--- | :--- | :--- |
| M2-DEVOPS-1 | `devops/m2-sandbox-and-search` | DevOps Engineer | Hardened `anybot-sandbox` image (`10002:10001`), restricted `docker-proxy`, `workspaces-init` ACLs, `--profile search` SearXNG, `SANDBOX_MEMORY_MB` fix (`BUG-M2-004`). | Done (merged `bc4785d`, `a609f03`) |
| M2-BE-1 & M2-BE-2 & Sandbox | `backend/m2-*` | Backend Engineer | Alembic `0002`–`0003`, 5-adapter tool loop, persistent memory (PG FTS + pgvector), hardened Docker sandbox runner, approvals, `web_search` + SSRF-safe `web_fetch`, routines scheduler + bot tools, MCP HTTP/SSE + sandboxed Admin `stdio`, QA fixes (`BUG-M2-001`–`003`, `OBS-M2-01`). AC-7.1–11.4 | Done (merged `7b859d2`, `c182ac2`, `aeb8750`, `8603d73`) |
| M2-FE-1 | `frontend/m2-agentic-ui` | Frontend Engineer | `/memories`, `/routines`, `/mcp`, live SSE tool-call & Approve/Deny cards with output download, bot tool/policy controls, Admin M2 settings. AC-7.4, AC-8.4, AC-10.1, AC-11.2 | Done (merged `e74042c`) |
| M2-QA-1 | `qa/m2-test-plan`, `qa/m2-test-suite`, `qa/m2-reverify` | QA Engineer | 285-case M2 test plan (`docs/test-plan-m2.md`), live Postgres 16 Compose + sandbox/SSRF/MCP/E2E suite (`docs/qa-report-m2.md`), M1 regression gate. | Done — PASS (merged `ad3d9c8`, `23716c2`, `9b2c3c4`) |

## Milestone 3 — Native Clients (P1): Tasks

| Task ID | Branch | Owner | Scope / ACs | Status |
| :--- | :--- | :--- | :--- | :--- |
| M3-PM-1 | `pm/m3-requirements` | Product Manager | Expanded §4.12 (`AC-12.1`–`AC-12.14`) and promoted Multi-Bot Collaboration to Milestone 4. | Done (merged) |
| M3-BE-AUDIT | `main` | Backend Engineer | Verified cookie-less `/api/v1` auth, JSON `refresh_token`, SSE, files (`/content`), and `/approvals` readiness (zero gaps). | Done |
| M3-DEVOPS-1 | `devops/m3-flutter-ci` | DevOps Engineer | Install Flutter 3.50.4 + JDK 17 + Android SDK on box; add Flutter CI (`.github/workflows/clients.yml`), Makefile targets, `clients/README.md`. AC-12.12, AC-12.14 | Done (merged) |
| M3-FE-1 | `frontend/m3-flutter-core-chat` | Frontend Engineer | Flutter app scaffold (`clients/anybot_app/`), server URL + health probe, OS secure storage + single-flight JSON refresh rotation, auth + `must_change_password`, SSE streaming + Stop + re-attach + reconnect banner, Markdown/code copy, files/vision, live tool-call & Approve/Deny cards, Android mobile UX + LAN cleartext + Share target. AC-12.1–12.5, AC-12.7–12.8, AC-12.11–12.12 | Done (merged `ff9b2b1`, 27/27 tests, APK built) |
| M3-FE-2 | `frontend/m3-flutter-parity-windows` | Frontend Engineer | Full M1+M2 management screens (Bots, Providers + Test Connection, Memories, Routines + run history, MCP, Admin panel) + Windows desktop adaptive multi-pane layout, drag-and-drop, keyboard shortcuts, and Windows packaging config. AC-12.6, AC-12.9–12.10, AC-12.13–12.14 | Done (merged `c985d56`, 38/38 tests, APK built) |
| M3-QA-1 | `qa/m3-test-plan`, `qa/m3-test-suite` | QA Engineer | M3 test plan (`docs/test-plan-m3.md`) mapped to `AC-12.1`–`AC-12.14`, Flutter unit/widget/integration tests against live Docker Compose backend, Android APK build & verification, Windows CI workflow review, final M3 pass/fail verdict. | Done — PASS (merged `adfbe2f`, `c509d1e`; 0 blockers) |

## Milestone 4 — Multi-Bot Collaboration (P1): Tasks

| Task ID | Branch | Owner | Scope / ACs | Status |
| :--- | :--- | :--- | :--- | :--- |
| M4-PM-1 | `pm/m4-requirements` | Product Manager | Detailed Milestone 4 requirements (`AC-13.1`–`AC-13.13`) in `docs/requirements.md` §4.13. | Done (merged) |
| M4-BE-1 | `backend/m4-multibot` | Backend Engineer | Alembic `0004`, `bot_delegations`, `conversation_participants`, `delegate_to_bot` + `list_collaborator_bots` with depth/cycle/timeout/approval guardrails, `/api/v1/rooms/*` CRUD + mention/round-robin/coordinator orchestrator + Redis Stop + attributed SSE, unit & integration tests. AC-13.1–13.10 | Done (merged) |
| M4-FE-1 | `frontend/m4-pwa-multibot` | Frontend Engineer | PWA (`frontend/`): Rooms CRUD/participants/routing UI, `@` mention autocomplete, bot-attributed streaming bubbles, Stop, room files/approvals, expandable delegation cards, Bot editor delegation settings, Vitest tests. AC-13.11 | Done (merged) |
| M4-FE-2 | `frontend/m4-flutter-multibot` | Frontend Engineer | Flutter (`clients/anybot_app/` — Android & Windows): Rooms CRUD/settings, `@` mention picker, bot-attributed streaming & re-attach, Stop, room files/approvals, delegation cards, Bot editor delegation settings, Flutter tests + release APK. AC-13.12 | Done (merged) |
| M4-QA-1 | `qa/m4-test-plan`, `qa/m4-test-suite` | QA Engineer | M4 test plan (`docs/test-plan-m4.md`) mapped to `AC-13.1`–`AC-13.13`, full-stack Postgres 16 + PWA + Flutter verification & M1–M3 regression gate. AC-13.13 | Done (QA PASS — `docs/qa-report-m4.md`) |

## Milestones
- **Milestone 1 (P0):** Core Platform & PWA MVP (Auth, Multi-user, Cloud+Local LLMs, Custom Bots, Streaming Chat, File Uploads, Docker, PWA) — **DONE (QA PASS, 2026-12-26)**
- **Milestone 2 (P0):** Agentic Capabilities (Persistent Memory, Sandboxed Shell/Tools, Web Search/Fetch, Scheduled Routines, MCP Integrations) — **DONE (QA PASS, 2026-12-26, `v0.2.0-m2`)**
- **Milestone 3 (P1):** Native Clients (Android APK + Windows Desktop) — **DONE (QA PASS, 2026-12-26, `v0.3.0-m3`)**
- **Milestone 4 (P1):** Multi-Bot Collaboration (1:1 Bot-to-Bot Messaging/Delegation + Multi-Bot Group Rooms) — **IN PROGRESS**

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
- 2026-12-26: QA M2 initial run (`23716c2`) found 4 blockers (`BUG-M2-001`–`004`) + 1 observation (`OBS-M2-01`); fixed by DevOps (`a609f03`) and Backend (`8603d73`) and merged to `main` (`7173b20`).
- 2026-12-26: QA M2 re-verification **PASS** (`9b2c3c4`, `docs/qa-report-m2.md`): 98/98 backend pytest + ruff clean, 58/58 frontend vitest + build clean, L1 clean Postgres 16 Docker Compose & sandbox hardening PASS, L2 11/11 live API/tool/security PASS, L3 8/8 Playwright E2E PASS, L4 33/33 M1 regression gate PASS; 0 open blockers. Tagged `v0.2.0-m2`.
- 2026-12-26: Milestone 3 QA re-verification **PASS** (`c509d1e`, `docs/qa-report-m3.md`): `flutter analyze` 0 issues, 61/61 unit/widget tests, 10/10 live Postgres 16 API tests, 64.0 MB release Android APK verified, Windows multi-pane/shortcuts/MSIX CI verified, M1/M2 regression PASS (98/98 pytest, 58/58 Vitest); all 3 bugs (`BUG-M3-01`–`03`) + `OBS-M3-01` fixed. Tagged `v0.3.0-m3`.

## Milestone 5 — Default Bot, Teams & Workflows (P1): Tasks

| Task ID | Branch | Owner | Scope / ACs | Status |
| :--- | :--- | :--- | :--- | :--- |
| M5-PM-1 | `pm/m5-requirements` | Product Manager | Milestone 5 requirements (`AC-14.1`–`AC-14.15`) in `docs/requirements.md` §4.14. | Done (merged) |
| M5-BE-1 | `backend/m5-teams-workflows` | Backend Engineer | Alembic `0005`, default-bot protection and management tools, audit, workflows, leader routing. AC-14.1–14.13, 14.15 | Review fixes in progress |
| M5-FE-1 | `frontend/m5-pwa-teams` | Frontend Engineer | PWA default bot, leader, workflows, team timeline. AC-14.14–14.15 | Done (merged) |
| M5-FE-2 | `frontend/m5-flutter-teams` | Frontend Engineer | Flutter parity. AC-14.14–14.15 | Done (merged) |
| M5-QA-1 | `qa/m5-test-plan`, `qa/m5-test-suite` | QA Engineer | Test plan and verification. AC-14.1–14.15 | Phase 1 Done (plan merged); Phase 2 waits for M5-BE-1, M5-FE-1, M5-FE-2 |

User update preference for M5: report to the user only when Milestone 5 is done, unless a decision only the user can make blocks the work.
