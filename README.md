# AnyBot

Self-hosted, multi-user AI assistant platform. One Linux server runs the stack with Docker Compose; users connect from an installable PWA (Milestone 1), later from native Android and Windows clients. It supports cloud LLM APIs and local model servers (Ollama / OpenAI-compatible).

Architecture and decisions: [`docs/architecture.md`](docs/architecture.md), [`docs/decisions.md`](docs/decisions.md). Requirements: [`docs/requirements.md`](docs/requirements.md).

## Repository layout

```
anybot/
├── backend/            FastAPI app (Python 3.12), tests, Dockerfile (non-root)
├── frontend/           React 19 + TypeScript + Vite + Tailwind CSS + vite-plugin-pwa
├── clients/            Milestone 3: Flutter Android / Windows clients (placeholder)
├── deploy/
│   ├── nginx/          Entrypoint image: builds the PWA bundle and serves it, proxies /api/
│   └── searxng/        Settings for the optional M2 search profile
├── docker-compose.yml
├── .env.example
├── Makefile
└── .github/workflows/ci.yml
```

## Quick start (self-hosted)

Requirements: Linux with Docker Engine and the Docker Compose plugin.

```bash
cp .env.example .env
# Edit .env: set POSTGRES_PASSWORD, JWT_SECRET and MASTER_ENCRYPTION_KEY (see below).
docker compose up -d --build
# or: make up
```

Open <http://localhost:8080> (or `HTTP_PORT`). Check the API:

```bash
curl http://localhost:8080/api/v1/health
# {"status":"ok","db":"ok","redis":"ok","version":"0.1.0"}
```

OpenAPI: <http://localhost:8080/api/v1/openapi.json>, Swagger UI: <http://localhost:8080/api/v1/docs>.

Generate secrets:

```bash
openssl rand -hex 24      # POSTGRES_PASSWORD
openssl rand -base64 48   # JWT_SECRET
openssl rand -base64 32   # MASTER_ENCRYPTION_KEY (base64 of 32 bytes)
```

Optional Milestone 2 search service (SearXNG, internal only):

```bash
docker compose --profile search up -d
```

Stop the stack (keeps volumes): `docker compose down`. **`docker compose down -v` deletes the database, uploads and workspaces.**

### Services

| Service | Image / build | Host port | Volumes |
| :--- | :--- | :--- | :--- |
| `nginx` | `deploy/nginx/Dockerfile` (builds `frontend/`, serves it with Nginx) | `${HTTP_PORT:-8080}` → 80 | — |
| `backend` | `backend/Dockerfile` (python:3.12-slim, uid 10001) | internal 8000 | `uploads` → `/data/uploads`, `workspaces` → `/data/workspaces` |
| `postgres` | `pgvector/pgvector:pg16` | internal | `pgdata` |
| `redis` | `redis:7-alpine` | internal | — (ephemeral) |
| `searxng` | `searxng/searxng` (`profiles: ["search"]`) | internal | config from `deploy/searxng/` |

Only Nginx publishes a host port. Nginx serves the PWA with SPA fallback and proxies `/api/` to `backend:8000`. For SSE streaming it sets `proxy_buffering off`, `proxy_cache off`, `X-Accel-Buffering: no`, HTTP/1.1 and 3600 s read/send timeouts. `client_max_body_size` is `MAX_UPLOAD_BYTES` rounded up to MiB plus 3 MiB (28m by default).

The backend entrypoint runs `alembic upgrade head` when `alembic.ini` exists, then starts uvicorn.

## Environment variables

See [`.env.example`](.env.example). Summary:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `HTTP_PORT` | `8080` | Host port published by Nginx (`APP_PORT` is accepted as an alias) |
| `PUBLIC_URL` | `http://localhost:8080` | Public URL of the server |
| `CORS_ORIGINS` | empty | Comma-separated extra allowed origins (dev servers, native clients) |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | `anybot` / `anybot` / `change-me` | Database credentials |
| `DATABASE_URL` | local URL | For backend development outside Docker; Compose builds the in-stack URL from `POSTGRES_*` |
| `REDIS_URL` | `redis://redis:6379/0` | Redis connection |
| `JWT_SECRET` | `change-me` | HS256 signing secret for access tokens |
| `MASTER_ENCRYPTION_KEY` | `change-me-...` | Base64 32-byte AES-256-GCM key for provider API keys |
| `ACCESS_TOKEN_TTL_MINUTES` / `REFRESH_TOKEN_TTL_DAYS` | `15` / `30` | Token lifetimes |
| `AUTH_RATE_LIMIT_ATTEMPTS` / `AUTH_RATE_LIMIT_WINDOW_SECONDS` | `10` / `300` | Auth rate limit |
| `ADMIN_EMAIL` / `ADMIN_USERNAME` / `ADMIN_PASSWORD` | empty | Optional first-admin seed |
| `MAX_UPLOAD_BYTES` | `26214400` | Upload limit (25 MiB); Nginx allows this plus 3 MiB (default 28m) |
| `MAX_UPLOAD_MB` | unset | Optional Nginx-only alternative in MiB |
| `UPLOADS_DIR` / `WORKSPACES_DIR` | `/data/uploads` / `/data/workspaces` | Storage paths |
| `SEARXNG_URL`, `SEARCH_PROVIDER`, `BRAVE_API_KEY`, `TAVILY_API_KEY`, `SERPER_API_KEY` | — | M2 web search |
| `SANDBOX_*` | — | M2 sandbox limits |

`.env` is gitignored. Never commit real secrets.

## Local development

### Backend

```bash
# Start only the dependencies (they publish no host ports, so run them directly for dev):
docker run -d --name anybot-dev-pg -e POSTGRES_USER=anybot -e POSTGRES_PASSWORD=change-me \
  -e POSTGRES_DB=anybot -p 5432:5432 pgvector/pgvector:pg16
docker run -d --name anybot-dev-redis -p 6379:6379 redis:7-alpine

cd backend
uv venv --python 3.12 .venv          # or: python3.12 -m venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
export DATABASE_URL=postgresql+asyncpg://anybot:change-me@localhost:5432/anybot
export REDIS_URL=redis://localhost:6379/0
.venv/bin/uvicorn app.main:app --reload --port 8000
.venv/bin/ruff check . && .venv/bin/pytest
```

`GET /api/v1/health` returns `{"status":"ok","db":"ok","redis":"ok","version":"..."}` with HTTP 200 when PostgreSQL and Redis answer, and HTTP 503 with `"status":"degraded"` and `"error"` for the failing dependency otherwise.

### Frontend

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173; proxies /api to http://localhost:8000 (VITE_DEV_API_TARGET to change)
npm run lint
npm run typecheck
npm test
npm run build      # dist/ with manifest.webmanifest and sw.js
```

The service worker precaches the app shell and static assets. Requests under `/api/` are network-only, and SPA navigation fallback excludes `/api/` (ADR-004).

### Make targets

`make help` lists targets: `up`, `up-search`, `down`, `restart`, `logs`, `ps`, `build`, `compose-config`, `migrate`, `backup`, `lint`, `test`, `backend-dev`, `frontend-dev`, and more.

## TLS / reverse proxy in front of AnyBot

The stack serves plain HTTP. Terminate TLS with Caddy, Traefik, host Nginx or `tailscale serve`, forwarding to `127.0.0.1:${HTTP_PORT}`. The outer proxy must also avoid buffering SSE responses and use long read timeouts:

- **Caddy:** `reverse_proxy 127.0.0.1:8080 { flush_interval -1 }`
- **Traefik:** no response buffering by default; keep `responseForwarding.flushInterval` at its default (or negative) and raise timeouts if you changed them.
- **host Nginx:** in the `location /` that proxies to AnyBot set `proxy_http_version 1.1;`, `proxy_buffering off;`, `proxy_cache off;`, `proxy_read_timeout 3600s;`, `proxy_set_header Connection '';` and forward `X-Forwarded-For` / `X-Forwarded-Proto`.
- **Tailscale Serve:** `tailscale serve --bg 8080`.

Also make sure the outer proxy allows request bodies of at least `client_max_body_size` (28m by default).

## Backups

Back up three things, plus the master key:

1. PostgreSQL: `docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > db.dump`
2. Uploads volume and 3. workspaces volume (tar archives).

`make backup` writes all three to `backups/<timestamp>/`.

Also store `MASTER_ENCRYPTION_KEY` (and `JWT_SECRET`) from `.env` somewhere safe and separate from the database dump. If `MASTER_ENCRYPTION_KEY` is lost, stored provider API keys cannot be decrypted and every user must re-enter them.

Restore: start `postgres`, run `pg_restore -U <user> -d <db> --clean db.dump`, extract the tar archives back into the `uploads` and `workspaces` volumes, restore the same `MASTER_ENCRYPTION_KEY`, then start the rest of the stack.

## Master key rotation

`MASTER_ENCRYPTION_KEY` encrypts LLM provider keys (and M2 MCP secrets) with AES-256-GCM. To rotate it:

1. Back up the database and the current key.
2. Run the re-encryption procedure (decrypt every stored secret with the old key and re-encrypt it with the new key) once the backend provides it.
3. Set the new `MASTER_ENCRYPTION_KEY` in `.env` and restart the backend.
4. Verify providers still pass "Test Connection", then retire the old key.

Changing `JWT_SECRET` invalidates outstanding access tokens; users simply sign in again (refresh tokens are opaque and stored hashed).

## CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs backend ruff + pytest (with Postgres and Redis services), frontend lint + typecheck + unit tests + build, `docker compose config` validation, and builds the backend, frontend and Nginx images.
