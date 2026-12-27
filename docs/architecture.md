# AnyBot — System Architecture

**Project:** `anybot` (AnyBot)
**Status:** Approved for Milestone 1 implementation
**Owner:** Tech Lead
**Last Updated:** 2026-12-25
**Source requirements:** [`docs/requirements.md`](requirements.md) (AC-1.1 – AC-12.3, NFRs)
**Decisions:** [`docs/decisions.md`](decisions.md) (ADR-001 – ADR-008)

---

## 1. Overview

AnyBot is a self-hosted, multi-user AI assistant platform (inspired by Grok Bot) that runs on a private Linux server with Docker Compose. Users connect from an installable PWA (Milestone 1), then native Android and Windows clients (Milestone 3). It supports cloud LLM APIs and local model servers, custom bots, streaming chat, file uploads, and — in Milestone 2 — persistent memory, sandboxed shell/file tools, web search/fetch, scheduled routines and MCP integrations.

Design principles:

1. **API-first:** one versioned REST + SSE contract (`/api/v1`) consumed identically by the PWA, Android and Windows clients.
2. **Tenant isolation by construction:** every user-owned row carries `user_id`; every query is scoped to the authenticated user; files and workspaces live in per-user directories.
3. **Provider-agnostic LLM layer:** a single async adapter interface hides OpenAI, Anthropic, xAI, Ollama and generic OpenAI-compatible servers.
4. **Streaming-friendly:** SSE end-to-end, with proxy buffering disabled and cancellation via Redis.
5. **Secure defaults:** Argon2id, short-lived JWTs with rotated refresh tokens, AES-256-GCM encryption of secrets at rest, auth rate limiting, non-root containers, SSRF blocking.

### 1.1 Milestones

| Milestone | Scope | Architecture sections |
| :--- | :--- | :--- |
| **M1 — Core Platform & PWA MVP** | Auth & multi-user isolation, LLM providers, custom bots, streaming chat, file uploads, Docker deployment, PWA | §2–§9, §11 |
| **M2 — Agentic Capabilities** | Persistent memory, sandboxed shell/file tools + approvals, web search/fetch, scheduled routines, MCP | §6.2, §10 |
| **M3 — Native Clients** | Flutter Android app (APK), then Windows desktop (MSIX/EXE) | §2.1, §8.2 |

---

## 2. High-Level Architecture

```mermaid
flowchart LR
  subgraph Clients
    PWA["PWA<br/>React 19 + TS + Vite<br/>(M1)"]
    AND["Android app<br/>Flutter (M3)"]
    WIN["Windows app<br/>Flutter (M3)"]
  end

  EDGE["Optional TLS edge<br/>Caddy / Traefik / Tailscale / host Nginx"]

  subgraph DockerCompose["Docker Compose stack (Linux server)"]
    NGINX["nginx<br/>serves PWA bundle<br/>proxies /api/v1/* (SSE: buffering off)"]
    API["backend<br/>Python 3.12 + FastAPI<br/>API + Agent Runtime + Scheduler (M2)"]
    PG[("postgres<br/>PostgreSQL 16 + pgvector")]
    REDIS[("redis<br/>Redis 7<br/>rate limits, cancel signals, approval pub/sub")]
    SEARX["searxng (optional, --profile search, M2)"]
    SANDBOX["per-user sandbox containers<br/>non-root, --network=none (M2)"]
    MCP["external / stdio MCP servers (M2)"]
  end

  LLM["LLM providers<br/>OpenAI / Anthropic / xAI / Ollama / vLLM / OpenAI-compatible"]
  SEARCHAPI["Search APIs<br/>Brave / Tavily / Serper (M2)"]

  PWA -->|HTTPS| EDGE
  AND -->|HTTPS| EDGE
  WIN -->|HTTPS| EDGE
  EDGE --> NGINX
  PWA -.->|direct LAN| NGINX
  NGINX -->|"/api/v1"| API
  API --> PG
  API --> REDIS
  API --> LLM
  API --> SEARX
  API --> SEARCHAPI
  API -->|Docker API via socket proxy| SANDBOX
  API --> MCP
```

ASCII view:

```
 [PWA] [Android/Flutter] [Windows/Flutter]
            |  HTTPS (REST + SSE, /api/v1)
            v
   (optional TLS edge: Caddy / Traefik / Tailscale / host Nginx)
            |
            v
   +--------------------+   /          -> PWA static bundle (SPA fallback)
   | nginx (entrypoint) |   /api/v1/*  -> backend:8000 (proxy_buffering off)
   +--------------------+
            |
            v
   +--------------------------------------------------------------+
   | backend: FastAPI (async)                                     |
   |  routers -> services -> repositories (tenant-scoped)         |
   |  Agent Runtime: context builder, LLM adapters, tool loop     |
   |  M2: tool registry, approval manager, scheduler, MCP client  |
   +----+----------------+------------------+---------------------+
        |                |                  |
        v                v                  v
  +-----------+    +-----------+     +----------------------+
  | PostgreSQL|    |  Redis 7  |     | LLM providers (HTTP) |
  | 16+vector |    | limits,   |     | OpenAI/Anthropic/xAI |
  |           |    | cancel,   |     | Ollama/vLLM/compat   |
  +-----------+    | pub/sub   |     +----------------------+
                   +-----------+
   volumes: pgdata, uploads (/data/uploads/<user_id>), workspaces (/data/workspaces/<user_id>)
   M2: searxng (optional), per-user sandbox containers
```

### 2.1 Components

| Component | Technology | Responsibility | Milestone |
| :--- | :--- | :--- | :--- |
| **Reverse proxy / entrypoint** | **Nginx** (alpine image) | Serves the built PWA static bundle with SPA fallback; proxies `/api/v1/*` to FastAPI with `proxy_buffering off`, response header `X-Accel-Buffering: no`, `proxy_http_version 1.1`, long `proxy_read_timeout`/`proxy_send_timeout` (3600s) for SSE, `client_max_body_size 28m` (upload limit + overhead). Publishes host port (default `8080`). TLS-ready: serves plain HTTP internally and sits behind Caddy / Traefik / Tailscale Serve / host Nginx, which terminate TLS. Forwards `X-Forwarded-For` / `X-Forwarded-Proto`. | M1 |
| **Backend API & Agent Runtime** | **Python 3.12 + FastAPI** (uvicorn), async, **Pydantic v2**, OpenAPI at `/api/v1/openapi.json` (Swagger UI `/api/v1/docs`), **SQLAlchemy 2.0 async** (asyncpg) + **Alembic** | REST endpoints, auth, tenant scoping, chat orchestration, SSE streaming, provider adapters, file handling; in M2 the tool loop, approvals, memory, scheduler and MCP client. | M1/M2 |
| **Database** | **PostgreSQL 16** (`pgvector/pgvector:pg16`) | Relational data, JSONB tool calls/metadata, advisory locks (setup race, routine overlap), M2 semantic memory (`vector`) + full-text search (`tsvector`). | M1/M2 |
| **Cache & stream control** | **Redis 7** | Auth rate limiting (sliding window), SSE cancellation signals for `POST .../stop` (key + pub/sub), M2 tool-approval pause/resume pub/sub, short-lived caches (model lists, MCP tool schemas). | M1/M2 |
| **Frontend PWA** | **React 19 + TypeScript + Vite + Tailwind CSS + vite-plugin-pwa** (Workbox service worker, `manifest.webmanifest`, icons), TanStack Query (server state), Zustand (UI/session state), `react-markdown` + `remark-gfm` + syntax highlighting + one-click copy | Installable responsive web client: auth, admin, providers, bots, chat, files. Built at image build time; static output copied into the Nginx image. | M1 |
| **Native clients** | **Flutter** (single Dart codebase) | Android APK first, then Windows MSIX/EXE. `flutter_secure_storage` (Android Keystore / Windows Credential Manager) for tokens; configurable server URL; consumes the exact same `/api/v1` REST + SSE contract. | M3 |
| **Sandbox runner** | Per-user isolated non-root containers (`anybot-sandbox` image with bash, Python, Node) | Executes `shell_exec` / `file_*` with `--network=none` by default, CPU/memory/PID/timeout caps, read-only rootfs, writable mount strictly to `/data/workspaces/<user_id>`. | M2 |
| **Web search** | Optional `searxng` service in `docker-compose.yml` (`--profile search`) + pluggable Brave/Tavily/Serper adapters; `web_fetch` with strict SSRF IP/DNS blocking | `web_search` / `web_fetch` tools. | M2 |

### 2.2 Backend internal layering

```
backend/app/
  main.py        FastAPI app factory, lifespan (DB pool, Redis), CORS, error handlers
  core/          config (pydantic-settings), security (Argon2id, JWT), crypto (AES-256-GCM), rate_limit, logging
  db/            engine/session, base, Alembic env + versions/
  models/        SQLAlchemy ORM models
  schemas/       Pydantic request/response models
  api/v1/        routers: health, auth, users, admin, providers, bots, conversations, messages (SSE), files;
                 (M2) memories, approvals, routines, mcp
  services/      auth, users, providers, bots, conversations, chat (agent runtime), files, extraction
  llm/           base adapter interface + openai, anthropic, xai, ollama, openai_compatible adapters, registry
  storage/       upload path helpers, filename sanitization
  tools/         (M2) tool registry, memory, sandbox, web, routines, mcp
  workers/       (M2) scheduler loop
```

Rules: routers never query user-owned rows directly — all reads/writes go through repository/service functions that take `current_user` and apply `user_id == current_user.id`. Secrets are decrypted only inside the LLM/MCP call path and never serialized into responses or logs.

---

## 3. Monorepo Layout

```
anybot/
├── docs/
│   ├── requirements.md
│   ├── architecture.md
│   ├── decisions.md
│   ├── status.md
│   ├── api.md                  # endpoint reference (kept in sync with OpenAPI)
│   └── test-plan-m1.md         # QA
├── backend/
│   ├── app/                    # see §2.2
│   ├── alembic.ini
│   ├── tests/                  # pytest + pytest-asyncio + httpx
│   ├── pyproject.toml
│   └── Dockerfile
├── frontend/
│   ├── src/                    # app, routes, features/{auth,admin,providers,bots,chat,files}, api + sse clients, stores
│   ├── public/                 # icons, manifest assets
│   ├── vite.config.ts          # vite-plugin-pwa config
│   ├── package.json
│   └── Dockerfile              # multi-stage: node build -> static assets
├── clients/                    # M3: Flutter project (android/, windows/, lib/)
├── deploy/
│   ├── nginx/
│   │   └── nginx.conf
│   └── sandbox/                # M2: sandbox image Dockerfile
├── docker-compose.yml
├── .env.example
├── .gitignore
├── Makefile
├── README.md
└── .github/workflows/ci.yml
```

Git workflow: one branch per task (`devops/project-scaffold`, `backend/auth-and-providers`, …), merged into `main` after Tech Lead review. Never force-push. No pushes to a remote without the user's approval.

---

## 4. Database Schema (PostgreSQL 16)

Conventions: UUID primary keys (`gen_random_uuid()`), `timestamptz` timestamps in UTC, `ON DELETE CASCADE` from `users` to owned rows, an index on every `user_id` FK and on `(user_id, updated_at)` for list views. `citext` extension for case-insensitive identifiers. Migrations are Alembic revisions; M1 revisions create only M1 tables, M2 adds its tables in new revisions (M1 revisions are never edited).

### 4.1 Milestone 1 tables

**`users`**
| Column | Type | Notes |
| :--- | :--- | :--- |
| id | uuid PK | |
| email | citext UNIQUE NOT NULL | login identifier |
| username | citext UNIQUE NOT NULL | login identifier |
| password_hash | text NOT NULL | Argon2id |
| role | text NOT NULL | `admin` \| `user` |
| is_active | boolean NOT NULL DEFAULT true | disabled users cannot log in; their refresh tokens are revoked |
| must_change_password | boolean NOT NULL DEFAULT false | set after an admin password reset |
| timezone | text NOT NULL DEFAULT 'UTC' | used by M2 routines |
| created_at, updated_at | timestamptz | |
| last_login_at | timestamptz NULL | |

**`refresh_tokens`**
| Column | Type | Notes |
| :--- | :--- | :--- |
| id | uuid PK | |
| user_id | uuid FK users ON DELETE CASCADE | indexed |
| token_hash | text UNIQUE NOT NULL | SHA-256 of the opaque refresh token |
| family_id | uuid NOT NULL | rotation family; reuse of a rotated token revokes the whole family |
| expires_at | timestamptz NOT NULL | 30 days |
| revoked_at | timestamptz NULL | |
| replaced_by | uuid NULL | next token in the rotation chain |
| user_agent | text NULL | |
| created_at | timestamptz | |

**`app_settings`** (server-wide key/value, Admin-managed)
| Column | Type | Notes |
| :--- | :--- | :--- |
| key | text PK | e.g. `allow_registration` (default false), `max_upload_bytes` (default 26214400), `default_provider_id`, `default_model_id`; M2: sandbox limits, memory budget |
| value | jsonb NOT NULL | |
| updated_at | timestamptz | |
| updated_by | uuid NULL FK users ON DELETE SET NULL | |

**`llm_providers`**
| Column | Type | Notes |
| :--- | :--- | :--- |
| id | uuid PK | |
| owner_user_id | uuid NULL FK users ON DELETE CASCADE | NULL = server-wide provider (Admin-managed); otherwise the owning user's personal provider |
| name | text NOT NULL | display name |
| type | text NOT NULL | `openai` \| `anthropic` \| `xai` \| `ollama` \| `openai-compatible` |
| base_url | text NULL | required for `ollama` and `openai-compatible`; optional override otherwise |
| api_key_ciphertext | bytea NULL | AES-256-GCM ciphertext (tag appended) |
| api_key_nonce | bytea NULL | 96-bit nonce |
| api_key_hint | text NULL | masked hint, e.g. `sk-...1234` |
| extra_config | jsonb NOT NULL DEFAULT '{}' | extra headers, timeouts, etc. |
| is_enabled | boolean NOT NULL DEFAULT true | |
| created_at, updated_at | timestamptz | |

Visibility: a user sees server-wide providers plus their own; only Admin mutates server-wide providers; users mutate only their own.

**`bots`**
| Column | Type | Notes |
| :--- | :--- | :--- |
| id | uuid PK | |
| user_id | uuid FK users ON DELETE CASCADE NOT NULL | owner |
| name | text NOT NULL | |
| description | text NULL | |
| avatar_icon | text NULL | emoji / icon name / uploaded image file id |
| system_prompt | text NOT NULL DEFAULT '' | |
| provider_id | uuid NULL FK llm_providers ON DELETE SET NULL | |
| model_id | text NULL | |
| temperature | real NOT NULL DEFAULT 0.7 | |
| enabled_tools | jsonb NOT NULL DEFAULT '{"memory":false,"shell":false,"web_search":false,"mcp_server_ids":[]}' | toggles (effective in M2) |
| execution_policy | text NOT NULL DEFAULT 'safe_reads_auto' | M2: `safe_reads_auto` \| `approve_every` \| `auto_all` |
| is_default | boolean NOT NULL DEFAULT false | auto-created general-purpose bot; partial unique index on `(user_id) WHERE is_default` |
| created_at, updated_at | timestamptz | |

**`conversations`**
| Column | Type | Notes |
| :--- | :--- | :--- |
| id | uuid PK | |
| user_id | uuid FK users ON DELETE CASCADE NOT NULL | owner |
| bot_id | uuid NULL FK bots ON DELETE SET NULL | NULL when the bot was deleted with "archive conversations" |
| title | text NOT NULL DEFAULT 'New conversation' | |
| provider_id_override | uuid NULL FK llm_providers ON DELETE SET NULL | per-conversation model override (AC-2.4) |
| model_id_override | text NULL | |
| is_archived | boolean NOT NULL DEFAULT false | |
| kind | text NOT NULL DEFAULT 'chat' | M2: `routine` for dedicated routine threads |
| last_message_at | timestamptz NULL | sorting |
| created_at, updated_at | timestamptz | |

**`messages`**
| Column | Type | Notes |
| :--- | :--- | :--- |
| id | uuid PK | |
| conversation_id | uuid FK conversations ON DELETE CASCADE | |
| user_id | uuid FK users ON DELETE CASCADE NOT NULL | denormalized for tenant filtering |
| role | text NOT NULL | `user` \| `assistant` \| `system` \| `tool` |
| content | text NOT NULL DEFAULT '' | partial content persisted periodically while streaming |
| status | text NOT NULL DEFAULT 'complete' | `pending` \| `streaming` \| `complete` \| `stopped` \| `error`; M2: `awaiting_approval` |
| tool_calls | jsonb NOT NULL DEFAULT '[]' | list of `{id, name, arguments, status, output, error, started_at, finished_at}` |
| provider_id | uuid NULL | provider actually used |
| model_id | text NULL | model actually used |
| usage | jsonb NULL | prompt/completion tokens |
| error | text NULL | |
| seq | bigint NOT NULL | increasing per conversation; ordering and reconnect catch-up; UNIQUE `(conversation_id, seq)` |
| created_at, updated_at | timestamptz | |

**`files`**
| Column | Type | Notes |
| :--- | :--- | :--- |
| id | uuid PK | |
| user_id | uuid FK users ON DELETE CASCADE NOT NULL | owner |
| conversation_id | uuid NULL FK conversations ON DELETE SET NULL | |
| message_id | uuid NULL FK messages ON DELETE SET NULL | attachment link |
| bot_id | uuid NULL FK bots ON DELETE SET NULL | bot-level uploads |
| original_name | text NOT NULL | |
| sanitized_name | text NOT NULL | |
| storage_path | text NOT NULL | relative to uploads root: `<user_id>/<file_id>_<sanitized_name>` |
| mime_type | text NOT NULL | detected server-side |
| size_bytes | bigint NOT NULL | |
| kind | text NOT NULL | `image` \| `document` \| `generated` |
| source | text NOT NULL DEFAULT 'upload' | `upload` \| `tool` (AC-5.3) |
| extracted_text | text NULL | extracted text for PDF/TXT/MD/CSV/JSON/code |
| sha256 | text NOT NULL | |
| created_at | timestamptz | |

### 4.2 Planned Milestone 2 tables (defined now so M1 migrations don't conflict)

**`memories`**: `id`, `user_id` FK, `bot_id` NULL FK (NULL = user-global scope, AC-7.1), `content` text, `embedding vector(n)` NULL (dimension per configured embedding model), `content_tsv` tsvector (generated), `source` (`tool` | `manual`), `source_conversation_id` NULL, `created_at`, `updated_at`. Indexes: HNSW on `embedding`, GIN on `content_tsv`, `(user_id, bot_id)`.

**`tool_approvals`**: `id`, `user_id` FK, `conversation_id` FK, `message_id` FK, `tool_call_id` text, `tool_name` text, `arguments` jsonb, `status` (`pending` | `approved` | `denied` | `expired`), `decided_at` NULL, `expires_at`, `created_at`.

**`routines`**: `id`, `user_id` FK, `bot_id` FK, `name`, `prompt` text, `schedule_type` (`cron` | `interval` | `once`), `cron_expr` NULL (5-field), `interval_seconds` NULL, `run_at` NULL, `timezone` text, `target_conversation_id` NULL FK, `delivery` (`existing` | `dedicated`), `is_paused` bool, `next_run_at` NULL, `last_run_at` NULL, `created_at`, `updated_at`.

**`routine_runs`**: `id`, `routine_id` FK CASCADE, `user_id` FK, `trigger` (`schedule` | `manual`), `status` (`running` | `success` | `failed` | `skipped`), `started_at`, `finished_at` NULL, `duration_ms` NULL, `output_summary` NULL, `conversation_id` NULL, `message_id` NULL, `error` NULL.

**`mcp_servers`**: `id`, `owner_user_id` NULL FK (NULL = Admin shared server), `name`, `transport` (`streamable-http` | `sse` | `stdio`), `url` NULL, `command` NULL, `args` jsonb, `secrets_ciphertext` bytea NULL, `secrets_nonce` bytea NULL (encrypted headers/env), `is_enabled` bool, `cached_tools` jsonb, `tools_cached_at` NULL, `last_error` NULL, `created_at`, `updated_at`.

---

## 5. Security & Multi-User Isolation

### 5.1 Authentication (AC-1.1 – AC-1.4)
- **Password hashing:** Argon2id (`argon2-cffi`); plaintext passwords are never logged or returned (AC-1.3). Minimum length 8.
- **First launch (AC-1.1):** while `users` is empty, `GET /api/v1/auth/setup-status` returns `needs_setup: true` and `POST /api/v1/auth/setup` creates the first Admin. Setup runs in a transaction holding `pg_advisory_xact_lock(<setup key>)` and re-checks the user count, so concurrent setup calls cannot create two admins. Alternatively, if `ADMIN_EMAIL` / `ADMIN_USERNAME` / `ADMIN_PASSWORD` are set and no users exist, the backend seeds the Admin at startup.
- **Tokens (AC-1.2):** short-lived JWT access tokens (HS256, 15 min; claims `sub`, `role`, `exp`, `iat`, `jti`) signed with `JWT_SECRET`; opaque refresh tokens (256-bit random, 30 days) stored only as SHA-256 hashes in `refresh_tokens`. Each refresh rotates the token; presenting an already-rotated token revokes its family. Logout revokes the presented refresh token. Disabling a user or resetting their password revokes all their refresh tokens. Tokens are returned in JSON bodies so browser/PWA and native clients use them identically.
- **Registration (AC-1.4):** `POST /api/v1/auth/register` works only when `app_settings.allow_registration = true` (default false); otherwise `403`. Admin creates users directly.
- **Rate limiting:** Redis sliding-window limits on `/api/v1/auth/login`, `/api/v1/auth/setup`, `/api/v1/auth/register` (default 10 attempts / 5 min per IP + identifier; `429` with `Retry-After`). If Redis is unavailable, auth falls back to a conservative in-process limiter rather than failing open.

### 5.2 Authorization & tenant isolation (AC-1.5, AC-5.4)
- The `get_current_user` dependency validates the JWT and loads an active user on every protected endpoint.
- Every query on user-owned tables filters `user_id == current_user.id`. Accessing another user's bots, conversations, messages, files (and in M2 memories, routines, MCP configs) returns `404` (indistinguishable from non-existent), satisfying "403 or 404". `403` is used for role violations (non-admin calling admin endpoints) and disabled features.
- Providers: users may read server-wide providers and their own; writing server-wide providers requires Admin.
- Admin endpoints manage accounts only; they do not expose other users' chats, files or memories.
- Uploaded files are stored at `/data/uploads/<user_id>/<file_id>_<sanitized_name>` (uploads volume). Names are sanitized (basename only, Unicode-normalized, restricted to `[A-Za-z0-9._-]`, length-limited). Files are streamed only through the authenticated endpoint `GET /api/v1/files/{id}/content` after an ownership check; Nginx never serves `/data` statically.
- Workspaces (M2): `/data/workspaces/<user_id>`, mounted only into that user's sandbox containers.

### 5.3 Encryption at rest (AC-2.2, NFR Security)
- AES-256-GCM via `cryptography`. `MASTER_ENCRYPTION_KEY` (env, base64-encoded 32 bytes) is the key; each secret gets a fresh 96-bit nonce; associated data binds the ciphertext to table + row id to prevent swapping ciphertexts between rows.
- Applied to `llm_providers.api_key_*` and, in M2, `mcp_servers.secrets_*`.
- API responses never include keys; they return `api_key_hint` only (`sk-...1234`; keys shorter than 8 characters are fully masked). Updating a provider without sending `api_key` keeps the stored key.
- Startup fails fast if `MASTER_ENCRYPTION_KEY` or `JWT_SECRET` is missing or invalid. Key rotation (decrypt with old key, re-encrypt with new) is documented in the README.

### 5.4 Other hardening
- Containers run as non-root where possible; the backend has no direct Docker socket access (M2 uses a restricted socket proxy).
- Upload validation: size limit (`max_upload_bytes`, default 25 MB), MIME sniffing + extension allow-list (PNG/JPG/WEBP, PDF, TXT, MD, CSV, JSON, common code files).
- CORS: same-origin via Nginx for the PWA; configurable `CORS_ORIGINS` for development and native clients.
- Logs never contain passwords, tokens, API keys or decrypted secrets.
- SSRF protection for `web_fetch` and remote MCP URLs (M2, §10.4).

---

## 6. REST + SSE API Contract (`/api/v1`)

JSON throughout. Errors: `{"detail": "...", "code": "..."}` with standard HTTP codes (`400`, `401`, `403`, `404`, `409`, `413`, `422`, `429`). List endpoints support `limit` + `offset`/`cursor`. OpenAPI document: `GET /api/v1/openapi.json`.

### 6.1 Milestone 1 endpoints

| Method | Path | Auth | Summary | ACs |
| :--- | :--- | :--- | :--- | :--- |
| GET | `/api/v1/health` | none | Liveness/readiness: checks DB and Redis; `{"status":"ok","db":"ok","redis":"ok","version":"..."}` | NFR |
| GET | `/api/v1/auth/setup-status` | none | `{"needs_setup": bool, "allow_registration": bool}` | AC-1.1, AC-1.4 |
| POST | `/api/v1/auth/setup` | none (only while zero users) | Create first Admin; returns token pair; `409` if already set up | AC-1.1 |
| POST | `/api/v1/auth/login` | none | `{login, password}` (email or username) → `{access_token, refresh_token, token_type, expires_in, user}` | AC-1.2 |
| POST | `/api/v1/auth/refresh` | refresh token | Rotate refresh token, return new pair | AC-1.2 |
| POST | `/api/v1/auth/logout` | refresh token | Revoke refresh token | AC-1.2 |
| POST | `/api/v1/auth/register` | none (if enabled) | Self-registration; `403` when disabled | AC-1.4 |
| GET | `/api/v1/users/me` | user | Current profile | AC-1.2 |
| PATCH | `/api/v1/users/me` | user | Update profile / change own password / timezone | AC-1.2 |
| GET | `/api/v1/admin/users` | admin | List users | AC-1.4 |
| POST | `/api/v1/admin/users` | admin | Create user (`email, username, password, role`) | AC-1.4 |
| PATCH | `/api/v1/admin/users/{user_id}` | admin | Disable/enable, change role | AC-1.4 |
| POST | `/api/v1/admin/users/{user_id}/reset-password` | admin | Set a new password; revokes the user's refresh tokens | AC-1.4 |
| GET | `/api/v1/admin/settings` | admin | Server settings (registration flag, upload limit, defaults) | AC-1.4, AC-5.1 |
| PATCH | `/api/v1/admin/settings` | admin | Update server settings | AC-1.4, AC-5.1 |
| GET | `/api/v1/admin/health` | admin | Detailed system health (versions, counts) | Admin role |
| GET | `/api/v1/providers` | user | List visible providers (server-wide + own), keys masked | AC-2.1, AC-2.2 |
| POST | `/api/v1/providers` | user (server-wide: admin) | Create provider `{name, type, base_url?, api_key?, scope, extra_config?}` | AC-2.1, AC-2.2 |
| GET | `/api/v1/providers/{provider_id}` | user | Provider detail, masked key | AC-2.2 |
| PATCH | `/api/v1/providers/{provider_id}` | owner/admin | Update provider (omit `api_key` to keep the stored key) | AC-2.1, AC-2.2 |
| DELETE | `/api/v1/providers/{provider_id}` | owner/admin | Delete provider | AC-2.1 |
| POST | `/api/v1/providers/{provider_id}/test` | user | Test Connection → `{ok, models:[{id, name}], latency_ms}` or `{ok:false, error}` | AC-2.3 |
| GET | `/api/v1/providers/{provider_id}/models` | user | List models (cached briefly) | AC-2.3 |
| POST | `/api/v1/providers/test` | user | Test an unsaved provider config before creating it | AC-2.3 |
| GET | `/api/v1/bots` | user | List own bots | AC-3.1 |
| POST | `/api/v1/bots` | user | Create bot | AC-3.1 |
| GET | `/api/v1/bots/{bot_id}` | owner | Bot detail | AC-3.1 |
| PATCH | `/api/v1/bots/{bot_id}` | owner | Edit bot (incl. `provider_id`, `model_id`) | AC-2.4, AC-3.1 |
| POST | `/api/v1/bots/{bot_id}/duplicate` | owner | Duplicate bot ("<name> (copy)") | AC-3.1 |
| DELETE | `/api/v1/bots/{bot_id}?conversations=delete\|archive` | owner | Delete bot; delete its conversations or archive them (`bot_id` → NULL, `is_archived = true`). UI asks for confirmation | AC-3.3 |
| GET | `/api/v1/conversations?bot_id=&q=&archived=` | user | List/search own conversations (title + message content) | AC-4.1 |
| POST | `/api/v1/conversations` | user | Create conversation `{bot_id, title?}` | AC-4.1 |
| GET | `/api/v1/conversations/{conversation_id}` | owner | Conversation detail | AC-4.1 |
| PATCH | `/api/v1/conversations/{conversation_id}` | owner | Rename, archive/unarchive, set/clear model override `{provider_id_override, model_id_override}` | AC-2.4, AC-4.1 |
| DELETE | `/api/v1/conversations/{conversation_id}` | owner | Delete conversation | AC-4.1 |
| GET | `/api/v1/conversations/{conversation_id}/messages?after_seq=&limit=` | owner | Message history (also used for reconnect catch-up) | AC-4.5, AC-6.4 |
| POST | `/api/v1/conversations/{conversation_id}/messages` | owner | Send `{content, file_ids?}`; responds `text/event-stream` with the assistant reply | AC-4.2, AC-5.1 |
| POST | `/api/v1/conversations/{conversation_id}/messages/{message_id}/stop` | owner | Stop generating: sets the Redis cancel flag; the stream ends with `message_end` `finish_reason: "stopped"` | AC-4.2 |
| GET | `/api/v1/conversations/{conversation_id}/stream?after_seq=` | owner | Re-attach after reconnect: replays the persisted assistant content, then continues live if still streaming | AC-6.4 |
| POST | `/api/v1/files` | user | Multipart upload (`file`, optional `conversation_id`, `bot_id`) → file metadata | AC-5.1, AC-5.2 |
| GET | `/api/v1/files?conversation_id=` | user | List own files | AC-5.4 |
| GET | `/api/v1/files/{file_id}` | owner | File metadata | AC-5.4 |
| GET | `/api/v1/files/{file_id}/content` | owner | Stream file bytes (download, or inline for images) | AC-5.3, AC-5.4 |
| DELETE | `/api/v1/files/{file_id}` | owner | Delete file | AC-5.4 |

The default bot (AC-3.2) is created in the same transaction as user creation (setup, admin create, register, env seed).

### 6.2 Planned Milestone 2 endpoints (contract reserved)

| Method | Path | Summary | ACs |
| :--- | :--- | :--- | :--- |
| GET / POST | `/api/v1/memories?scope=&bot_id=&q=` | List/search/add memories | AC-7.1, AC-7.4 |
| GET / PATCH / DELETE | `/api/v1/memories/{memory_id}` | Read/edit/delete a memory | AC-7.4 |
| GET | `/api/v1/approvals?status=pending` | Pending tool approvals | AC-8.4 |
| POST | `/api/v1/approvals/{approval_id}/approve` and `/deny` | Resolve an approval; resumes the paused tool loop | AC-8.4 |
| GET / POST | `/api/v1/routines` | List/create routines | AC-10.1 |
| GET / PATCH / DELETE | `/api/v1/routines/{routine_id}` | Read/edit/delete a routine | AC-10.1 |
| POST | `/api/v1/routines/{routine_id}/pause`, `/resume`, `/run` | Pause, resume, run now | AC-10.1 |
| GET | `/api/v1/routines/{routine_id}/runs` | Run history | AC-10.3 |
| GET / POST | `/api/v1/mcp/servers` | List/register MCP servers | AC-11.1 |
| GET / PATCH / DELETE | `/api/v1/mcp/servers/{server_id}` | Manage an MCP server | AC-11.1 |
| POST | `/api/v1/mcp/servers/{server_id}/refresh` | Re-discover tools | AC-11.2 |
| GET | `/api/v1/mcp/servers/{server_id}/tools` | Cached tool schemas | AC-11.2 |

### 6.3 SSE event schema

`POST /api/v1/conversations/{id}/messages` returns `Content-Type: text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`. Each event is `event: <type>`, `data: <json>`, `id: <seq>`, separated by a blank line; comment heartbeats (`: ping`) every 15 s keep idle connections alive. Clients use `fetch()` + `ReadableStream` (or an SSE-over-POST library), because `EventSource` cannot POST or send an `Authorization` header.

~~~
event: message_start
data: {"conversation_id":"…","message_id":"…","user_message_id":"…","model_id":"…","provider_id":"…","created_at":"…"}

event: token
data: {"message_id":"…","delta":"Hello"}

event: tool_call_start
data: {"message_id":"…","tool_call_id":"…","name":"web_search","arguments":{"query":"…"}}

event: tool_approval_required
data: {"message_id":"…","tool_call_id":"…","approval_id":"…","name":"shell_exec","arguments":{"command":"…"},"expires_at":"…"}

event: tool_call_result
data: {"message_id":"…","tool_call_id":"…","name":"web_search","status":"done|error|denied","output":"…","truncated":false,"output_file_id":null,"duration_ms":123}

event: message_end
data: {"message_id":"…","finish_reason":"stop|stopped|length|error","usage":{"prompt_tokens":10,"completion_tokens":42}}

event: error
data: {"message_id":"…","code":"provider_unreachable|provider_unauthorized|rate_limited|internal","message":"…"}
~~~

M1 emits `message_start`, `token`, `message_end` and `error`. The tool events (`tool_call_start`, `tool_approval_required`, `tool_call_result`) are fixed now so clients can build collapsible tool-call cards (AC-4.4) and M2 emits them unchanged.

### 6.4 Chat streaming flow & cancellation (AC-4.2, AC-4.5, AC-6.4)

1. Validate ownership of the conversation; persist the user message and link `file_ids`.
2. Resolve the model: conversation override → bot `provider_id`/`model_id` → server default.
3. Build context: bot system prompt (+ M2 injected memories) + history (trimmed to the model's context window) + attachments (images as vision parts for vision-capable models; extracted text for documents).
4. Create the assistant message with `status = streaming`; emit `message_start`.
5. Stream from the provider adapter; forward `token` events; persist partial content about once per second.
6. **Cancellation:** the streaming task subscribes to Redis channel `cancel:<message_id>` and checks key `cancel:<message_id>`. `POST .../stop` sets the key (TTL 5 min) and publishes; the task closes the upstream provider stream, saves the partial content with `status = stopped`, and emits `message_end` with `finish_reason: "stopped"`. Works across multiple uvicorn workers.
7. A client disconnect does not cancel generation; the reply continues and is persisted, so other devices see the completed message (AC-4.5). Clients catch up via `GET .../messages?after_seq=` or the re-attach stream.
8. Provider errors → `status = error` and an `error` event with a safe message.

---

## 7. LLM Provider Adapter Layer

~~~python
class LLMAdapter(Protocol):
    async def stream_chat(self, req: ChatRequest) -> AsyncIterator[LLMEvent]: ...
    async def list_models(self) -> list[ModelInfo]: ...
    async def test_connection(self) -> TestResult: ...   # ok, models, latency_ms — or error
~~~

- `ChatRequest`: `model`, `messages` (roles system/user/assistant/tool; content parts: text, image, tool_result), `temperature`, `max_tokens`, `tools` (JSON-schema tool definitions), `tool_choice`.
- `LLMEvent`: `TextDelta`, `ToolCallDelta` / `ToolCallComplete`, `Usage`, `Done(finish_reason)`, `Error`.
- Adapters (AC-2.1):

  | type | Protocol | Default base URL | Auth |
  | :--- | :--- | :--- | :--- |
  | `openai` | OpenAI Chat Completions (streaming) | `https://api.openai.com/v1` | Bearer API key |
  | `anthropic` | Anthropic Messages API (streaming) | `https://api.anthropic.com` | `x-api-key` + `anthropic-version` |
  | `xai` | OpenAI-compatible | `https://api.x.ai/v1` | Bearer API key |
  | `ollama` | Ollama native (`/api/chat`, `/api/tags`) | configured, e.g. `http://host.docker.internal:11434` | none |
  | `openai-compatible` | OpenAI Chat Completions | required custom base URL (vLLM, LM Studio, llama.cpp, OpenRouter, …) | optional API key |

- Implemented with `httpx.AsyncClient` streaming (no heavy vendor SDKs), uniform timeouts, and normalized errors (`provider_unreachable`, `provider_unauthorized`, `model_not_found`, `rate_limited`).
- **Vision (AC-5.2):** image parts are mapped to each provider's format (OpenAI-style `image_url` data URLs, Anthropic base64 `image` source, Ollama `images`). If the selected model is not vision-capable, the API returns a clear notice/error instead of silently dropping the image.
- **Tool calling:** tool definitions and tool-call deltas are normalized across providers (OpenAI `tool_calls`, Anthropic `tool_use`) and consumed by the M2 agent loop.
- Keys are decrypted just-in-time per request.
- To reach an Ollama running on the Docker host, compose adds `extra_hosts: ["host.docker.internal:host-gateway"]` to the backend.

---

## 8. Clients

### 8.1 PWA (M1) — AC-6.1 – AC-6.4
- React 19 + TypeScript + Vite + Tailwind CSS; `vite-plugin-pwa` generates the Workbox service worker (precache the app shell, runtime-cache static assets, **network-only for `/api/`**) and `manifest.webmanifest` (name, short_name, `display: standalone`, theme/background colors, 192/512 + maskable icons).
- Routes: Setup, Login, Chat (`/c/:id`), Bots, Providers, Admin (users/settings), Profile.
- Layout: mobile (< 768 px) uses a top bar + slide-over drawer for bots/conversations; desktop uses a multi-pane layout: sidebar (bots + conversations) + chat + optional inspector (bot settings/details).
- Theme: light/dark, defaulting to `prefers-color-scheme`, with a manual toggle persisted via Zustand.
- Auth: the API client attaches the Bearer token; on `401` it refreshes once (single-flight) and retries; on failure it returns to login.
- Streaming: `fetch`-based SSE parser; the Stop button calls the stop endpoint; collapsible tool-call cards (name, arguments, status running/done/error, output) are rendered from `tool_calls`.
- Markdown: `react-markdown` + `remark-gfm` (tables, lists) + syntax highlighting; copy button on fenced code blocks; raw HTML disabled (XSS-safe).
- Connectivity (AC-6.4): online/offline and stream-error detection show a reconnect banner; on reconnect the client refetches messages with `after_seq` and re-attaches to in-flight streams.
- Files: attach button + drag-and-drop, upload progress, image previews, download links for generated files.

### 8.2 Native clients (M3) — AC-12.1 – AC-12.3
- Flutter single codebase in `clients/`; Android first (signed APK via `flutter build apk --release`), then Windows (MSIX via the `msix` package and/or an EXE installer).
- Server URL entry on the sign-in screen (HTTPS, LAN IP, or Tailscale URL), persisted locally.
- Tokens stored with `flutter_secure_storage` (Android Keystore / Windows Credential Manager).
- Same REST + SSE contract (SSE read from a streamed HTTP response); feature parity with the PWA: streaming chat, bot switching, file upload/download, tool approvals, memory and routine management.

---

## 9. Docker Compose & Deployment

### 9.1 Services

| Service | Image / build | Ports | Volumes | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `nginx` | `deploy/nginx` + built frontend | `${HTTP_PORT:-8080}:80` | — | Serves the PWA, proxies `/api/v1` |
| `backend` | `backend/Dockerfile` (python:3.12-slim, non-root) | internal 8000 | `uploads:/data/uploads`, `workspaces:/data/workspaces` | Runs `alembic upgrade head` on start, then uvicorn; healthcheck `GET /api/v1/health` |
| `postgres` | `pgvector/pgvector:pg16` | internal 5432 | `pgdata:/var/lib/postgresql/data` | `pg_isready` healthcheck |
| `redis` | `redis:7-alpine` | internal 6379 | optional `redisdata` | `redis-cli ping` healthcheck |
| `searxng` (M2, optional) | `searxng/searxng` | internal | SearXNG config | `profiles: ["search"]` |

Named volumes: `pgdata`, `uploads`, `workspaces`. Multi-arch images (linux/amd64, linux/arm64). `depends_on` with `condition: service_healthy`. Only `nginx` publishes a host port.

### 9.2 Nginx SSE settings (essentials)

~~~nginx
location /api/ {
    proxy_pass http://backend:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Connection '';
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
    add_header X-Accel-Buffering no;
    client_max_body_size 28m;
}
location / {
    root /usr/share/nginx/html;
    try_files $uri $uri/ /index.html;
}
~~~

### 9.3 `.env.example` variables

~~~
# Entrypoint
HTTP_PORT=8080
PUBLIC_URL=http://localhost:8080
CORS_ORIGINS=

# Database
POSTGRES_DB=anybot
POSTGRES_USER=anybot
POSTGRES_PASSWORD=change-me
DATABASE_URL=postgresql+asyncpg://anybot:change-me@postgres:5432/anybot

# Redis
REDIS_URL=redis://redis:6379/0

# Security (generate each with: openssl rand -base64 32)
JWT_SECRET=change-me
MASTER_ENCRYPTION_KEY=change-me-base64-32-bytes
ACCESS_TOKEN_TTL_MINUTES=15
REFRESH_TOKEN_TTL_DAYS=30
AUTH_RATE_LIMIT_ATTEMPTS=10
AUTH_RATE_LIMIT_WINDOW_SECONDS=300

# Optional first-admin seed
ADMIN_EMAIL=
ADMIN_USERNAME=
ADMIN_PASSWORD=

# Files
MAX_UPLOAD_BYTES=26214400
UPLOADS_DIR=/data/uploads
WORKSPACES_DIR=/data/workspaces

# M2 (optional)
SEARXNG_URL=http://searxng:8080
SEARCH_PROVIDER=searxng
BRAVE_API_KEY=
TAVILY_API_KEY=
SERPER_API_KEY=
SANDBOX_IMAGE=anybot-sandbox:latest
SANDBOX_CPU_LIMIT=1.0
SANDBOX_MEMORY_MB=512
SANDBOX_PIDS_LIMIT=128
SANDBOX_TIMEOUT_SECONDS=60
~~~

### 9.4 Operations
- Start: `cp .env.example .env && docker compose up -d` (Makefile targets: `make up`, `make down`, `make logs`, `make test`, `make lint`, `make migrate`).
- Backups: `pg_dump` of the database + tar of the `uploads` and `workspaces` volumes; restore steps documented in the README. If `MASTER_ENCRYPTION_KEY` is lost, stored provider keys cannot be recovered and must be re-entered.
- TLS: put Caddy / Traefik / host Nginx in front, or use `tailscale serve`; the outer proxy must also disable buffering for SSE.
- CI (`.github/workflows/ci.yml`): backend lint (ruff) + pytest with Postgres/Redis services; frontend typecheck + lint + unit tests + build; `docker compose config` validation and image builds.

---

## 10. Milestone 2 — Agentic Capabilities

### 10.1 Agent runtime & tool loop
- Tool registry: each tool declares `name`, `description`, JSON schema, `risk` (`read` | `write` | `exec` | `network`) and a handler. Tools offered to the model are filtered by the bot's `enabled_tools`.
- Loop: stream model → collect tool calls → approval check → execute → append `tool` results → continue, bounded by `max_tool_iterations` (default 10). Every step emits the SSE tool events (§6.3) and is persisted in `messages.tool_calls`.

### 10.2 Persistent memory (AC-7.1 – AC-7.4)
- Scopes: user-global (`bot_id IS NULL`) and bot-specific.
- Tools `memory_save`, `memory_search`, `memory_delete`.
- Search is hybrid: pgvector cosine similarity (when an embedding model is configured) + Postgres full-text (`tsvector`), merged; full-text only as fallback.
- Auto-injection: at the start of a turn, the most relevant memories (query = latest user message) within a configurable item/token budget are added to the system context.
- Memory management UI/API: browse, search, add, edit, delete.

### 10.3 Sandboxed shell & file tools (AC-8.1 – AC-8.5)
- The backend's sandbox runner talks to Docker through a restricted **docker socket proxy** (container create/start/exec/stop only; mount sources restricted to the workspaces volume), so the backend never holds raw socket access.
- Per-user sandbox container from the `anybot-sandbox` image: non-root user, `--network=none` by default, `--read-only` rootfs plus a small `tmpfs` at `/tmp`, `--cpus`, `--memory`, `--pids-limit`, `--security-opt no-new-privileges`, all capabilities dropped, execution timeout (process killed on expiry). The only writable mount is `/data/workspaces/<user_id>` → `/workspace`. Limits are Admin-configurable in `app_settings`.
- Tools: `shell_exec`, `file_read`, `file_write`, `file_list`; path arguments are resolved and confined to `/workspace` (`..` and symlink escapes rejected).
- Uploaded documents are copied into the workspace so bots can inspect them (AC-5.2). Files produced by tools are registered as `files` rows (`source = tool`) and returned as downloadable attachments (AC-5.3).
- Approval policies per bot (AC-8.3): `safe_reads_auto` (auto-approve `file_read`/`file_list`, ask for shell/writes), `approve_every`, `auto_all` (explicit user opt-in).
- Approval flow (AC-8.4): create a `tool_approvals` row, emit `tool_approval_required`, pause the loop waiting on Redis channel `approval:<approval_id>` (timeout → `expired`). Approve resumes execution; deny returns a structured denial (`{"status":"denied"}`) to the model without executing.
- Output (AC-8.5): capture stdout, stderr, exit code and duration; truncate displayed output safely (e.g. 20 KB) and save the full output to a file exposed as a downloadable attachment.

### 10.4 Web search & fetch (AC-9.1 – AC-9.3)
- `web_search`: pluggable backends — SearXNG (optional compose service, `--profile search`), Brave, Tavily, Serper (API keys encrypted like provider keys). Results include title, URL and snippet.
- `web_fetch`: HTTP(S) only; resolve DNS and reject if any resolved address is loopback (`127.0.0.0/8`, `::1`), RFC1918 (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), link-local (`169.254.0.0/16` incl. `169.254.169.254`, `fe80::/10`), unique-local (`fc00::/7`), multicast, unspecified, or an IPv4-mapped equivalent; connect to the validated IP (pinned) to prevent DNS rebinding; re-validate every redirect (max 5); enforce size and time limits; strip boilerplate to clean Markdown/text; return title + source URL for citations.
- The same SSRF guard applies to user-supplied remote MCP server URLs, with an Admin allow-list option for intentionally internal MCP servers.

### 10.5 Scheduled routines (AC-10.1 – AC-10.4)
- A scheduler loop in the backend (single leader via a Postgres advisory lock; alternatively a separate `scheduler` container from the same image) ticks about every 30 s and selects due routines (`next_run_at <= now() AND NOT is_paused`) with `FOR UPDATE SKIP LOCKED`.
- Overlap prevention: per-routine `pg_try_advisory_lock`; if a previous run is still `running`, the tick is recorded as `skipped`.
- Each run executes the routine prompt through the agent runtime as the owning user, writes to the existing or dedicated conversation, and records a `routine_runs` row (start, duration, status, output summary/link).
- 5-field cron (`croniter`) evaluated in the routine's timezone; interval and one-off schedules also supported. `next_run_at` is persisted, so routines survive restarts; a missed run executes once after restart (no catch-up storms).
- Manageable via UI/API or by asking a bot (routine tools).

### 10.6 MCP integrations (AC-11.1 – AC-11.4)
- Official MCP Python SDK. Transports: `streamable-http` and `sse` for users; `stdio` is Admin-gated and runs inside a sandbox container (never directly on the backend host).
- Auth headers/env vars encrypted with AES-256-GCM.
- Discovered tools cached in `mcp_servers.cached_tools`; tool names namespaced `mcp__<server>__<tool>`; bots enable servers via `enabled_tools.mcp_server_ids`.
- Per-server timeouts and error isolation: a failing MCP server yields a `tool_call_result` with `status: "error"` and is marked unhealthy, without affecting the chat or other tools.

---

## 11. Requirements Traceability

| Requirement | Architecture coverage |
| :--- | :--- |
| AC-1.1 first Admin / seed | §5.1, `/auth/setup`, `/auth/setup-status`, advisory lock |
| AC-1.2 login, access + refresh tokens | §5.1, §6.1 auth endpoints |
| AC-1.3 Argon2id | §5.1 |
| AC-1.4 Admin user management, registration off by default | §5.1, admin endpoints, `app_settings.allow_registration` |
| AC-1.5 authorization / isolation | §5.2 |
| AC-2.1 provider types | §7 |
| AC-2.2 encrypted + masked keys | §5.3, `llm_providers` |
| AC-2.3 Test Connection | §7 `test_connection`, `/providers/{id}/test` |
| AC-2.4 switch/override model, keep history | `bots.provider_id`/`model_id`, `conversations.*_override`; history stored independently of the model |
| AC-3.1 bot CRUD, duplicate, fields | `bots`, bot endpoints |
| AC-3.2 default bot | §6.1 note |
| AC-3.3 delete bot with delete/archive choice | `DELETE /bots/{id}?conversations=` |
| AC-4.1 conversation CRUD + search | conversation endpoints |
| AC-4.2 streaming + Stop | §6.3, §6.4 |
| AC-4.3 Markdown, highlighting, copy | §8.1 |
| AC-4.4 tool-call cards | §6.3 tool events, `messages.tool_calls`, §8.1 |
| AC-4.5 persistence + cross-device sync | §6.4 (server-side persistence, catch-up) |
| AC-5.1 upload types + size limit | §5.4, `POST /files` |
| AC-5.2 vision + extraction | §6.4 step 3, §7, `files.extracted_text` |
| AC-5.3 tool-generated files downloadable | §10.3, `files.source = tool` |
| AC-5.4 isolated storage, owner-only serving | §5.2 |
| AC-6.1 manifest, icons, SW | §8.1 |
| AC-6.2 responsive layouts | §8.1 |
| AC-6.3 light/dark | §8.1 |
| AC-6.4 reconnect banner + catch-up | §6.4, §8.1 |
| AC-7.x memory | §10.2 |
| AC-8.x sandbox & approvals | §10.3 |
| AC-9.x web search/fetch | §10.4 |
| AC-10.x routines | §10.5 |
| AC-11.x MCP | §10.6 |
| AC-12.x native clients | §8.2 |
| NFR Docker deployment, `.env.example` | §9 |
| NFR reverse proxy & TLS, SSE buffering | §2.1, §9.2 |
| NFR security (secrets, SSRF, isolation, rate limiting) | §5, §10.4 |
| NFR API-first, OpenAPI | §6 |
| NFR volumes, health endpoint | §9.1, `/api/v1/health` |

---

## 12. Open Points (non-blocking for M1)

1. Embedding model for memory (M2): use a configured provider embedding model; fall back to full-text search if none is configured.
2. Whether the M2 scheduler runs in-process (leader-elected) or as a separate container — decide at M2 kickoff.
3. Android release signing keys and Windows code signing are the user's to provide at M3.

---

## 13. Clarifications & Edge-Case Rulings (M1)

Decided by the Tech Lead after QA's M1 test-plan review. Where a ruling differs from an earlier section, the ruling wins.

1. **AC-4.4 & AC-5.3 (M1 sign-off):** QA-seeded `messages.tool_calls` JSONB rows and seeded tool-generated file rows satisfy M1 sign-off; live tool execution ships in M2. Per §4.1, a tool-generated file is `kind = 'generated'` with `source = 'tool'` (`source` is `upload` | `tool`), which is what the QA plan seeds.
2. **AC-3.3 (Bot deletion):** Omitting `?conversations=` defaults to `archive` (valid values: `archive` | `delete`; anything else returns `422`). Deleting the default bot is allowed and it is not auto-recreated. Archived conversations remain readable.
3. **Auth (`must_change_password` & PWA refresh tokens):** M1 uses direct Admin user creation (no SMTP invites). When `must_change_password = true`, `GET /api/v1/auth/me` exposes it and every non-auth endpoint returns `403` (`{"code": "password_change_required"}`) until `POST /api/v1/auth/change-password` clears it. The PWA stores the refresh token in an `httpOnly; SameSite=Lax; Path=/api/v1/auth` cookie (this supersedes the JSON-body-only statement in §5.1 for the PWA). `/auth/refresh` and `/auth/logout` also accept the refresh token in the JSON body as a fallback for M3 native clients.
4. **Rate limiting & SSRF:** Nginx sets `X-Real-IP $remote_addr`. FastAPI trusts `X-Real-IP` only when the direct peer is a trusted Docker proxy IP, and enforces 10 requests/min per IP on `/auth/login`, `/auth/setup` and `/auth/register` (this supersedes the "10 attempts / 5 min" default in §5.1). A user-supplied provider `base_url` is checked before any outbound request, including Test Connection: link-local/metadata addresses (`169.254.0.0/16`, `fe80::/10`) are blocked for everyone; loopback and RFC 1918 addresses are allowed for Admin providers (so local Ollama works) and blocked for standard users unless the Admin enables `allow_user_local_providers` (default `false`).
5. **Uploads & Vision:** Nginx `client_max_body_size` defaults to `28m` (25 MiB + 3 MiB overhead; the entrypoint derives it from `MAX_UPLOAD_BYTES`). The backend enforces the exact `max_upload_mb` (default 25 MB; exactly 25 MB is allowed) and returns `413` when exceeded, and `415` for disallowed MIME types. Vision support is decided by a curated model-name matcher per adapter, with an optional per-provider override. Attaching an image to a non-vision model omits the raw image bytes and emits a non-fatal notice.

---

## 14. Clarifications & Edge-Case Rulings (M2)

1. **Sandbox UID & shared workspace permissions:** Backend runs as UID `10001`, `anybot-sandbox` runs as UID `10002`, and both share GID `10001` (`anybot`). Per-user workspace directories `/data/workspaces/<user_id>` are created with mode `2770` (setgid) so both backend and sandbox can read/write without world-writable permissions.
2. **Workspace scope & upload staging:** Workspaces are per user (`/data/workspaces/<user_id>` -> `/workspace`). Uploaded chat files are staged at `/workspace/uploads/<file_id>_<safe_name>` when shell/files are enabled; staged files persist in the user's workspace until removed.
3. **Approval policy scope:** `safe_reads_auto` auto-approves read/memory/web tools (`file_read`, `file_list`, `memory_*`, `web_search`, `web_fetch`, `routine_list`) and requires approval for `shell_exec`, `file_write`, and MCP tool calls. `approve_every` requires approval for all shell/file/MCP tool calls. `auto_all` auto-approves all tools.
4. **Approvals in headless routines:** Scheduled routines run without an interactive user; if a routine calls a tool requiring approval under the bot's policy, do not block—immediately return `{"status": "denied", "reason": "approval_required_in_headless_routine"}` to the model.
5. **Approval TTL & disconnects:** Pending approvals expire after `300` seconds (5 minutes). Client disconnect does not cancel a pending approval; timeout or server restart marks it `expired`.
6. **Bot deletion & memories:** Deleting a bot cascades (`ON DELETE CASCADE`) to its bot-scoped memories (`bot_id = <deleted>`); user-global memories (`bot_id IS NULL`) remain untouched.
7. **Tool output truncation:** `20480` UTF-8 bytes (truncated cleanly on a character boundary); full output is saved as a downloadable `files` row (`source = 'tool'`, returned in `output_file_id`).
8. **`auto_all` guardrails:** UI displays an explicit warning when selecting `auto_all` on a bot.
9. **Memory defaults:** Default `memory_injection_budget = 15` items (capped at `4000` chars). `memories.embedding` is nullable `vector(1536)`; Postgres FTS (`tsvector`) runs out of the box when no embedding model is configured.
10. **Routine tools & edge cases:** Bot tools are `routine_create`, `routine_list`, `routine_update`, `routine_delete`. Manual `POST /api/v1/routines/{id}/run` executes even when `is_paused = true` (leaving it paused). Routines owned by inactive users (`is_active = false`) are skipped by the scheduler.
11. **MCP granularity & shared servers:** Per-bot enablement is server-level via `enabled_tools.mcp_server_ids`. Admin-created `scope = 'shared'` servers are visible (read-only) to all users. Admin-gated `stdio` MCP runs inside `anybot-sandbox`.
12. **Search keys & `web_fetch` SSRF:** Search API keys are AES-256-GCM encrypted in `app_settings` (returning only a masked hint). `web_fetch` strictly blocks loopback, RFC1918, link-local (`169.254.169.254`), and IPv6 ULA/link-local/mapped addresses for all users, including Admins.
---

## 15. Milestone 3 — Native Clients Architecture & Rulings (Android First, Then Windows)

Single Flutter codebase in `clients/anybot_app/` targeting Android first (installable APK) and Windows desktop second (EXE installer + MSIX via CI), consuming the exact `/api/v1` REST + SSE backend contract verified in `M3-BE-AUDIT` (zero backend changes required).

### 15.1 Verified Cookie-Less `/api/v1` Contract
1. **Auth & Setup:** `GET /api/v1/health` (reachability probe) and `GET /api/v1/auth/setup-status` (detects first-time bootstrap vs login and whether self-registration is enabled). `POST /api/v1/auth/{setup,register,login,refresh,change-password}` all return `TokenResponse` (`access_token`, `refresh_token`, `token_type`, `expires_in`, `user`) in the JSON body.
2. **Cookie-less Refresh & Logout:** `POST /api/v1/auth/refresh` and `POST /api/v1/auth/logout` accept `{"refresh_token": "..."}` in the JSON body with no cookies required.
3. **Bearer-Only Endpoints:** Every authenticated endpoint uses `Authorization: Bearer <access_token>` exclusively:
   - SSE stream: `POST /api/v1/conversations/{conversation_id}/messages` (`text/event-stream`), re-attach `GET /api/v1/conversations/{conversation_id}/stream?after_seq={n}`, stop `POST /api/v1/conversations/{conversation_id}/messages/{message_id}/stop`.
   - Files: upload `POST /api/v1/files` (`multipart/form-data`), download `GET /api/v1/files/{file_id}/content` (optional `?download=true`).
   - Tool approvals: `GET /api/v1/approvals`, `POST /api/v1/approvals/{approval_id}/approve`, `POST /api/v1/approvals/{approval_id}/deny`.

### 15.2 Flutter App Structure & Key Packages (`clients/anybot_app/`)
- **State management:** `flutter_riverpod` (`ProviderScope`, `AsyncNotifier` / `Notifier`).
- **Routing & Guards:** `go_router` with redirects enforcing: (1) configured + reachable server URL -> (2) authenticated session -> (3) `must_change_password == false` (forces `/change-password` before any app route) -> (4) Admin-only `/admin` route guard.
- **HTTP & Single-Flight Refresh:** `dio` with an auth interceptor that attaches `Authorization: Bearer <access_token>` and uses a single-flight `Completer` + separate un-intercepted `Dio` instance on `401` to call `POST /api/v1/auth/refresh`, persist the rotated `refresh_token`, and retry the failed request once. On refresh failure/revocation, clears tokens & in-memory state and routes to `/login`.
- **SSE Client:** Dedicated `SseClient` over streamed HTTP (`dio` `ResponseType.stream` / `http.Client.send`) parsing UTF-8 `event:`/`data:` frames (`message_start`, `token`, `tool_call_start`, `tool_approval_required`, `tool_call_result`, `message_end`, `error`), supporting cancellation on Stop, `after_seq` re-attach on resume/foreground, and a visible reconnect/offline banner.
- **Secure Storage:** `flutter_secure_storage` (Android Keystore / EncryptedSharedPreferences; Windows Credential Manager) stores `access_token` and `refresh_token`. Non-secret UI preferences (theme mode, last-used normalized `server_url`) use `shared_preferences`. Tokens are never logged or written to plaintext files. Logout and Switch Server revoke via `/auth/logout` (best-effort), wipe secure storage, and invalidate all Riverpod providers.
- **Feature Modules (`lib/`):**
  - `core/` (`api/`, `auth/`, `sse/`, `storage/`, `theme/`, `router/`, `connectivity/`)
  - `features/server_setup/` (URL normalization, `/api/v1/health` + `/auth/setup-status` probe)
  - `features/auth/` (Login, Bootstrap Admin Setup, Register, Forced Change Password)
  - `features/chat/` (Conversations list/search, Streaming chat, Markdown + syntax-highlighted code blocks with copy button, per-chat provider/model override, attachments/vision preview, live expandable tool-call cards, Approve/Deny controls, truncated output download)
  - `features/bots/`, `features/providers/`, `features/memories/`, `features/routines/`, `features/mcp/`, `features/admin/`

### 15.3 Adaptive Layout & Platform Rulings
1. **Breakpoint (`840dp`):** `< 840dp` renders mobile layout (Android phone: `NavigationDrawer`, bottom sheets for model picker/attachments, keyboard-safe composer); `>= 840dp` renders desktop multi-pane layout (Windows / tablet: persistent navigation rail + conversation sidebar + main chat pane + collapsible details panel).
2. **Android Networking & Share Target:** `android/app/src/main/res/xml/network_security_config.xml` allows cleartext HTTP alongside HTTPS so self-hosted LAN/Tailscale URLs (`http://192.168.x.x:8080`) work out of the box. `AndroidManifest.xml` declares `INTERNET` permission and `ACTION_SEND` intent filters (`text/plain`, `image/*`, `*/*`) routed into the chat composer.
3. **Windows Desktop UX:** Supports native file picker (`file_picker`), drag-and-drop file upload (`desktop_drop`), and keyboard shortcuts (`Ctrl+N` new chat, `Ctrl+K` quick switch/search, `Enter` send / `Shift+Enter` newline, `Esc` stop/dismiss).
4. **Packaging & Signing:**
   - **Android APK:** `flutter build apk --release` produces an installable APK. Signing reads `android/key.properties` or CI env vars (`ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`) when provided, falling back cleanly to debug signing for local/unsigned CI builds (never committing keystores).
   - **Windows Installer:** Built on GitHub Actions `windows-latest` (`flutter build windows --release`), packaged as a portable ZIP plus Inno Setup `.exe` installer and/or MSIX (`msix` package) uploaded as workflow artifacts.

### 15.4 Clarifications & Edge-Case Rulings (M3)
Decided by the Tech Lead after QA's M3 test-plan review (`docs/test-plan-m3.md` §13). Where a ruling differs from an earlier section, the ruling wins.

1. **Health `503 degraded`:** Treat `503` with a valid AnyBot health JSON (`status`, `version`) as reachable-but-degraded: display an explicit degraded-server warning and require a healthy (`200`) probe before continuing to sign-in.
2. **Scheme required:** Require an explicit `http://` or `https://` scheme; reject scheme-less inputs (e.g. `192.168.1.10:8080`) with an inline hint showing both examples.
3. **URL normalization:** Trim whitespace, lowercase scheme and host, strip trailing slashes, strip a pasted trailing `/api/v1` or `/api`, reject query strings (`?`) and fragments (`#`), and preserve non-default ports and non-API sub-paths.
4. **TLS & protocol mismatch:** Distinguish TLS/certificate errors from HTTP/HTTPS protocol mismatch (e.g. suggest `http://` on SSL record errors) and unreachable/timeout errors. Do not add an insecure self-signed cert bypass in M3.
5. **Non-AnyBot server detection:** Health probe must verify the JSON response contains string fields `status` and `version`; otherwise reject as "Not an AnyBot server".
6. **401 refresh vs network errors:** Clear stored tokens and redirect to `/login` **only** when `POST /api/v1/auth/refresh` returns `401` (or `403` revoked). On transient network/timeout/5xx failures, keep tokens intact and display the reconnect/offline banner.
7. **Auth endpoints excluded from 401 refresh interceptor:** Exclude `/api/v1/auth/login`, `/auth/register`, `/auth/setup`, `/auth/refresh`, and `/auth/change-password` from automatic 401 refresh so invalid credentials or wrong current passwords show their error without logging the user out.
8. **Switch Server:** Best-effort `POST /api/v1/auth/logout` with the old `refresh_token` against the old server, wipe secure storage and all cached Riverpod providers, and navigate to `/server` with the previous URL pre-filled for editing.
9. **SSE re-attach semantics:** On re-attach (`GET .../stream`), replace (do not append to) the active assistant message's accumulated text when `message_start` + `token` arrives, de-duplicating by `message_id`.
10. **`notice` & unknown SSE events:** Handle `event: notice` by surfacing a non-fatal inline notice/snackbar, and ignore unknown SSE event types without crashing.
11. **Tool cards & approvals on re-attach:** On conversation open or re-attach, reload persisted `tool_calls` from `GET /api/v1/conversations/{id}/messages` and pending approvals from `GET /api/v1/approvals?status=pending`.
12. **Stop semantics:** Always call `POST /api/v1/conversations/{id}/messages/{message_id}/stop` and close the local SSE stream. If Stop is pressed before `message_start` delivers `message_id`, record `stopRequested = true` and immediately fire the stop endpoint once `message_id` arrives (or cancel the in-flight HTTP request if still connecting).
13. **Android Share target while logged out / `must_change_password`:** Hold shared text/file URIs in memory (`pendingShareProvider`) across login or forced password change in the same session, populate the chat composer once authenticated, and clear on Logout / Switch Server.
14. **Android cleartext HTTP:** Global `cleartextTrafficPermitted="true"` in `network_security_config.xml` plus `android:usesCleartextTraffic="true"` in `AndroidManifest.xml` is accepted so any user-entered LAN/Tailscale HTTP address works.
15. **Android Auto Backup:** Set `android:allowBackup="false"` in `AndroidManifest.xml` so `flutter_secure_storage` tokens are excluded from cloud backup and device transfer.
16. **Android APK signing:** Wire release keystore signing via `android/key.properties` / CI env vars (`ANDROID_KEYSTORE_*`), with debug-signing fallback acceptable for `AC-12.12` M3 sign-off when no user keystore is provided.
17. **Windows mandatory artifacts (`AC-12.14`):** The `windows-latest` CI job (`.github/workflows/clients.yml`) must build and upload both the portable release ZIP (`anybot-windows-x64.zip`) and an installable `.msix` package (via `msix` dev dependency + `msix_config:` in `pubspec.yaml`); Inno Setup `.exe` is optional.
18. **QA environment fallback:** Without a local Windows host or KVM Android emulator on the Linux box, M3 QA sign-off uses `flutter analyze`, full `flutter test` (unit + widget tests at mobile `<840dp` and desktop `>=840dp` viewports + keyboard shortcuts), live Docker Compose API integration tests, a real `flutter build apk --release` build + static APK/manifest inspection, and Windows CI workflow audit (plus CI artifact inspection after user-approved push).
19. **Authenticated file downloads:** Download via authenticated HTTP (`Authorization: Bearer`) calling `GET /api/v1/files/{id}/content?download=true`; save locally and open/share on Android, or save via file dialog / Downloads on Windows.
20. **Settings / Profile:** Include a Settings screen with theme selector, voluntary password change (`POST /api/v1/auth/change-password`), current server URL, Logout, and Switch Server.
21. **Mid-session Admin demotion:** On `403` from `/api/v1/admin/*`, refresh `/api/v1/auth/me`, hide the Admin nav item, show a permission notice, and redirect to `/chat`.
---

## 16. Milestone 4 — Multi-Bot Collaboration Architecture & Rulings

Adds (1) direct 1:1 bot-to-bot messaging/delegation (`delegate_to_bot`) and (2) multi-bot group chat rooms with strict per-user tenant isolation, loop/depth/turn guardrails, and full parity across Backend, PWA (`frontend/`), and Flutter (`clients/anybot_app/`).

### 16.1 Schema & Alembic Migration (`0004_m4_multibot.py`)
1. **Bot Collaboration Settings (`bots.enabled_tools` JSONB):**
   - Extend `EnabledTools` with `delegation: bool = False` and `delegation_allowed_bot_ids: list[UUID] = []` (empty = any other bot owned by the same user; non-empty = restricted to listed bots owned by the same user; server rejects cross-user IDs and self-IDs).
2. **`bot_delegations` table (`AC-13.4`):**
   - Columns: `id` (UUID PK), `user_id` (FK `users.id` ON DELETE CASCADE, indexed), `parent_conversation_id` (FK `conversations.id` ON DELETE SET NULL, nullable), `parent_message_id` (FK `messages.id` ON DELETE SET NULL, nullable), `caller_bot_id` (FK `bots.id` ON DELETE SET NULL, nullable), `target_bot_id` (FK `bots.id` ON DELETE SET NULL, nullable), `target_conversation_id` (FK `conversations.id` ON DELETE SET NULL, nullable), `depth` (`int`, `>= 1`), `mode` (`sync` | `async`), `task` (`text`), `context` (`text`, nullable), `status` (`queued` | `running` | `completed` | `failed` | `timed_out`), `response_text` (`text`, nullable), `error` (`text`, nullable), `duration_ms` (`int`, nullable), `created_at`, `completed_at`.
3. **Group Rooms on `conversations` + `conversation_participants`:**
   - Extend `conversations` with:
     - `kind`: `VARCHAR(16) NOT NULL DEFAULT 'direct'` (`'direct'` | `'room'`). All existing 1:1 conversations remain `'direct'`.
     - `room_instructions`: `TEXT NULL`.
     - `routing_mode`: `VARCHAR(24) NOT NULL DEFAULT 'round_robin'` (`'round_robin'` | `'coordinator'`).
     - `coordinator_bot_id`: `UUID NULL FK bots.id ON DELETE SET NULL`.
     - `max_bot_turns`: `INTEGER NOT NULL DEFAULT 5` (clamped `1..10`, hard ceiling `10`).
     - `bot_id` is nullable for `kind = 'room'`.
   - New table `conversation_participants`: `id` (UUID PK), `conversation_id` (FK `conversations.id` ON DELETE CASCADE), `bot_id` (FK `bots.id` ON DELETE CASCADE), `position` (`int`), `created_at`, `UNIQUE(conversation_id, bot_id)`.
   - Extend `messages` with `sender_bot_id` (`UUID NULL FK bots.id ON DELETE SET NULL`) and `sender_bot_name` (`VARCHAR(120) NULL` snapshot).
   - Extend `tool_approvals` with `bot_id` (`UUID NULL FK bots.id ON DELETE SET NULL`) and `bot_name` (`VARCHAR(120) NULL`).

### 16.2 Bot-to-Bot Delegation Tool (`AC-13.1`–`AC-13.5`)
- When `bot.enabled_tools.delegation == True`, register two built-in tools:
  - `list_collaborator_bots()`: returns `[{id, name, description}]` strictly filtered to `user_id == caller.user_id`, `id != caller.id`, and `delegation_allowed_bot_ids` (if non-empty).
  - `delegate_to_bot(target_bot: str, task: str, context?: str, mode?: "sync" | "async")` (default `mode = "sync"`).
- **Isolation & Guardrails:**
  - Resolve `target_bot` by UUID or case-insensitive exact name strictly within `user_id == caller.user_id`. Reject self-delegation, other-user bots, and non-allowlisted bots with a structured error (`{"error": "delegation_forbidden", ...}`).
  - Configurable settings in `app/core/config.py`: `DELEGATION_MAX_DEPTH = 3`, `DELEGATION_TIMEOUT_SECONDS = 120`.
  - Track active call chain `chain: list[UUID]` in execution context: reject `depth > DELEGATION_MAX_DEPTH` (`max_depth_exceeded`) and `target_bot.id in chain` (`delegation_cycle_detected`).
  - Wrap `sync` execution in `asyncio.wait_for(..., timeout=DELEGATION_TIMEOUT_SECONDS)`; timeouts mark `bot_delegations.status = 'timed_out'` and return a structured error without crashing the parent run.
- **Execution & Approvals:**
  - `sync`: runs target bot with its own system prompt, provider/model, memories, tools, and MCP servers; returns `{"delegation_id", "target_bot_id", "target_bot_name", "status": "completed", "reply"}`. If the target bot invokes an approval-gated tool in an interactive chat, create a `ToolApproval` on `parent_conversation_id` attributed to `target_bot`, emit `tool_approval_required` on the parent SSE stream, and pause until Approved/Denied/TTL timeout (never bypassing approval gates).
  - `async`: creates or appends to a target-bot direct conversation with the handoff task, launches a background task with the delegation chain, and returns `{"delegation_id", "target_bot_id", "target_bot_name", "target_conversation_id", "status": "queued"}`. Headless/async runs deny approval-gated tools immediately per §14 #4.

### 16.3 Group Room REST & SSE Contract (`AC-13.6`–`AC-13.10`)
- **REST Endpoints (bare JSON arrays on list endpoints, strict `user_id` ownership):**
  - `GET /api/v1/rooms` -> `list[RoomOut]`
  - `POST /api/v1/rooms` (`title`, `bot_ids` `min_length=2`, optional `room_instructions`, `routing_mode`, `coordinator_bot_id`, `max_bot_turns` `1..10`) -> `RoomOut`
  - `GET /api/v1/rooms/{room_id}` -> `RoomOut`
  - `PATCH /api/v1/rooms/{room_id}` -> `RoomOut`
  - `DELETE /api/v1/rooms/{room_id}` -> `204`
  - `POST /api/v1/rooms/{room_id}/participants` (`{"bot_id": "..."}`) -> `RoomOut`
  - `DELETE /api/v1/rooms/{room_id}/participants/{bot_id}` -> `RoomOut` (rejects with `422` if fewer than 2 participants would remain)
  - `GET /api/v1/rooms/{room_id}/messages` -> `list[MessageOut]` (each `MessageOut` includes `sender_bot_id` and `sender_bot_name`)
  - `POST /api/v1/rooms/{room_id}/messages` -> `text/event-stream` (multi-bot attributed SSE stream; accepts `content` and optional `file_ids`)
  - `GET /api/v1/rooms/{room_id}/stream?after_seq=...` -> `text/event-stream` (re-attach active room run)
  - `POST /api/v1/rooms/{room_id}/stop` -> `StopGenerationOut` (sets Redis `room:stop:{room_id}` flag + stops active bot stream + cancels queued turns)
  - `GET /api/v1/conversations/{conversation_id}/delegations` -> `list[DelegationOut]`
- **Turn Routing & Loop Prevention:**
  - `@BotName` parser: case-insensitive longest-match against current room participant names (supporting multi-word names and optional quotes like `@"Backend Engineer"`).
  - If user message mentions `>= 1` valid participant(s): queue those participants in mention order (deduped).
  - Otherwise: `round_robin` queues all participants in `position` order; `coordinator` queues `[coordinator_bot]` (falling back to first participant if coordinator is absent).
  - After a bot finishes a turn, any `@BotName` mention of another participant (not itself) in its reply enqueues that bot if `turns_executed < room.max_bot_turns` (hard ceiling `10`).
  - `POST /api/v1/rooms/{room_id}/stop` immediately stops the active bot and halts all remaining queued turns.
- **Room SSE Events:**
  - `turn_start` (`{bot_id, bot_name, avatar_icon, turn_index, max_turns}`)
  - `message_start`, `token`, `tool_call_start`, `tool_approval_required`, `tool_call_result`, `message_end`, `notice`, `error` — all carry `bot_id` and `bot_name` (and `delegate_to_bot` tool events include `delegation_id`, `target_bot_id`, `target_bot_name`, `mode`).
  - `room_run_end` (`{room_id, turns_executed, stopped, status}`).
### 16.4 Milestone 4 Edge-Case Rulings (QA Test-Plan §13)
1. **`conversations.kind` values (CRITICAL):** Keep existing `'chat'` (1:1 default) and `'routine'` untouched; add `'room'` as the third value (`'chat' | 'routine' | 'room'`). Never rename `'chat'` to `'direct'`.
2. **Legacy `/conversations/*` isolation:** `GET /api/v1/conversations` excludes `kind='room'` by default (unless `?kind=room` is passed); `GET /api/v1/conversations/{id}/messages` works for rooms too (returning `sender_bot_id`/`sender_bot_name`), while `POST /api/v1/conversations/{id}/messages` rejects `kind='room'` with `400` pointing to `/api/v1/rooms/{id}/messages`. Routines never target rooms.
3. **Non-unique bot names:** `delegate_to_bot` resolves `target_bot` by UUID first; if matching by name (case-insensitive) yields `> 1` bots for that user, return a structured error (`"ambiguous_bot_name"` with matching `{id, name}` list so the bot can retry by UUID). In rooms, `@BotName` longest-match matches the participant in lowest `position` order if duplicate names exist in the same room.
4. **Bot `enabled_tools` update & duplication:** `EnabledTools` defaults `delegation=False, delegation_allowed_bot_ids=[]`; `PATCH /bots/{id}` merges omitted `enabled_tools` keys from existing values rather than wiping them. Duplicating a bot copies `delegation` and `delegation_allowed_bot_ids` (filtering out the new self-ID). A target bot does NOT need `delegation=True` to *receive* a delegation — `delegation` controls whether a bot can *initiate* delegations.
5. **Sync timeout vs interactive approval wait:** Approval wait time (up to 300s) is **excluded** from the 120s delegation execution timeout (pause/reset timer around approval await, or run `asyncio.wait_for` only on LLM/tool compute); if a delegation times out or is cancelled while an approval is still pending, mark that `ToolApproval` expired/denied.
6. **Cancellation & Async handoff semantics:**
   - Add `'cancelled'` to `bot_delegations.status` (`queued | running | completed | failed | timed_out | cancelled`).
   - Clicking **Stop** cancels in-flight `sync` (and nested) delegations and marks them `'cancelled'`, but does NOT cancel already-queued `async` handoffs (they run independently in the target bot's conversation).
   - `async` handoff creates a new `'chat'` conversation with the target bot titled `"Handoff from <caller_name>"` (reusing none so unrelated chats stay clean), runs under the same `DELEGATION_TIMEOUT_SECONDS`, and persists result/error in `bot_delegations`.
7. **Delegation approval exemption, audit & room scope:**
   - `delegate_to_bot` and `list_collaborator_bots` are **exempt** from `approve_every` (they are safe orchestration tools; any gated tools invoked *by the target bot* still enforce approval gates).
   - Rejected delegation attempts (depth, cycle, forbidden/isolation, ambiguous) **do** write a `bot_delegations` row with `status='failed'` and `error=...` for auditability.
   - Room bots with `delegation=True` may delegate to any allowed bot of that user (respecting `delegation_allowed_bot_ids`), not restricted only to room participants.
8. **Group room invariants:**
   - Deduplicate `bot_ids` on create and reject `< 2` unique user-owned bots with `422` (max 10 participants per room).
   - Reject `max_bot_turns < 1` or `> 10` with `422` (validate, don't silently clamp).
   - When `routing_mode='coordinator'`, `coordinator_bot_id` must be one of the room's participants (`422` otherwise). If the coordinator is removed or deleted via `DELETE /bots/{id}`, automatically fall back `coordinator_bot_id` to the first remaining participant (or `None` if `< 2` remain).
   - If `DELETE /bots/{id}` drops a room below `2` participants, the room remains readable for history, while `POST /rooms/{id}/messages` returns `400` (`"Room needs at least 2 participants to send messages"`) until another bot is added.
9. **Room Stop & Redis key hygiene:**
   - `POST /api/v1/rooms/{room_id}/stop` returns `{"stopped": true, "room_id": "...", "active_message_id": "<uuid or null>"}` (nullable `active_message_id` when stopping between turns or with no active run).
   - Clear `room:stop:{room_id}` at the **start** of every new `POST /api/v1/rooms/{room_id}/messages` run (and key per `run_id` internally) so a previous Stop never cancels the next user message.
10. **Mention parsing, turn cap, concurrency & SSE re-attach:**
    - `@BotName` parser ignores mentions inside fenced code blocks (`` ```...``` ``) and inline code (`` `...` ``), requires a non-word boundary before `@` (so `bob@Alpha.com` does not match), and requires a word/punctuation boundary after the bot name (so `@Alphabet` does not match `@Alpha`).
    - Follow-up bot `@mentions` append to the turn queue (deduped against already-queued bots and self), strictly capped at `room.max_bot_turns` total bot turns per user message (including `round_robin` when participant count `> max_bot_turns`).
    - `room_run_end.status` enum: `'completed' | 'stopped' | 'partial_error' | 'failed'`. If one bot turn errors in `round_robin`, emit `error` for that turn and mark run `'partial_error'` (or `'failed'` if 0 turns succeeded).
    - Sending a new user message while a room run is active returns `409 Conflict` (`"Room run already in progress"`). Editing room settings/participants mid-run takes effect on the next user message.
    - `GET /api/v1/rooms/{room_id}/stream?after_seq=...` replays missed SSE events using a monotonic per-room-run `seq` counter across all bot turns in the active run (stored in Redis stream/list with TTL 600s).

---

## 17. Milestone 5 — Default Bot, Teams & Workflows Architecture

Implements `docs/requirements.md` §4.14 (`AC-14.1`–`AC-14.15`). Groups are the existing M4 rooms.

### 17.1 Schema (Alembic `0005_m5_teams_workflows`)
- **Default bot:** reuse `bots.is_default` (already one per user via partial unique index). The migration creates a default bot for every user lacking one, using the same defaults as `app/services/users.py`. `DELETE /api/v1/bots/{id}` on the default bot returns `409` (`default_bot_undeletable`). Duplicates are always `is_default=false`; no request schema accepts `is_default`.
- **`management_audit`:** `id`, `user_id` (FK users CASCADE), `actor_bot_id` (FK bots SET NULL), `conversation_id` (FK conversations SET NULL), `message_id` (FK messages SET NULL), `action` (tool name), `target_type` (`bot`|`room`|`workflow`), `target_id` (UUID nullable), `before` (JSONB nullable), `after` (JSONB nullable), `created_at`. Never store secrets.
- **`workflows`:** `id`, `user_id` (CASCADE), `room_id` (FK conversations CASCADE), `name` (120), `description` (text, when to use it), `rules` (text, how the team collaborates), `is_default` (bool; partial unique index on `room_id WHERE is_default`), `steps` (JSONB list), `created_at`, `updated_at`.
  - Step object: `{"id": "<uuid>", "title": str, "bot_ids": [uuid, ...], "instructions": str, "mode": "sequential" | "parallel"}`. 1–20 steps, 1–10 bots per step. On write, every `bot_id` must be a current room participant (`422` otherwise).
- **`conversations`:** `routing_mode` gains `'leader'`. Migration sets every room to `'leader'` and `coordinator_bot_id` to its existing coordinator or else its lowest-`position` participant. Add `workflow_max_turns INTEGER NOT NULL DEFAULT 20` (1..50).
- **`messages`:** add `team_role VARCHAR(16) NULL` (`leader_plan` | `member` | `final_answer`), `workflow_id UUID NULL` (FK workflows SET NULL), `workflow_step_index INTEGER NULL`, `workflow_step_title VARCHAR(120) NULL`.
- Downgrade must work on PostgreSQL 16 (map `'leader'` back to `'coordinator'`; use unprefixed constraint names).

### 17.2 Default-bot management tools
Registered only when `bot.is_default` is true and the run is an interactive, user-started chat or a room turn in which the default bot is the leader. Never in routines, delegated runs, or workflow member steps. Each tool re-checks `is_default` and `user_id` server-side at execution. There is no setting to enable them on other bots.
- Read: `list_bots()`, `inspect_bot(bot, include?: [config, memories, conversations, routines, delegations, groups])`, `list_groups()`, `inspect_group(group)`, `list_workflows(group?)`.
- Write: `create_bot(name, description?, system_prompt, provider_id?, model_id?, temperature?, enabled_tools?, execution_policy?)`, `update_bot(bot, ...fields)`, `delete_bot(bot)`, `create_group(title, members, leader?, instructions?)`, `update_group(group, title?, instructions?)`, `add_group_member(group, bot)`, `remove_group_member(group, bot)`, `set_group_leader(group, bot)`, `create_workflow(group, name, description?, rules?, steps, is_default?)`, `update_workflow(workflow, ...fields)`, `delete_workflow(workflow)`.
- References accept a UUID or a case-insensitive exact name; ambiguous names return `ambiguous_name` with candidates.
- `create_bot` defaults provider/model to the default bot's. Providers and MCP servers must be ones the user can already use. `update_bot`/`delete_bot` cannot target the default bot itself.
- Limits: at most `DEFAULT_BOT_MAX_CREATES_PER_RUN=5` bots per run and `DEFAULT_BOT_MAX_BOTS=50` existing bots per user that were created by the default bot (counted from `management_audit` `create_bot` rows whose target still exists). Exceeding either returns a clear error.
- **Approval (matches AC-14.7):** every write tool requires Approve/Deny under `safe_reads_auto` and `approve_every`. Under `auto_all` writes run automatically, except `delete_bot`, `delete_workflow`, enabling `shell`, setting `auto_all`, and attaching MCP servers, which always require approval. Read tools never need approval.
- Every successful write records `management_audit` and emits SSE `workspace_changed` `{entity: "bot"|"room"|"workflow", action: "created"|"updated"|"deleted", id}`.
- The default bot gets an injected system-prompt section describing its role and a compact roster of the user's bots and groups.

### 17.3 Leader routing
- `RoomCreateRequest`/`RoomUpdateRequest` accept `leader_bot_id` (alias of `coordinator_bot_id`) and `workflow_max_turns`. `routing_mode` still accepts legacy `round_robin`/`coordinator` from older clients but always stores `'leader'`. `RoomOut` adds `leader_bot_id`, `workflow_max_turns`, `default_workflow_id`, and keeps `coordinator_bot_id` equal to `leader_bot_id`.
- New rooms default the leader to the first participant. Removing or deleting the leader promotes the lowest-`position` remaining participant.
- Every user message goes to the leader. `@mentions` do not change routing; the leader is told which members were mentioned and instructed to involve them.
- Run phases:
  1. **Leader turn** (`team_role=leader_plan`). The leader sees the roster, mentioned members and the group's workflows, and has leader-only tools `run_workflow(workflow?, start_step?)`, `assign_to_member(bot, task)` and `skip_workflow()`. These tools only schedule work for phase 2.
  2. If nothing was scheduled and the group has a default workflow and the leader did not call `skip_workflow`, schedule the default workflow.
  3. If still nothing is scheduled, the phase-1 message is relabeled `final_answer` and the run ends.
  4. **Member work** (`team_role=member`): workflow steps in order, then ad-hoc assignments. Each member turn gets the user's request, workflow rules, step instructions and earlier outputs. `parallel` steps run members concurrently with the same inputs. Member turns do not enqueue `@mention` follow-ups and cannot use leader or management tools.
  5. **Final answer** (`team_role=final_answer`): the leader writes the answer from all member outputs.
- Removed or non-member bots in a step are skipped with a `notice`. A failed member turn stops the remaining steps; the leader's closing turn may call `run_workflow(start_step=...)` once to resume before the final answer.
- Member turns count against `workflow_max_turns`, not `max_bot_turns`. Hitting the budget emits a `notice` and moves to the final answer. `max_bot_turns` no longer governs leader runs but remains in the API.
- Stop cancels the active turn(s), including parallel ones, and all remaining work. No final answer is produced after Stop.
- Member approvals surface in the room as in M4.

### 17.4 REST and SSE contract
- `GET /api/v1/rooms/{room_id}/workflows` -> `list[WorkflowOut]`
- `POST /api/v1/rooms/{room_id}/workflows` -> `WorkflowOut`
- `GET|PATCH|DELETE /api/v1/workflows/{workflow_id}` (`DELETE` -> 204)
- `WorkflowOut`: `id, user_id, room_id, name, description, rules, is_default, steps, created_at, updated_at`. Setting `is_default=true` clears the previous default.
- `GET /api/v1/management-audit?limit=50` -> `list[ManagementAuditOut]` newest first.
- `MessageOut` adds `team_role`, `workflow_id`, `workflow_step_index`, `workflow_step_title`.
- Room SSE: `turn_start`, `message_start` and `message_end` carry those four fields. New events: `workflow_start {workflow_id, workflow_name, total_steps}`, `workflow_step_start {workflow_id, step_index, step_title, mode, bot_ids}`, `workflow_step_end {workflow_id, step_index, status: completed|skipped|failed|stopped}`, `team_role_update {message_id, team_role}` (phase-1 relabel), and `workspace_changed`. All participate in the per-run `seq` replay. Parallel member tokens are keyed by `message_id`.
- All endpoints are scoped to the owning user (`404` otherwise).

### 17.5 Clients and tests
- PWA and Flutter: default-bot badge and no delete action; leader badge and leader picker in room create/settings (replace the routing-mode selector); workflow list/editor/delete in room settings; workflow step progress; member contributions labeled with step; `final_answer` highlighted; management-action cards; refresh bot, room and workflow lists on `workspace_changed`.
- Update M4 tests that assume round-robin or mention-only routing, and any test that deletes the default bot.

### 17.6 Edge-case rulings (test plan §13)
1. `is_default` sent in a bot create/update request is ignored and never changes the flag.
2. Management writes are validated before an approval is requested. Invalid targets, including `update_bot`/`delete_bot` on the default bot, and cap violations fail immediately without an approval card. Validation is repeated at execution.
3. The `delete_bot` tool archives the bot's conversations.
4. Manual bot creation is uncapped; only default-bot-created bots count toward `DEFAULT_BOT_MAX_BOTS`.
5. Group membership tools reuse the M4 participant rules and error codes (`already_participant`, `not_found`, `min_participants_required`, `max_participants_exceeded`).
6. `create_group` requires 2..10 distinct members.
7. Only successful writes are recorded in `management_audit`. Denied, expired and cancelled approvals stay in `tool_approvals`, and failures stay in the tool-call card.
8. MCP servers are set through `enabled_tools.mcp_server_ids` on `create_bot` and `update_bot`. Adding any new server always requires approval. Under `auto_all`, removing servers or leaving the list unchanged runs automatically.
9. `GET /api/v1/management-audit` `limit` defaults to 50 and accepts 1..200; otherwise `422`.
10. Stop while a management approval is pending cancels the approval, ends the run `stopped`, and changes nothing.
11. If one member of a parallel step fails, its siblings finish; the step ends `failed` and the remaining steps do not run.
12. The `DEFAULT_BOT_MAX_BOTS` check and the insert happen under a per-user database lock, so concurrent runs cannot exceed the cap.
13. `DEFAULT_BOT_MAX_CREATES_PER_RUN` is one counter per user message, shared by every turn that message triggers, including continuations after approval.
14. When the default bot leads a room, management tools are available only in its `leader_plan` turn.
15. User-driven REST workflow changes write no `management_audit` row and emit no `workspace_changed`. Other clients see them on their next fetch.
16. `inspect_bot` returns at most the last 20 messages, each truncated to 1,000 characters.
17. `workflow_step_index`, `step_index` and `run_workflow(start_step)` are 0-based; clients display them as Step N+1.
18. `team_role_update` is emitted after that message's `message_end`, so a later `message_end` cannot restore `leader_plan`.
19. Workflow REST writes accept an optional client-generated UUID `id` per step. `description`, `rules` and `instructions` are non-null strings defaulting to `""`.
