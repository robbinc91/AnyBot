# AnyBot — Architecture Decision Records

**Project:** `anybot` (AnyBot)
**Owner:** Tech Lead
**Last Updated:** 2026-12-25

Each record: context, decision, consequences. Related design detail lives in [`architecture.md`](architecture.md).

---

## ADR-001: Python 3.12 + FastAPI for Backend API & Agent Runtime

**Status:** Accepted

**Context:** AnyBot needs an async API that streams LLM responses, orchestrates tool calls (M2), talks to several LLM providers, MCP servers and a scheduler, and exposes an OpenAPI contract for the PWA and native clients. The user's background and the AI/agent ecosystem are Python-heavy (official MCP SDK, PDF/text extraction, HTML-to-Markdown libraries).

**Decision:** Build the backend and agent runtime in Python 3.12 with FastAPI (async), Pydantic v2, SQLAlchemy 2.0 async (asyncpg) and Alembic migrations. OpenAPI is served at `/api/v1/openapi.json`.

**Consequences:**
- Native async streaming (SSE via `StreamingResponse`), automatic OpenAPI docs, strong request validation.
- Direct access to the MCP SDK and document-processing libraries for M2.
- CPU-bound work (PDF extraction) runs in a thread pool; horizontal scaling uses multiple uvicorn workers, which is why cross-worker signals (cancel, approvals) go through Redis.

---

## ADR-002: PostgreSQL 16 (with pgvector) + Redis 7 for Persistence, Rate Limiting, and Stream Control

**Status:** Accepted

**Context:** Multi-user relational data with strict isolation, JSONB tool-call records, reliable scheduling with locking (M2), semantic + full-text memory search (M2), plus ephemeral coordination: auth rate limits, stream cancellation, approval pause/resume.

**Decision:** PostgreSQL 16 via the `pgvector/pgvector:pg16` image is the system of record (relational tables, JSONB, advisory locks, `vector` + `tsvector` search). Redis 7 handles auth rate limiting, SSE cancellation signals (`POST .../stop`), and M2 tool-approval pub/sub and short-lived caches.

**Consequences:**
- One database covers relational, JSON and vector needs; no separate vector DB.
- Redis loss degrades rate limiting (falls back to an in-process limiter) and cancellation, but never loses durable data.
- Two stateful services to back up/operate; only Postgres, uploads and workspaces need backups.

---

## ADR-003: Server-Sent Events (SSE) over WebSockets for Chat Streaming & Tool Events

**Status:** Accepted

**Context:** Chat is mostly server→client streaming of tokens and tool events; client→server actions (send message, stop, approve) are discrete requests. The stack must work through Nginx and TLS proxies and be easy to consume from Flutter.

**Decision:** Use SSE over HTTP for streaming (`POST /api/v1/conversations/{id}/messages` returns `text/event-stream`) with a fixed event schema: `message_start`, `token`, `tool_call_start`, `tool_approval_required`, `tool_call_result`, `message_end`, `error`. Control actions use ordinary REST calls, including `POST /api/v1/conversations/{id}/messages/{message_id}/stop`. Clients read SSE with `fetch`/streamed HTTP so the `Authorization` header can be sent.

**Consequences:**
- Simpler than WebSockets: plain HTTP, standard auth, proxy-friendly, automatic ordering.
- Requires proxy buffering to be disabled (ADR-007) and heartbeats for idle connections.
- If bidirectional low-latency features (e.g. live voice, backlog) arrive later, WebSockets can be added without changing the REST contract.

---

## ADR-004: React + TypeScript + Vite + vite-plugin-pwa for Milestone 1 PWA

**Status:** Accepted

**Context:** M1 ships an installable PWA usable on Android and Windows before native clients exist, with responsive layouts, themes, Markdown rendering and streaming.

**Decision:** React 19 + TypeScript + Vite + Tailwind CSS, with `vite-plugin-pwa` (Workbox service worker, `manifest.webmanifest`, icons). TanStack Query for server state, Zustand for UI/session state, `react-markdown` + `remark-gfm` + syntax highlighting with one-click copy. The static build is served by Nginx.

**Consequences:**
- Fast builds, mature PWA tooling, large component ecosystem.
- Service worker caches only the app shell/static assets; `/api/` is network-only so chat data is never served stale.
- The PWA remains supported after M3 as the zero-install client.

---

## ADR-005: Flutter for Milestone 3 Native Android & Windows Desktop Clients

**Status:** Accepted

**Context:** The user wants a native Android app first, then a Windows desktop app, both connecting to the self-hosted server with the same feature set as the PWA.

**Decision:** Use Flutter with a single Dart codebase in `clients/`, targeting Android (signed APK) first and Windows (MSIX/EXE) second. Tokens are stored with `flutter_secure_storage` (Android Keystore / Windows Credential Manager); the server URL is configurable on the sign-in screen. Clients consume the exact same `/api/v1` REST + SSE contract.

**Consequences:**
- One codebase for both native platforms; consistent UI.
- Requires the Flutter/Android SDK (and a Windows build host for Windows packages) in CI/build environments.
- No backend changes are needed for M3 as long as the API contract stays stable.

---

## ADR-006: AES-256-GCM Encryption at Rest & Strict Row/Path Multi-Tenant Isolation

**Status:** Accepted

**Context:** Multiple users share one private server. LLM API keys and MCP credentials must be protected at rest, and no user may read or modify another user's data or files.

**Decision:**
- Passwords hashed with Argon2id; JWT access tokens (15 min) + rotated opaque refresh tokens (30 days) stored hashed in the DB.
- LLM API keys (and M2 MCP secrets) encrypted with AES-256-GCM using `MASTER_ENCRYPTION_KEY` from the environment, fresh nonce per value, row-bound associated data; API responses return only a masked hint (`sk-...1234`).
- Every query on user-owned data filters `user_id == current_user.id`; cross-user access returns `404` (role violations return `403`).
- Files stored under `/data/uploads/<user_id>/<file_id>_<sanitized_name>` and served only via an authenticated, ownership-checked endpoint; workspaces under `/data/workspaces/<user_id>`.
- Redis-backed rate limiting on `/api/v1/auth/login`, `/setup`, `/register`.

**Consequences:**
- A database dump alone does not reveal provider keys; the master key must be backed up separately.
- Isolation is enforced in the service/repository layer and verified by QA cross-user tests.
- Key rotation requires a re-encryption procedure (documented in the README).

---

## ADR-007: Nginx Reverse Proxy Entrypoint with SSE Buffering Disabled

**Status:** Accepted

**Context:** The stack needs a single entrypoint that serves the PWA and proxies the API, with token streaming that is not delayed by proxy buffering, and must run behind the user's TLS terminator (Caddy, Traefik, Tailscale, host Nginx).

**Decision:** Nginx is the compose entrypoint: serves the PWA static bundle with SPA fallback and proxies `/api/v1/*` to FastAPI with `proxy_buffering off`, `proxy_cache off`, `X-Accel-Buffering: no`, HTTP/1.1 and long read/send timeouts (3600 s). Only Nginx publishes a host port; TLS is terminated by the outer proxy, which must also disable buffering for SSE. The backend also sets `X-Accel-Buffering: no` on SSE responses.

**Consequences:**
- Tokens appear incrementally in clients behind the proxy.
- Simple, well-known configuration; TLS certificates stay outside the stack.
- Upload size limit enforced at Nginx (`client_max_body_size`) and in the backend.

---

## ADR-008: Isolated Non-Root Container Sandbox for Milestone 2 Shell/File Execution

**Status:** Accepted

**Context:** Bots will run shell commands, Python/Node scripts and file operations on the user's server. Execution must be isolated per user, resource-limited, and unable to reach the host, other users' data, or internal services by default.

**Decision:** Execute tools in per-user, non-root sandbox containers (`anybot-sandbox` image) with `--network=none` by default, CPU/memory/PID limits, execution timeout, read-only rootfs (+ `/tmp` tmpfs), `no-new-privileges`, all capabilities dropped, and a single writable mount: `/data/workspaces/<user_id>` → `/workspace`. The backend controls Docker through a restricted socket proxy rather than the raw socket. Execution is gated by per-bot approval policies with approve/deny cards.

**Consequences:**
- Strong isolation between users and from the host; resource abuse is bounded.
- Requires Docker API access via the socket proxy (documented security trade-off) and a sandbox image build.
- No network inside the sandbox by default; any future network access is an explicit Admin opt-in.
