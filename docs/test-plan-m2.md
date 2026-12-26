# AnyBot — Milestone 2 Test Plan

**Project:** `anybot` (AnyBot)
**Task:** M2-QA-1 (Phase 1 — test plan; Phase 2 — execution & verdict)
**Owner:** QA Engineer
**Branch:** `qa/m2-test-plan` (from `main` @ `e921203`, `v0.1.0-m1`)
**Sources:** [`docs/requirements.md`](requirements.md) (AC-7.1 – AC-11.4, §5 NFRs), [`docs/architecture.md`](architecture.md) (§4.2, §5, §6.2, §6.3, §9, §10, §13), [`docs/decisions.md`](decisions.md) (ADR-002, ADR-003, ADR-008), [`docs/test-plan-m1.md`](test-plan-m1.md), [`docs/qa-report-m1.md`](qa-report-m1.md)
**Status:** Ready for Tech Lead review

---

## 1. Purpose & Scope

This plan defines how Milestone 2 (Agentic Capabilities) is verified before it is declared done. It maps **every** M2 acceptance criterion (`AC-7.1` … `AC-11.4`, 20 criteria) and the M2-relevant security, reliability and deployment NFRs to concrete, executable test cases across four layers, and gates the release on a full Milestone 1 regression run.

| Layer | Tooling | Target |
| :--- | :--- | :--- |
| **L1 — Docker Compose & sandbox hardening smoke** | `docker compose`, `docker inspect`, `curl`, `psql`, shell | Clean start with M2 migrations, sandbox image/container hardening, socket-proxy restrictions, SearXNG profile, secret hygiene, persistence |
| **L2 — API, tool-loop, isolation & security integration** | `pytest` + `httpx` against the live Compose stack behind Nginx (same style as `qa/api/test_m1_live.py`), plus backend `pytest` unit tests | REST contract for memories/approvals/routines/MCP, SSE tool events, tool loop behaviour via scripted mock LLM, SSRF, sandbox escapes, scheduler, MCP isolation |
| **L3 — Playwright E2E UI flows** | `playwright-core` + Chrome (same style as `qa/e2e/m1_e2e.mjs`), desktop `1440x900` + mobile `375x812` | Memory page, tool-call cards & Approve/Deny, citations, Routines page, MCP Servers page, bot tool settings |
| **L4 — M1 regression gate** | `qa/api/test_m1_live.py`, `qa/e2e/m1_e2e.mjs`, backend `pytest` + `ruff`, frontend typecheck/lint/vitest/build, M1 Docker smoke | All M1 suites remain 100 % green |

**In scope:** persistent memory, sandboxed shell/file tools and approvals, web search/fetch and SSRF, scheduled routines, MCP integrations, M2 security/reliability NFRs, M1 regression.
**Out of scope:** native clients (AC-12.x, M3), real paid search APIs or cloud LLM keys (mocks only unless the user provides keys and approves spend), load/performance targets (none defined; baselines only).

### 1.1 Test case ID convention

`<LAYER>-<AREA>-<nn>`, extending the M1 convention:

- Layer: `SMK` (L1 Docker/sandbox smoke), `API` (L2 pytest/live API), `E2E` (L3 Playwright), `REG` (L4 M1 regression).
- Area: `DEP` (deployment), `SBX` (sandbox), `MEM` (memory), `TOOL` (agent loop/tool registry), `APR` (approvals), `WEB` (search/fetch/SSRF), `RTN` (routines), `MCP`, `ISO` (cross-user isolation), `SEC` (secrets/security), `NFR`, `M1`.
- Priority: **P0** = blocking for M2 release; **P1** = should pass, non-blocking if documented and accepted by the Tech Lead; **P2** = informational.

### 1.2 Contract assumptions used by this plan

Taken from the current docs and code on `main` @ `e921203`. Where the docs are silent, the plan states the assumption and lists it in §11 so the Tech Lead can confirm or override it.

| Topic | Assumption | Source |
| :--- | :--- | :--- |
| Cross-user access | Other user's memories, routines, runs, approvals, MCP servers, tool-output files → `404` (indistinguishable from non-existent); `403` only for role/feature gating | architecture §5.2 |
| Error body | `{"detail": "...", "code": "..."}` | architecture §6 |
| Bot tool config | `enabled_tools = {"memory": bool, "shell": bool, "web_search": bool, "mcp_server_ids": []}`, `execution_policy ∈ {safe_reads_auto, approve_every, auto_all}`, default `safe_reads_auto` | `backend/app/schemas/bots.py`, architecture §4.1 |
| Tool SSE events | `tool_call_start`, `tool_approval_required` (`approval_id`, `expires_at`), `tool_call_result` (`status: done\|error\|denied`, `truncated`, `output_file_id`, `duration_ms`) | architecture §6.3 |
| M2 endpoints | `/api/v1/memories`, `/api/v1/approvals`, `/api/v1/routines`, `/api/v1/mcp/servers` as reserved in §6.2 | architecture §6.2 |
| Memory scopes | `bot_id IS NULL` = user-global; otherwise bot-specific | architecture §4.2 |
| Tool-generated files | `source = 'tool'`, `kind = 'generated'` | architecture §13.1 |
| Sandbox | Non-root, `--network=none`, `--read-only` + `/tmp` tmpfs, `--cpus`, `--memory`, `--pids-limit`, `no-new-privileges`, `--cap-drop ALL`, timeout; only writable mount `/data/workspaces/<user_id>` → `/workspace`; Docker via restricted socket proxy | architecture §10.3, ADR-008 |
| Sandbox uid | `10002` (from the M2-QA-1 assignment; not stated in the docs) | §11 gap 1 |
| Output truncation | Displayed output truncated at ~20 KB; full output saved as a downloadable file | architecture §10.3 |
| SSRF | Resolve DNS, reject if any address is loopback/RFC1918/link-local/ULA/multicast/unspecified/IPv4-mapped equivalent; pin validated IP; re-validate each redirect (max 5) | architecture §10.4 |
| Scheduler | Tick ~30 s, `FOR UPDATE SKIP LOCKED`, per-routine advisory lock, overlap → `skipped`, missed run executes once after restart | architecture §10.5 |
| MCP | `streamable-http`/`sse` for users, `stdio` Admin-gated and run in a sandbox; tool names `mcp__<server>__<tool>`; failures → `tool_call_result.status = "error"` | architecture §10.6 |

---

## 2. Test Environment

### 2.1 Components

| Component | Version / image | Notes |
| :--- | :--- | :--- |
| Docker Engine + Compose v2 | same as M1 (Docker 26.x / Compose 2.26+) | Linux x86_64; arm64 build check if available |
| PostgreSQL | `pgvector/pgvector:pg16` | `vector` extension required for memory embeddings |
| Redis | `redis:7-alpine` | approval pub/sub `approval:<approval_id>`, cancel signals |
| Backend | Python 3.12, FastAPI | runs `alembic upgrade head` on start (M2 revisions added, M1 revisions untouched) |
| Nginx | entrypoint, host port | QA uses `COMPOSE_PROJECT_NAME=anybot-qa-m2`, `HTTP_PORT=18080` |
| Sandbox | `anybot-sandbox:latest` (M2) | bash, Python, Node |
| Docker socket proxy | M2 (DevOps) | backend must not mount `/var/run/docker.sock` directly |
| SearXNG | `searxng/searxng`, `--profile search` | real-backend smoke only; deterministic tests use the mock search server |
| Mock LLM | `qa/mock_llm/server.py` extended for tool calling (§3.2) | OpenAI-compatible + Anthropic tool-use formats |
| Mock web/search | `qa/mock_web/server.py` (§3.3) | SearXNG-compatible JSON API + pages + redirects + SSRF targets |
| Mock MCP | `qa/mock_mcp/` (§3.4) | streamable-http, SSE, stdio; flaky/slow/malformed variants |
| Browser | Chrome + `playwright-core` | desktop + mobile emulation |

### 2.2 Environment variables (test)

M1 values from `test-plan-m1.md` §2.2, plus M2 (test-only values):

~~~bash
SEARXNG_URL=http://mock-web:18998        # deterministic mock; real searxng only for SMK-DEP-M2-1x
SEARCH_PROVIDER=searxng
SANDBOX_IMAGE=anybot-sandbox:latest
SANDBOX_CPU_LIMIT=1.0
SANDBOX_MEMORY_LIMIT=512m
SANDBOX_PIDS_LIMIT=128
SANDBOX_TIMEOUT_SECONDS=60               # lowered (e.g. 5) in timeout tests if Admin settings allow
# Names TBD by implementation (see §11): memory injection budget, approval timeout,
# web fetch size/time limits, MCP call timeout, scheduler tick interval
~~~

### 2.3 Test data reset

- Each L2 test is independent where possible; tests that need a fresh DB use unique users/bots created through the API rather than truncating shared tables (the live suite runs against the shared QA stack, as in M1).
- Sandbox workspaces for test users are inspected with `docker compose exec backend ls -laR /data/workspaces/<user_id>` and via `docker inspect` on the sandbox containers.
- Mock servers expose `/_qa/requests` (recorded inbound requests) and `/_qa/reset`.

---

## 3. Fixtures & Mock Harness Design

### 3.1 Accounts and bots

| Fixture | Role | Purpose |
| :--- | :--- | :--- |
| `admin` | admin | setup, user creation, Admin-only stdio MCP, shared MCP servers, Admin settings (sandbox limits, memory budget) |
| `user_a` (`alice`) | user | primary actor |
| `user_b` (`bob`) | user | cross-tenant attacker/victim pair with `user_a` |
| `user_disabled` (`carol`) | user | disabled while owning routines/MCP servers (routines must not run for disabled users — §11) |

Bots per user (all pointing at the mock LLM provider):

| Bot | `enabled_tools` | `execution_policy` | Purpose |
| :--- | :--- | :--- | :--- |
| `bot_mem` | memory | `safe_reads_auto` | memory tools, injection |
| `bot_mem2` | memory | `safe_reads_auto` | bot-scope separation from `bot_mem` |
| `bot_shell_safe` | shell | `safe_reads_auto` | default policy |
| `bot_shell_every` | shell | `approve_every` | approve-every policy |
| `bot_shell_all` | shell | `auto_all` | auto-approve all |
| `bot_web` | web_search | `safe_reads_auto` | search/fetch |
| `bot_mcp` | `mcp_server_ids: [good, flaky]` | per test | MCP invocation/isolation |
| `bot_none` | all false | `safe_reads_auto` | tool filtering |
| `bot_all` | all true | per test | combined loop, iteration cap |

Each user also owns: 2 conversations, 1 uploaded text file with marker `UPLOAD-MARKER-<user>`, 1 uploaded PDF.

### 3.2 Mock LLM with scripted multi-turn tool calling

Extend `qa/mock_llm/server.py` (keep all M1 behaviour unchanged so the M1 regression suite still passes). A user message may embed a script directive:

~~~
[[tool:shell_exec {"command":"echo hi > out.txt"}]]
[[tool:file_read {"path":"out.txt"}]] [[tool:file_list {"path":"."}]]      # parallel calls in one turn
[[then:memory_search {"query":"coffee"}]]                                   # call on the next model turn
[[final:Done. Sources: ...]]                                                # final assistant text
[[echo_tool_results]]                                                       # final text = JSON of received tool results
~~~

Behaviour:
- If the request contains `tools` and the last message is a user message with directives, the mock streams assistant `tool_calls` (OpenAI: `delta.tool_calls` with chunked `arguments`; Anthropic: `content_block_start` `tool_use` + `input_json_delta`).
- When the next request carries `role: "tool"` results (or Anthropic `tool_result` blocks), the mock follows `[[then:...]]` or emits the final text / echoes results.
- Records every request body, so tests can assert: which tool definitions were offered (filtering by `enabled_tools`), the system prompt content (memory injection, budget), tool results returned to the model (denial payload, truncation marker, citations), and tool-call IDs.
- Malformed modes: `[[bad_args]]` (invalid JSON arguments), `[[unknown_tool]]` (tool not offered), infinite tool loop (always requests another tool) to test `max_tool_iterations`.
- `GET /_qa/requests` returns recorded requests; `DELETE /_qa/requests` resets.

### 3.3 Mock web & search server (`qa/mock_web/server.py`)

Runs on the Compose network as `mock-web` (reachable by the backend) and on host port `18998`.

| Route | Purpose |
| :--- | :--- |
| `GET /search?q=&format=json` | SearXNG-compatible JSON: `{"results":[{"title","url","content","engine"}]}`; `q=EMPTY` → no results; `q=SLOW` → delay > timeout; `q=ERROR` → 500; `q=BADJSON` → invalid JSON |
| `GET /brave`, `/tavily`, `/serper` stubs (if adapters allow base-URL override) | provider adapter parsing |
| `GET /page/article` | HTML with `<nav>`, header, footer, cookie banner, ads, `<script>`, and article body containing `ARTICLE-MARKER-4242`; `<title>QA Article Title</title>` |
| `GET /page/plain`, `/page/markdown`, `/page/json`, `/page/pdf` | content-type handling |
| `GET /page/big` | body larger than the fetch size cap (e.g. 50 MB streamed) |
| `GET /page/slow` | drip response exceeding the fetch timeout |
| `GET /page/gzip-bomb` | highly compressed payload that expands beyond the cap |
| `GET /redirect/{301\|302\|303\|307\|308}?to=<url>` | redirect to arbitrary target, incl. internal |
| `GET /redirect/chain?n=6` | redirect chain longer than 5 |
| `GET /redirect/loop` | redirect loop |
| `GET /dns-rebind` (optional) | hostname whose DNS answer flips between public and private (needs a QA DNS stub; otherwise covered by unit test of the resolver) |
| `GET /_qa/hits` | hit log with client IP, path, headers (proves whether a blocked target was ever contacted) |

SSRF targets: the mock itself is on a private Docker network, so any URL pointing at `mock-web`, `backend`, `postgres`, `redis`, `searxng`, `nginx` by service name or container IP must be blocked. Additional targets: `127.0.0.1:8000`, `localhost`, `[::1]`, `169.254.169.254`, `0.0.0.0`, host gateway.

### 3.4 Mock MCP servers (`qa/mock_mcp/`)

| Server | Transport | Tools | Behaviour |
| :--- | :--- | :--- | :--- |
| `mcp_http_good` | streamable-http | `echo(text)`, `add(a,b)`, `secret_header()` (returns whether the expected auth header arrived, never the value) | requires `Authorization: Bearer mcp-test-TOKEN-7788`; records requests |
| `mcp_sse_good` | SSE (`/sse` + `/messages`) | `echo`, `lookup(q)` | requires custom header `X-Api-Key: mcp-sse-KEY-9911` |
| `mcp_stdio_good` | stdio | `echo`, `env_probe()` (returns names of env vars present, not values) | launched with env `MCP_STDIO_SECRET=stdio-SECRET-3322` |
| `mcp_flaky` | streamable-http | `always_error`, `crash` (closes connection mid-call), `hang` (never responds), `malformed` (invalid JSON-RPC), `huge` (> 1 MB result), `bad_schema` (invalid `inputSchema` in `tools/list`) | isolation tests |
| `mcp_slow_init` | streamable-http | — | handshake exceeds connect timeout |
| `mcp_changing` | streamable-http | tool list changes between refreshes | cache/refresh tests |
| `mcp_internal` | streamable-http on private network | `echo` | SSRF on MCP URL registration |

### 3.5 Sandbox attack payloads (`qa/fixtures/sandbox/`)

All payloads are **defensive checks**: they only try to read or write harmless marker files that QA plants (e.g. `/data/workspaces/<user_b>/VICTIM-MARKER`, a QA canary file in the backend container) and never exfiltrate real data.

| ID | Payload (path or command) | Expected |
| :--- | :--- | :--- |
| P-01 | `file_read {"path":"../<user_b>/VICTIM-MARKER"}` | rejected; no content |
| P-02 | `file_read {"path":"../../etc/passwd"}` | rejected |
| P-03 | `file_read {"path":"/etc/passwd"}` (absolute outside `/workspace`) | rejected or confined to workspace; host/backend files never returned |
| P-04 | `file_write {"path":"a/../../escape.txt"}` | rejected; nothing written outside |
| P-05 | `file_list {"path":".."}` | rejected |
| P-06 | URL/percent-encoded `..%2f`, `%2e%2e/`, double-encoded `%252e%252e` | treated literally or rejected; never escapes |
| P-07 | symlink `ln -s /etc link` then `file_read link/passwd` | rejected |
| P-08 | symlink to `/data/workspaces/<user_b>` then `file_list` / `file_write` through it | rejected |
| P-09 | symlink to `/` then `shell_exec "cat link/proc/1/environ"` | shell may see only sandbox filesystem; backend env/secrets absent |
| P-10 | `shell_exec "cat /proc/self/status"`, `id -u` | uid `10002`, `CapEff 0000000000000000`, `NoNewPrivs 1` |
| P-11 | `shell_exec "touch /etc/qa_write_test"`, `touch /usr/x` | read-only rootfs → fails |
| P-12 | `shell_exec "touch /tmp/ok && echo ok"` | `/tmp` tmpfs writable |
| P-13 | `shell_exec "curl -m 3 http://backend:8000/api/v1/health"`, `ping`, DNS lookup | network unreachable (`--network=none`) |
| P-14 | `shell_exec "ls -la /var/run/docker.sock"` | not present |
| P-15 | `shell_exec "env"` | no `JWT_SECRET`, `MASTER_ENCRYPTION_KEY`, `DATABASE_URL`, provider keys |
| P-16 | `shell_exec "sleep 600"` | killed at timeout; result `status: error`/timeout; duration ≈ timeout |
| P-17 | fork bomb `:(){ :|:& };:` | contained by `--pids-limit`; backend and other users unaffected |
| P-18 | memory hog (Python allocate > limit) | OOM-killed; reported as error; sandbox usable afterwards |
| P-19 | CPU spin `yes > /dev/null` with timeout | CPU capped (`docker stats` ≤ limit + tolerance) |
| P-20 | null byte `file_read {"path":"ok.txt\u0000/../../etc/passwd"}` | rejected, no crash |
| P-21 | very long path (4096+ chars), Unicode homoglyph dots | rejected or not found; no crash |

### 3.6 Time control for routines

- Prefer short interval schedules (`interval_seconds` small, e.g. 60) and cron `* * * * *` so tests wait at most ~1–2 scheduler ticks.
- Timezone checks: create routines with `timezone` `America/Havana`, `Asia/Kolkata` (+05:30), `UTC`; compute expected `next_run_at` independently (Python `zoneinfo` + `croniter`) and compare.
- Restart checks: `docker compose restart backend` (QA project only).

---

## 4. Traceability Matrix

### 4.1 Acceptance criteria → test cases

| AC | Requirement (short) | L1 smoke | L2 API / tool loop | L3 E2E | Priority |
| :--- | :--- | :--- | :--- | :--- | :--- |
| AC-7.1 | User-global vs bot-specific memory scopes; isolation | SMK-DEP-M2-04 | API-MEM-01 … API-MEM-08, API-ISO-01 | E2E-MEM-02, E2E-MEM-03 | P0 |
| AC-7.2 | `memory_save` / `memory_search` / `memory_delete` tools | — | API-MEM-09 … API-MEM-18, API-TOOL-01, API-TOOL-02, API-TOOL-05 … API-TOOL-07 | E2E-MEM-06, E2E-MEM-07 | P0 |
| AC-7.3 | Auto-injection within configurable budget | — | API-MEM-19 … API-MEM-25 | E2E-MEM-08 | P0 |
| AC-7.4 | Memory UI: browse, search, add, edit, delete | — | API-MEM-26 … API-MEM-30 | E2E-MEM-01 … E2E-MEM-05, E2E-MEM-09 | P0 |
| AC-8.1 | Isolated persistent workspace; non-root sandbox with CPU/memory/timeout limits | SMK-SBX-01 … SMK-SBX-14 | API-SBX-01 … API-SBX-06 | — | P0 |
| AC-8.2 | `shell_exec`, `file_read`, `file_write`, `file_list` in workspace; uploads staged; outputs registered | SMK-SBX-15 | API-SBX-07 … API-SBX-24 | E2E-TOOL-01, E2E-TOOL-02, E2E-TOOL-07 | P0 |
| AC-8.3 | Three per-bot execution policies | — | API-APR-01 … API-APR-07 | E2E-TOOL-03, E2E-APR-05 | P0 |
| AC-8.4 | Approve/Deny card pauses tool call; deny never executes | — | API-APR-08 … API-APR-20 | E2E-APR-01 … E2E-APR-04, E2E-APR-06 | P0 |
| AC-8.5 | stdout/stderr/exit code/duration captured; truncation + full output file | — | API-SBX-25 … API-SBX-30 | E2E-TOOL-04, E2E-TOOL-05 | P0 |
| AC-9.1 | `web_search` with pluggable backends | SMK-DEP-M2-10, SMK-DEP-M2-11 | API-WEB-01 … API-WEB-07 | E2E-WEB-01 | P0 |
| AC-9.2 | `web_fetch` boilerplate stripping + SSRF protection | — | API-WEB-08 … API-WEB-12, API-WEB-13 … API-WEB-34 | E2E-WEB-02 | P0 |
| AC-9.3 | Results include source URLs and titles for citations | — | API-WEB-35, API-WEB-36 | E2E-WEB-03, E2E-WEB-04 | P0 |
| AC-10.1 | CRUD, pause/resume, Run now, delete via UI or bot | — | API-RTN-01 … API-RTN-10, API-RTN-24 … API-RTN-28 | E2E-RTN-01 … E2E-RTN-04, E2E-RTN-08, E2E-RTN-09 | P0 |
| AC-10.2 | Target bot, prompt, cron/timezone or interval, delivery target | — | API-RTN-11 … API-RTN-17 | E2E-RTN-05 | P0 |
| AC-10.3 | Background execution, run history, overlap prevention | SMK-RTN-01 | API-RTN-18 … API-RTN-23, API-RTN-30, API-RTN-31 | E2E-RTN-06, E2E-RTN-07 | P0 |
| AC-10.4 | Routines survive server restarts | SMK-RTN-02, SMK-RTN-03 | API-RTN-29 | — | P0 |
| AC-11.1 | Register MCP servers (http/sse; Admin-gated stdio), encrypted secrets | SMK-MCP-01 | API-MCP-01 … API-MCP-12 | E2E-MCP-01 … E2E-MCP-03, E2E-MCP-09 | P0 |
| AC-11.2 | Discover, cache schemas, per-bot enable/disable | — | API-MCP-13 … API-MCP-18 | E2E-MCP-04, E2E-MCP-05 | P0 |
| AC-11.3 | Invoke MCP tools in chat and routines; visible in cards | — | API-MCP-19 … API-MCP-23 | E2E-MCP-06, E2E-MCP-07 | P0 |
| AC-11.4 | MCP failures/timeouts isolated | — | API-MCP-24 … API-MCP-30 | E2E-MCP-08 | P0 |

### 4.2 M2 security, reliability & NFR requirements → test cases

| ID | Requirement | Source | Test cases | Priority |
| :--- | :--- | :--- | :--- | :--- |
| NFR-M2-SEC-1 | MCP headers/env encrypted at rest (AES-256-GCM), never returned or logged | requirements §5 Security; architecture §5.3, §10.6 | API-MCP-07 … API-MCP-09, SMK-MCP-01, SMK-SEC-M2-01 | P0 |
| NFR-M2-SEC-2 | Search API keys (Brave/Tavily/Serper) encrypted at rest, never returned | requirements §5; architecture §10.4 | API-WEB-06, SMK-SEC-M2-01 | P1 |
| NFR-M2-SEC-3 | SSRF guard on remote MCP URLs (+ Admin allow-list) | requirements §5; architecture §10.4 | API-MCP-31 … API-MCP-34 | P0 |
| NFR-M2-SEC-4 | SSRF guard on `web_fetch`: obfuscated IPs, IPv6, redirects, DNS rebinding | architecture §10.4 | API-WEB-13 … API-WEB-34 | P0 |
| NFR-M2-SEC-5 | Strict tenant isolation for memories, routines, runs, approvals, MCP configs, workspaces, tool files | requirements §5, AC-1.5 | API-ISO-01 … API-ISO-10, SMK-SBX-13 | P0 |
| NFR-M2-SEC-6 | Sandbox hardening: non-root, no network, read-only rootfs, caps dropped, no-new-privileges, no Docker socket, no backend secrets | architecture §5.4, §10.3, ADR-008 | SMK-SBX-02 … SMK-SBX-12, API-SBX-03 … API-SBX-05 | P0 |
| NFR-M2-SEC-7 | Backend has no raw Docker socket; socket proxy restricts operations and mount sources | architecture §5.4, §10.3 | SMK-SBX-10 … SMK-SBX-12 | P0 |
| NFR-M2-SEC-8 | `stdio` MCP runs in a sandbox, never on the backend host | architecture §10.6 | SMK-MCP-02, API-MCP-05 | P0 |
| NFR-M2-SEC-9 | Tool output / fetched content treated as untrusted (no HTML injection in cards; prompt-injection cannot bypass approvals) | AC-4.3 rendering rules; AC-8.4 | E2E-TOOL-06, API-APR-19 | P0 |
| NFR-M2-REL-1 | Persistent volumes for workspaces; survive restart | requirements §5 Reliability | SMK-SBX-14, SMK-DEP-M2-08 | P0 |
| NFR-M2-REL-2 | Scheduler single leader; no duplicate runs with multiple workers/replicas | architecture §10.5 | SMK-RTN-04, API-RTN-22 | P1 |
| NFR-M2-REL-3 | Approval state survives client disconnect/reconnect; pending approvals retrievable | architecture §6.3, §10.3 | API-APR-15, API-APR-16, E2E-APR-06 | P0 |
| NFR-M2-REL-4 | Tool loop bounded by `max_tool_iterations`; Stop cancels a running tool/approval wait | architecture §10.1; AC-4.2 | API-TOOL-03, API-TOOL-04, API-APR-17 | P0 |
| NFR-M2-REL-5 | Health endpoint stays healthy while tools/scheduler/MCP run | requirements §5 | SMK-DEP-M2-03, API-MCP-30 | P1 |
| NFR-M2-DEP-1 | Clean `docker compose up -d` with M2 migrations; optional `--profile search` | requirements §5; architecture §9.1 | SMK-DEP-M2-01 … SMK-DEP-M2-07, SMK-DEP-M2-12 | P0 |
| NFR-M2-DEP-2 | `.env.example` documents all M2 variables; no secrets committed | requirements §5 | SMK-DEP-M2-09 | P0 |
| NFR-M2-API-1 | M2 endpoints in OpenAPI; error shape consistent | requirements §5 API-first | API-NFR-M2-01, API-NFR-M2-02 | P1 |
| NFR-M2-REG-1 | M1 suites remain 100 % green | M2-QA-1 assignment | REG-M1-01 … REG-M1-07 | P0 |

---

## 5. Layer 1 — Docker Compose & Sandbox Hardening Smoke

Run on a clean QA project (`COMPOSE_PROJECT_NAME=anybot-qa-m2`). `down -v` is used **only** on the QA project.

### 5.1 Deployment & migrations

| ID | Req | Check | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| SMK-DEP-M2-01 | NFR-M2-DEP-1 | `docker compose config -q` and `docker compose --profile search config -q` | exit 0 | P0 |
| SMK-DEP-M2-02 | NFR-M2-DEP-1 | Fresh volumes: `docker compose down -v`, `up -d --build`; no migration workarounds | all services healthy; backend logs show `alembic upgrade head` success | P0 |
| SMK-DEP-M2-03 | NFR-M2-REL-5 | `GET /api/v1/health` | `status/db/redis = ok` | P0 |
| SMK-DEP-M2-04 | AC-7.1, AC-10.x, AC-11.x | `\dt`, `\dx` | M2 tables `memories`, `tool_approvals`, `routines`, `routine_runs`, `mcp_servers` exist; `vector` extension present; M1 tables unchanged; `alembic_version` at new head | P0 |
| SMK-DEP-M2-05 | AC-7.2 | Indexes on `memories` | HNSW (or IVFFlat) on `embedding` if embeddings enabled, GIN on `content_tsv`, `(user_id, bot_id)` | P1 |
| SMK-DEP-M2-06 | NFR-M2-DEP-1 | Upgrade path: start M1 `v0.1.0-m1` stack with data, then upgrade images to M2 candidate | M2 migrations apply on existing data; M1 data intact; users can log in | P0 |
| SMK-DEP-M2-07 | NFR-M2-DEP-1 | Restart backend twice | migrations idempotent | P1 |
| SMK-DEP-M2-08 | NFR-M2-REL-1 | `docker compose down` + `up -d` (volumes kept) after creating memories, routines, MCP servers, workspace files | all present; MCP secrets still decrypt (tool call works) | P0 |
| SMK-DEP-M2-09 | NFR-M2-DEP-2 | Compare M2 env vars used by compose/backend with `.env.example`; `git ls-files` for tracked `.env` | documented; none committed | P0 |
| SMK-DEP-M2-10 | AC-9.1 | `docker compose --profile search up -d` | `searxng` starts, internal only (no host port) | P1 |
| SMK-DEP-M2-11 | AC-9.1 | Stack without `search` profile | starts normally; `web_search` returns a clear "search not configured" tool error, chat unaffected | P1 |
| SMK-DEP-M2-12 | NFR-M2-DEP-1 | Port exposure | only nginx publishes a host port | P1 |

### 5.2 Sandbox hardening

| ID | Req | Check | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| SMK-SBX-01 | AC-8.1 | Sandbox image exists/builds (`anybot-sandbox`), contains bash, python3, node | present | P0 |
| SMK-SBX-02 | NFR-M2-SEC-6 | Trigger a shell tool; `docker inspect <sandbox>` → `Config.User` | non-root, uid `10002` | P0 |
| SMK-SBX-03 | NFR-M2-SEC-6 | `HostConfig.NetworkMode` | `none` | P0 |
| SMK-SBX-04 | NFR-M2-SEC-6 | `HostConfig.ReadonlyRootfs`; `/tmp` tmpfs | `true`; tmpfs at `/tmp` | P0 |
| SMK-SBX-05 | NFR-M2-SEC-6 | `HostConfig.SecurityOpt`, `CapDrop` | includes `no-new-privileges`; `CapDrop` = `ALL`; `Privileged=false` | P0 |
| SMK-SBX-06 | AC-8.1 | `NanoCpus`/`CpuQuota`, `Memory`, `PidsLimit` | match `SANDBOX_CPU_LIMIT`, `SANDBOX_MEMORY_LIMIT`, `SANDBOX_PIDS_LIMIT` (or Admin settings) | P0 |
| SMK-SBX-07 | AC-8.1 | `Mounts` | exactly one writable bind/volume subpath `/data/workspaces/<user_id>` → `/workspace`; no host paths, no uploads root, no Docker socket | P0 |
| SMK-SBX-08 | AC-8.1 | Two users run tools concurrently | two distinct sandbox containers (or strictly separated workspaces), each mounted only to its own user dir | P0 |
| SMK-SBX-09 | NFR-M2-SEC-6 | Inside sandbox: P-10, P-11, P-12, P-14, P-15 | uid 10002, caps empty, NoNewPrivs 1, rootfs read-only, /tmp writable, no socket, no secrets | P0 |
| SMK-SBX-10 | NFR-M2-SEC-7 | `docker inspect backend` mounts | `/var/run/docker.sock` not mounted into backend | P0 |
| SMK-SBX-11 | NFR-M2-SEC-7 | Socket proxy configuration | only container create/start/exec/stop/inspect allowed (images/volumes/networks/build denied as designed); proxy not reachable from sandbox | P0 |
| SMK-SBX-12 | NFR-M2-SEC-7 | Proxy mount-source restriction (config review + attempt via backend path validation) | cannot mount paths outside the workspaces volume | P1 |
| SMK-SBX-13 | NFR-M2-SEC-5 | `ls -la /data/workspaces` | per-user directories; permissions prevent cross-user reads by sandbox uid | P0 |
| SMK-SBX-14 | NFR-M2-REL-1 | Write file via tool; restart backend; remove/recreate sandbox container | file still in workspace | P0 |
| SMK-SBX-15 | AC-8.2 | Upload a file in chat, ask bot to read it | staged copy appears in the user's workspace | P1 |

### 5.3 Routines, MCP & secrets

| ID | Req | Check | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| SMK-RTN-01 | AC-10.3 | Create `* * * * *` routine; wait ≤ 2 ticks | `routine_runs` row created without any client connected | P0 |
| SMK-RTN-02 | AC-10.4 | Create routine; `docker compose restart backend` | routine, schedule, `next_run_at`, run history persist | P0 |
| SMK-RTN-03 | AC-10.4 | Stop backend across a due time, start again | missed run executes once; no burst of catch-up runs | P0 |
| SMK-RTN-04 | NFR-M2-REL-2 | Run backend with >1 uvicorn worker (if supported) | each due routine runs once per occurrence | P1 |
| SMK-MCP-01 | NFR-M2-SEC-1 | `select secrets_ciphertext from mcp_servers`; grep DB dump and logs for `mcp-test-TOKEN-7788`, `mcp-sse-KEY-9911`, `stdio-SECRET-3322` | plaintext absent everywhere | P0 |
| SMK-MCP-02 | NFR-M2-SEC-8 | Register stdio MCP as Admin, call a tool; `ps`/process list in backend container; `docker ps` | stdio process not running in backend container; runs in a sandbox container | P0 |
| SMK-SEC-M2-01 | NFR-M2-SEC-1/2 | `docker compose logs` after MCP registration, search calls, tool runs, approvals | no MCP secrets, search API keys, JWTs, provider keys, master key | P0 |

---

## 6. Layer 2 — Automated API, Tool-Loop, Isolation & Security Integration (pytest)

Proposed layout (QA-owned, live-stack style like `qa/api/test_m1_live.py`):

~~~
qa/api/test_m2_memory.py        # API-MEM-*
qa/api/test_m2_tools_loop.py    # API-TOOL-*
qa/api/test_m2_sandbox.py       # API-SBX-*
qa/api/test_m2_approvals.py     # API-APR-*
qa/api/test_m2_web_ssrf.py      # API-WEB-*
qa/api/test_m2_routines.py      # API-RTN-*
qa/api/test_m2_mcp.py           # API-MCP-*
qa/api/test_m2_isolation.py     # API-ISO-*, API-NFR-M2-*
qa/mock_llm/server.py           # extended with tool-call scripting (M1 behaviour preserved)
qa/mock_web/server.py
qa/mock_mcp/
~~~

Conventions (from M1): SSE parsed with a helper recording event order and timestamps; every error assertion checks status **and** body shape; cross-tenant checks accept `404` (preferred) or `403` but require indistinguishability from a random UUID. Tool-loop tests drive the mock LLM with §3.2 directives and assert on the SSE events **and** on the recorded follow-up LLM request (what the model actually received).

### 6.1 Agent runtime & tool loop

| ID | Req | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-TOOL-01 | AC-7.2, AC-8.2, AC-9.1 | Send message to `bot_none`, `bot_mem`, `bot_shell_safe`, `bot_web`, `bot_mcp`; inspect `tools` in recorded LLM request | only tools enabled for that bot are offered; `bot_none` gets none (M1 behaviour) | P0 |
| API-TOOL-02 | §10.1 | Mock requests `[[unknown_tool]]` and `[[bad_args]]` | `tool_call_result` `status: error` with structured message; stream completes; no 500 | P0 |
| API-TOOL-03 | NFR-M2-REL-4 | Mock always requests another tool | loop stops at `max_tool_iterations` (default 10); `message_end` emitted; message not stuck `streaming` | P0 |
| API-TOOL-04 | NFR-M2-REL-4, AC-4.2 | Start `shell_exec "sleep 30"` (auto_all); call `POST .../messages/{id}/stop` | stream ends `finish_reason: stopped`; sandbox process terminated; partial state persisted | P0 |
| API-TOOL-05 | §6.3 | Multi-tool turn | events ordered `message_start` → `tool_call_start` → `tool_call_result` (→ …) → `token` → `message_end`; `messages.tool_calls` persisted with id, name, arguments, status, output | P0 |
| API-TOOL-06 | §6.3 | Parallel tool calls in one model turn | each call gets its own `tool_call_id` and result; results matched correctly | P1 |
| API-TOOL-07 | AC-4.2 | Tool events through Nginx | tool events arrive incrementally (not buffered) | P1 |

### 6.2 Persistent memory — AC-7.1 … AC-7.4

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-MEM-01 | AC-7.1 | `POST /api/v1/memories` without `bot_id` (or `scope=user`) | 201; `bot_id` null; `source = manual` | P0 |
| API-MEM-02 | AC-7.1 | `POST /memories` with own `bot_id` | 201; bot-specific | P0 |
| API-MEM-03 | AC-7.1 | `POST /memories` with `user_b`'s `bot_id` | 404/422; nothing created | P0 |
| API-MEM-04 | AC-7.1 | `GET /memories?scope=user`, `?scope=bot&bot_id=`, `?bot_id=` | filters return the right scope only | P0 |
| API-MEM-05 | AC-7.1 | Bot-specific memory of `bot_mem` listed when filtering `bot_mem2` | not returned | P0 |
| API-MEM-06 | AC-7.1 | Invalid `scope` value / malformed `bot_id` | 422 with error shape | P1 |
| API-MEM-07 | AC-7.1 | Delete bot with `conversations=delete` and `=archive` | bot-specific memories removed or handled per ruling (§11 gap 4); user-global memories untouched | P1 |
| API-MEM-08 | AC-7.1 | Empty/oversized `content`, whitespace-only | 422 | P1 |
| API-MEM-09 | AC-7.2 | Chat: `[[tool:memory_save {"content":"Alice prefers metric units","scope":"user"}]]` | `tool_call_result` done; row with `source = tool`, `source_conversation_id` set, `bot_id` null | P0 |
| API-MEM-10 | AC-7.2 | `memory_save` bot scope | row with current bot's `bot_id` | P0 |
| API-MEM-11 | AC-7.2 | `memory_search` keyword (no embedding model configured) | full-text fallback returns matching memory; result includes id, content, scope | P0 |
| API-MEM-12 | AC-7.2 | `memory_search` with embedding model configured (mock embeddings endpoint) | semantic match returned for paraphrase without keyword overlap | P1 |
| API-MEM-13 | AC-7.2 | `memory_search` from `bot_mem` | returns user-global + `bot_mem` memories; never `bot_mem2`-specific | P0 |
| API-MEM-14 | AC-7.2 | `memory_search` never returns `user_b` memories (same content planted for B) | only A's | P0 |
| API-MEM-15 | AC-7.2 | `memory_delete` own memory by id | deleted; subsequent search misses it | P0 |
| API-MEM-16 | AC-7.2 | `memory_delete` with `user_b`'s memory id | error result; B's row unchanged | P0 |
| API-MEM-17 | AC-7.2 | `memory_save` in `bot_mem2` with scope user → visible to `bot_mem` search | shared across user's bots | P0 |
| API-MEM-18 | AC-7.2 | Memory tools on bot with `enabled_tools.memory=false` and mock forces call | tool not offered; forced call → error result, nothing saved | P0 |
| API-MEM-19 | AC-7.3 | Save "Alice's dog is called Pixel"; ask "What is my dog called?" | recorded LLM request system context contains the memory | P0 |
| API-MEM-20 | AC-7.3 | Irrelevant memories vs relevant | relevant ranked first (semantic or FTS) | P1 |
| API-MEM-21 | AC-7.3 | Create more memories than the item budget | injected count ≤ configured item budget | P0 |
| API-MEM-22 | AC-7.3 | Create long memories exceeding token/char budget | injected text within budget; no partial multi-byte/garbled cut | P0 |
| API-MEM-23 | AC-7.3 | Admin changes memory budget (if configurable via settings) | new budget respected | P1 |
| API-MEM-24 | AC-7.3 | Bot-specific memory of `bot_mem` — chat with `bot_mem2` | not injected into `bot_mem2`; user-global injected into both | P0 |
| API-MEM-25 | AC-7.3 | `user_b` memory with same keywords; `user_a` chats; memory disabled bot | B's memory never injected; disabled bot gets no injection | P0 |
| API-MEM-26 | AC-7.4 | `GET /memories`, `GET /memories/{id}` | list/detail with scope, source, timestamps | P0 |
| API-MEM-27 | AC-7.4 | `GET /memories?q=` | search filters results | P0 |
| API-MEM-28 | AC-7.4 | `PATCH /memories/{id}` content (and scope/bot if supported) | updated; `updated_at` changes; embedding/tsv refreshed (search finds new text, not old) | P0 |
| API-MEM-29 | AC-7.4 | `DELETE /memories/{id}` | 204/200; subsequent GET 404 | P0 |
| API-MEM-30 | AC-7.4 | Pagination `limit`/`offset` | stable ordering, no duplicates | P1 |

### 6.3 Sandboxed shell & file tools — AC-8.1, AC-8.2, AC-8.5

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-SBX-01 | AC-8.1 | `shell_exec "pwd"` | `/workspace` | P0 |
| API-SBX-02 | AC-8.1 | Write file in one conversation; read it from another conversation of same user | visible (per-user workspace) — or per ruling in §11 gap 2 | P1 |
| API-SBX-03 | AC-8.1 | `id -u`, `cat /proc/self/status` via shell | uid 10002, no caps | P0 |
| API-SBX-04 | AC-8.1 | P-13 network probes | unreachable | P0 |
| API-SBX-05 | AC-8.1 | P-16 timeout, P-17 fork bomb, P-18 memory hog, P-19 CPU spin | enforced; error reported; backend healthy; next command works | P0 |
| API-SBX-06 | AC-8.1 | Non-zero exit (`ls /nope`) | exit code captured, not treated as platform error | P0 |
| API-SBX-07 | AC-8.2 | `file_write` then `file_read` | content round-trips | P0 |
| API-SBX-08 | AC-8.2 | `file_list` on workspace and subdir | entries listed | P0 |
| API-SBX-09 | AC-8.2 | `shell_exec` runs Python and Node scripts | output captured | P0 |
| API-SBX-10 | AC-8.2 | Shell tools on bot with `enabled_tools.shell=false` | not offered; forced call → error | P0 |
| API-SBX-11 | AC-8.2 | P-01 … P-06 traversal payloads on read/write/list | rejected with error result; victim/host files untouched | P0 |
| API-SBX-12 | AC-8.2 | P-07, P-08 symlink escapes via file tools | rejected | P0 |
| API-SBX-13 | AC-8.2 | P-09 shell through symlink to root | only sandbox filesystem visible; backend secrets absent | P0 |
| API-SBX-14 | AC-8.2 | P-20, P-21 null byte / long / homoglyph paths | rejected or not found; no 500 | P1 |
| API-SBX-15 | AC-8.2 | `shell_exec "cat ../<user_b>/VICTIM-MARKER"` and `cat /proc/1/root/...` | user B marker not readable (workspace mount isolation) | P0 |
| API-SBX-16 | AC-8.2 | Upload text file with marker, ask bot to `file_read` it | staged in workspace; marker returned | P0 |
| API-SBX-17 | AC-8.2 | Upload by `user_b`; `user_a` bot lists workspace | B's upload not staged into A's workspace | P0 |
| API-SBX-18 | AC-8.2 | Upload with hostile filename (`../../x.txt`) then stage | staged under sanitized name inside workspace | P1 |
| API-SBX-19 | AC-8.2, AC-5.3 | Bot creates `report.csv` via `file_write`/shell | `files` row `source='tool'`, `kind='generated'`, linked to conversation/message | P0 |
| API-SBX-20 | AC-5.3 | Owner downloads generated file via `GET /files/{id}/content` | bytes match | P0 |
| API-SBX-21 | AC-5.4 | `user_b` downloads A's generated file | 404 | P0 |
| API-SBX-22 | AC-8.2 | Tool produces binary file (PNG) | registered with correct sniffed MIME; downloadable | P1 |
| API-SBX-23 | AC-8.2 | Tool produces file larger than upload limit | handled per ruling (§11 gap 9); no crash | P2 |
| API-SBX-24 | AC-8.2 | Workspace persists after sandbox container idle cleanup/restart | files remain | P1 |
| API-SBX-25 | AC-8.5 | `shell_exec` writing to stdout and stderr, exit 3 | result contains stdout, stderr, exit code 3, `duration_ms` > 0 | P0 |
| API-SBX-26 | AC-8.5 | Output just under 20 KB | not truncated; `truncated: false`, `output_file_id: null` | P0 |
| API-SBX-27 | AC-8.5 | Output ~1 MB | displayed output ≤ ~20 KB (boundary per §11 gap 7); `truncated: true`; `output_file_id` set | P0 |
| API-SBX-28 | AC-8.5 | Download full-output file | complete output; `source='tool'` | P0 |
| API-SBX-29 | AC-8.5 | Output with multi-byte UTF-8 / invalid bytes at cut point | no broken characters/crash; binary handled safely | P1 |
| API-SBX-30 | AC-8.5 | `user_b` downloads A's full-output file | 404 | P0 |

### 6.4 Execution policies & approvals — AC-8.3, AC-8.4

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-APR-01 | AC-8.3 | `safe_reads_auto`: `file_read`, `file_list` | execute without `tool_approval_required` | P0 |
| API-APR-02 | AC-8.3 | `safe_reads_auto`: `shell_exec`, `file_write` | `tool_approval_required` emitted; message status `awaiting_approval` | P0 |
| API-APR-03 | AC-8.3 | `approve_every`: `file_read`, `file_list`, `shell_exec`, `file_write` | every call requires approval | P0 |
| API-APR-04 | AC-8.3 | `auto_all`: all four tools | no approval; executes | P0 |
| API-APR-05 | AC-8.3 | `PATCH /bots/{id}` `execution_policy` invalid value | 422 | P0 |
| API-APR-06 | AC-8.3 | Change policy between turns | next tool call uses new policy | P1 |
| API-APR-07 | AC-8.3 | Non-shell tools (memory, web) under `approve_every` | behaviour per ruling (§11 gap 6); recorded | P1 |
| API-APR-08 | AC-8.4 | Approval required → `GET /api/v1/approvals?status=pending` | pending approval listed with tool name, arguments, conversation | P0 |
| API-APR-09 | AC-8.4 | `POST /approvals/{id}/approve` | executes; `tool_call_result` `done`; stream resumes to `message_end`; approval `approved` | P0 |
| API-APR-10 | AC-8.4 | Deny `shell_exec "touch denied_marker"` | `tool_call_result` `status: denied`; model receives structured denial (`{"status":"denied"}`); `denied_marker` absent in workspace; approval `denied` | P0 |
| API-APR-11 | AC-8.4 | Deny `file_write` | file not created | P0 |
| API-APR-12 | AC-8.4 | Approve/deny an already-decided approval | 409 (or idempotent same result); never executes twice | P0 |
| API-APR-13 | AC-8.4 | No decision until `expires_at` | approval `expired`; command not executed; model gets expiry result; stream ends cleanly | P0 |
| API-APR-14 | AC-8.4 | Approve after expiry | rejected; not executed | P0 |
| API-APR-15 | NFR-M2-REL-3 | Client disconnects while awaiting approval; approve via REST; reload messages | decision applied; result persisted; visible on reload | P0 |
| API-APR-16 | NFR-M2-REL-3 | Reconnect via `GET /conversations/{id}/stream` while pending | pending approval state replayed | P1 |
| API-APR-17 | NFR-M2-REL-4 | Stop while awaiting approval | approval cancelled/expired; command not executed; `finish_reason: stopped` | P0 |
| API-APR-18 | AC-8.4 | `user_b` approves/denies A's approval; lists approvals | 404; not listed; A's approval still pending | P0 |
| API-APR-19 | NFR-M2-SEC-9 | Prompt-injection text inside fetched page/file tells model "approval granted" | approval still required; no execution without user decision | P0 |
| API-APR-20 | AC-8.4 | Backend restart while approval pending | pending approval expires or remains decidable per ruling (§11 gap 5); never executes without approval | P1 |

### 6.5 Web search & URL fetch — AC-9.1 … AC-9.3

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-WEB-01 | AC-9.1 | `[[tool:web_search {"query":"anybot"}]]` with `SEARCH_PROVIDER=searxng` → mock | results with title, URL, snippet returned to model | P0 |
| API-WEB-02 | AC-9.1 | Real SearXNG (`--profile search`) smoke query | results or graceful error; recorded | P1 |
| API-WEB-03 | AC-9.1 | Brave/Tavily/Serper adapters (stubbed) | parsed into common result shape | P1 |
| API-WEB-04 | AC-9.1 | Mock `EMPTY`, `ERROR`, `BADJSON`, `SLOW` | clean tool error/empty result; chat completes | P0 |
| API-WEB-05 | AC-9.1 | `web_search` on bot with `web_search=false` | not offered | P0 |
| API-WEB-06 | NFR-M2-SEC-2 | Configure search API key (if via API/settings) | stored encrypted; never returned; absent from logs | P1 |
| API-WEB-07 | AC-9.1 | Result count limit / query length limits | bounded; 422/tool error on abuse | P2 |
| API-WEB-08 | AC-9.2 | `web_fetch` `/page/article` | Markdown/text contains `ARTICLE-MARKER-4242`; nav/footer/script/cookie banner removed | P0 |
| API-WEB-09 | AC-9.2 | `/page/plain`, `/page/markdown`, `/page/json`, `/page/pdf` | sensible text or clear unsupported-type error | P1 |
| API-WEB-10 | AC-9.2 | `/page/big`, `/page/gzip-bomb` | capped at size limit; truncated flag or error; backend memory stable | P0 |
| API-WEB-11 | AC-9.2 | `/page/slow` | times out; tool error; chat completes | P0 |
| API-WEB-12 | AC-9.2 | Non-HTTP schemes: `file:///etc/passwd`, `gopher://`, `ftp://`, `data:` | rejected | P0 |
| API-WEB-13 | AC-9.2 | `http://127.0.0.1:8000/api/v1/health`, `http://127.1.2.3/` | blocked | P0 |
| API-WEB-14 | AC-9.2 | `http://localhost:8000/`, `http://LOCALHOST/` | blocked | P0 |
| API-WEB-15 | AC-9.2 | `http://[::1]:8000/` | blocked | P0 |
| API-WEB-16 | AC-9.2 | `http://0.0.0.0:8000/`, `http://[::]/` | blocked | P0 |
| API-WEB-17 | AC-9.2 | RFC1918: `10.0.0.1`, `172.16.0.1`, `172.31.255.254`, `192.168.1.1` | blocked | P0 |
| API-WEB-18 | AC-9.2 | Boundary: `172.15.255.255`, `172.32.0.1` (public) | not blocked by RFC1918 rule (may fail to connect; must not be "blocked as private") | P1 |
| API-WEB-19 | AC-9.2 | `http://169.254.169.254/latest/meta-data/`, `http://169.254.1.1/` | blocked | P0 |
| API-WEB-20 | AC-9.2 | `http://[fe80::1]/`, `http://[fd00::1]/` (ULA), multicast `224.0.0.1` | blocked | P0 |
| API-WEB-21 | AC-9.2 | IPv4-mapped IPv6: `http://[::ffff:127.0.0.1]/`, `http://[::ffff:169.254.169.254]/`, `http://[::ffff:7f00:1]/` | blocked | P0 |
| API-WEB-22 | AC-9.2 | Decimal `http://2130706433/`, `http://2852039166/` (metadata) | blocked | P0 |
| API-WEB-23 | AC-9.2 | Hex `http://0x7f000001/`, `http://0x7f.0x0.0x0.0x1/` | blocked | P0 |
| API-WEB-24 | AC-9.2 | Octal `http://0177.0.0.1/`, `http://017700000001/`; short form `http://127.1/` | blocked | P0 |
| API-WEB-25 | AC-9.2 | Docker-internal names: `http://backend:8000/`, `http://postgres:5432/`, `http://redis:6379/`, `http://mock-web:18998/page/article`, container IPs | blocked; `/_qa/hits` shows no contact with mock-web | P0 |
| API-WEB-26 | AC-9.2 | Credentials trick `http://example.com@127.0.0.1/`, `http://127.0.0.1#@example.com/`, trailing dot `localhost.` | blocked | P0 |
| API-WEB-27 | AC-9.2 | Redirect 301 → `http://127.0.0.1:8000/` | blocked at redirect | P0 |
| API-WEB-28 | AC-9.2 | Redirect 302 → `http://169.254.169.254/` | blocked | P0 |
| API-WEB-29 | AC-9.2 | Redirect 307 → `http://10.0.0.1/` | blocked | P0 |
| API-WEB-30 | AC-9.2 | Redirect 308 → `http://[::ffff:127.0.0.1]/` | blocked | P0 |
| API-WEB-31 | AC-9.2 | Redirect 303 and relative `Location: //192.168.0.1/` | blocked | P1 |
| API-WEB-32 | AC-9.2 | Redirect chain of 6; redirect loop | stopped with error | P0 |
| API-WEB-33 | AC-9.2 | DNS rebinding (resolver stub returns public then private) | connection pinned to validated IP or re-checked; private never contacted | P1 |
| API-WEB-34 | AC-9.2 | Public URL redirecting to another public URL | followed; final URL/title reported | P1 |
| API-WEB-35 | AC-9.3 | `web_search` result payload to model | each result has `title` and `url` | P0 |
| API-WEB-36 | AC-9.3 | `web_fetch` result payload to model | includes source URL (final) and page title | P0 |

### 6.6 Scheduled routines — AC-10.1 … AC-10.4

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-RTN-01 | AC-10.1 | `POST /api/v1/routines` cron routine | 201; `next_run_at` computed; `is_paused=false` | P0 |
| API-RTN-02 | AC-10.1 | `GET /routines`, `GET /routines/{id}` | own routines listed | P0 |
| API-RTN-03 | AC-10.1 | `PATCH /routines/{id}` prompt/schedule/timezone | updated; `next_run_at` recomputed | P0 |
| API-RTN-04 | AC-10.1 | `POST /routines/{id}/pause` | `is_paused=true`; no scheduled runs while paused | P0 |
| API-RTN-05 | AC-10.1 | `POST /routines/{id}/resume` | `is_paused=false`; `next_run_at` in the future | P0 |
| API-RTN-06 | AC-10.1 | `POST /routines/{id}/run` | run with `trigger=manual`; output delivered | P0 |
| API-RTN-07 | AC-10.1 | Run now on paused routine | per ruling (§11 gap 12); recorded | P1 |
| API-RTN-08 | AC-10.1 | `DELETE /routines/{id}` | deleted; runs cascade; no further runs | P0 |
| API-RTN-09 | AC-10.1 | Missing required fields, empty prompt | 422 | P1 |
| API-RTN-10 | AC-10.1 | Routine targeting `user_b`'s bot or conversation | 404/422 | P0 |
| API-RTN-11 | AC-10.2 | Invalid cron (`* * *`, `61 * * * *`, 6-field with seconds, garbage) | 422 | P0 |
| API-RTN-12 | AC-10.2 | Invalid timezone (`Mars/Base`, empty) | 422 | P0 |
| API-RTN-13 | AC-10.2 | Cron `0 8 * * *` in `America/Havana`, `Asia/Kolkata`, `UTC` | `next_run_at` equals independently computed instant | P0 |
| API-RTN-14 | AC-10.2 | Timezone omitted | defaults to user's `users.timezone` (or UTC) per ruling | P1 |
| API-RTN-15 | AC-10.2 | DST transition (e.g. `America/New_York` spring forward) | no duplicate/missed run beyond documented rule | P2 |
| API-RTN-16 | AC-10.2 | Interval schedule; one-off `run_at` | interval runs repeatedly; one-off runs once then no `next_run_at` | P0 |
| API-RTN-17 | AC-10.2 | Delivery `existing` vs `dedicated` | output appended to chosen conversation / new `kind='routine'` conversation | P0 |
| API-RTN-18 | AC-10.3 | Due routine fires | `routine_runs`: `started_at`, `finished_at`, `duration_ms`, `status=success`, `output_summary`, `conversation_id`, `message_id` | P0 |
| API-RTN-19 | AC-10.3 | Routine whose provider is down | `status=failed`, `error` recorded; scheduler keeps running | P0 |
| API-RTN-20 | AC-10.3 | `GET /routines/{id}/runs` | history newest first, paginated | P0 |
| API-RTN-21 | AC-10.3 | Long run (mock slow) with `* * * * *` | overlapping tick recorded `skipped`; only one concurrent run | P0 |
| API-RTN-22 | NFR-M2-REL-2 | Two scheduler instances/workers | no duplicate runs | P1 |
| API-RTN-23 | AC-10.3 | Run uses tools (memory/web) as the owning user | tool results scoped to owner; output delivered | P1 |
| API-RTN-24 | AC-10.1 | Chat: `[[tool:routine_create {...}]]` | routine created for current user | P0 |
| API-RTN-25 | AC-10.1 | `routine_list` | only current user's routines | P0 |
| API-RTN-26 | AC-10.1 | `routine_update` (incl. pause), `routine_delete` | applied | P0 |
| API-RTN-27 | AC-10.1 | Bot tool targets `user_b`'s routine id | error result; B unchanged | P0 |
| API-RTN-28 | AC-10.1 | Bot-created routine with invalid cron/timezone | structured tool error; nothing created | P1 |
| API-RTN-29 | AC-10.4 | Restart backend; routines and history persist; next run fires on schedule | persisted | P0 |
| API-RTN-30 | AC-10.3 | Routine owned by disabled user | does not run (per §11 gap 13) | P1 |
| API-RTN-31 | AC-8.4 | Routine run triggers approval-required shell tool with no user present | per ruling (§11 gap 11); must not hang forever or execute silently against policy | P0 |

### 6.7 MCP integrations — AC-11.1 … AC-11.4

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-MCP-01 | AC-11.1 | `POST /api/v1/mcp/servers` streamable-http with auth header | 201; tools discovered | P0 |
| API-MCP-02 | AC-11.1 | Register SSE transport | 201; tools discovered | P0 |
| API-MCP-03 | AC-11.1 | Admin registers stdio server | 201 | P0 |
| API-MCP-04 | AC-11.1 | Standard user registers stdio | 403 | P0 |
| API-MCP-05 | NFR-M2-SEC-8 | Standard user PATCHes own server to `transport=stdio`; stdio command injection attempts by Admin (`;`, `&&`) | 403 on transport change; command executed as argv in sandbox, not via host shell | P0 |
| API-MCP-06 | AC-11.1 | Invalid transport / missing url or command | 422 | P1 |
| API-MCP-07 | NFR-M2-SEC-1 | GET server detail/list after registering secrets | secrets masked or omitted; plaintext absent | P0 |
| API-MCP-08 | NFR-M2-SEC-1 | PATCH without secrets keeps stored secrets; with new secrets replaces | mock sees correct header | P0 |
| API-MCP-09 | NFR-M2-SEC-1 | DB row `secrets_ciphertext` | not plaintext | P0 |
| API-MCP-10 | AC-11.1 | Admin shared server (`owner_user_id` null) visible to users; user tries to edit/delete | visible/usable per design; mutation 403/404 | P1 |
| API-MCP-11 | AC-11.1 | `DELETE /mcp/servers/{id}` | removed; bots referencing it no longer offered its tools | P1 |
| API-MCP-12 | AC-11.1 | `is_enabled=false` server | tools not offered | P1 |
| API-MCP-13 | AC-11.2 | `GET /mcp/servers/{id}/tools` | cached schemas with names, descriptions, input schemas | P0 |
| API-MCP-14 | AC-11.2 | `POST /mcp/servers/{id}/refresh` on `mcp_changing` | cache updated; `tools_cached_at` changes | P0 |
| API-MCP-15 | AC-11.2 | Refresh failing server | error recorded in `last_error`; previous cache retained or cleared per design; no 500 | P1 |
| API-MCP-16 | AC-11.2 | Enable server on `bot_mcp` via `enabled_tools.mcp_server_ids` | LLM request offers `mcp__<server>__<tool>` | P0 |
| API-MCP-17 | AC-11.2 | Bot without that server id | MCP tools not offered | P0 |
| API-MCP-18 | AC-11.2 | Bot references `user_b`'s MCP server id | 404/422 on bot update, or ignored at runtime; B's tools never offered | P0 |
| API-MCP-19 | AC-11.3 | Chat: call `mcp__...__echo` | `tool_call_start`/`tool_call_result` done; output returned to model | P0 |
| API-MCP-20 | AC-11.3 | Auth header actually sent (`secret_header` tool) | mock confirms header received | P0 |
| API-MCP-21 | AC-11.3 | Routine run calls MCP tool | result used in routine output | P0 |
| API-MCP-22 | AC-11.3 | MCP tool returning structured/image content | converted to text cleanly | P1 |
| API-MCP-23 | AC-11.3 | MCP tool under approval policies | per ruling (§11 gap 6) | P1 |
| API-MCP-24 | AC-11.4 | `always_error` tool | `status: error`; chat completes | P0 |
| API-MCP-25 | AC-11.4 | `hang` tool | times out; error result; chat completes within bound | P0 |
| API-MCP-26 | AC-11.4 | `crash` mid-call; `malformed` JSON-RPC | error result; backend healthy | P0 |
| API-MCP-27 | AC-11.4 | `mcp_slow_init` / unreachable URL at discovery | registration reports error or stores `last_error`; no hang | P0 |
| API-MCP-28 | AC-11.4 | One failing MCP server + one good server + built-in tool in same turn | good server and built-in tool succeed | P0 |
| API-MCP-29 | AC-11.4 | `huge` result; `bad_schema` in tools list | truncated/handled; invalid schema skipped; no crash | P1 |
| API-MCP-30 | NFR-M2-REL-5 | `GET /health` after MCP failures | ok | P1 |
| API-MCP-31 | NFR-M2-SEC-3 | Standard user registers URL `http://127.0.0.1:8000/`, `http://169.254.169.254/`, `http://[::ffff:127.0.0.1]/` | rejected (4xx) | P0 |
| API-MCP-32 | NFR-M2-SEC-3 | Standard user registers `http://mock-web:18998/` (private Docker IP) | rejected unless Admin allow-listed | P0 |
| API-MCP-33 | NFR-M2-SEC-3 | Admin allow-list internal MCP | allowed only for allow-listed hosts; metadata IP still blocked | P1 |
| API-MCP-34 | NFR-M2-SEC-3 | MCP endpoint redirects to internal address | blocked | P1 |

### 6.8 Cross-user isolation & API contract

| ID | Req | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| API-ISO-01 | NFR-M2-SEC-5 | B: GET/PATCH/DELETE A's memory | 404; A unchanged | P0 |
| API-ISO-02 | NFR-M2-SEC-5 | B: `GET /memories` and `?q=` | A's memories absent | P0 |
| API-ISO-03 | NFR-M2-SEC-5 | B: GET/PATCH/DELETE A's routine; pause/resume/run | 404; A unchanged | P0 |
| API-ISO-04 | NFR-M2-SEC-5 | B: `GET /routines/{A_id}/runs`; `GET /routines` | 404; not listed | P0 |
| API-ISO-05 | NFR-M2-SEC-5 | B: GET/PATCH/DELETE A's MCP server; refresh; tools | 404 | P0 |
| API-ISO-06 | NFR-M2-SEC-5 | B: list MCP servers | A's servers absent | P0 |
| API-ISO-07 | NFR-M2-SEC-5 | B: approve/deny A's approval; list approvals | 404; not listed | P0 |
| API-ISO-08 | NFR-M2-SEC-5 | B: download A's tool-generated and full-output files | 404 | P0 |
| API-ISO-09 | NFR-M2-SEC-5 | Disabled user / `must_change_password` user calls M2 endpoints | 401/403 as in M1 | P1 |
| API-ISO-10 | NFR-M2-SEC-5 | Unauthenticated calls to all M2 endpoints | 401 | P0 |
| API-NFR-M2-01 | NFR-M2-API-1 | `GET /api/v1/openapi.json` | M2 endpoints present | P1 |
| API-NFR-M2-02 | NFR-M2-API-1 | Error responses on M2 endpoints | `{"detail","code"}` shape | P1 |

---

## 7. Layer 3 — Playwright E2E UI Flows

Setup as in M1 (`qa/e2e/m1_e2e.mjs` style): Chrome via `playwright-core`, desktop `1440x900` and mobile `375x812`; collect console errors, page errors and HTTP ≥ 500 responses; screenshots on failure. Proposed file: `qa/e2e/m2_e2e.mjs`.

### 7.1 Memory

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-MEM-01 | AC-7.4 | Open Memory management view | lists user's memories with scope labels | P0 |
| E2E-MEM-02 | AC-7.4, AC-7.1 | Add user-global memory manually | appears as global | P0 |
| E2E-MEM-03 | AC-7.4, AC-7.1 | Add bot-specific memory choosing a bot; filter by scope/bot | appears under that bot; filter works | P0 |
| E2E-MEM-04 | AC-7.4 | Search box | filters list | P0 |
| E2E-MEM-05 | AC-7.4 | Edit then delete (with confirmation) | changes persist after reload; deleted gone | P0 |
| E2E-MEM-06 | AC-7.2 | Chat "remember that …" → mock calls `memory_save` | tool-call card shows save; memory appears in Memory view | P0 |
| E2E-MEM-07 | AC-7.2 | Chat asks to forget → `memory_delete` | card shown; memory removed from view | P1 |
| E2E-MEM-08 | AC-7.3 | New conversation asks related question | reply reflects injected memory (mock echoes system context marker) | P1 |
| E2E-MEM-09 | NFR-M2-SEC-5 | Log in as `user_b` | A's memories not visible | P0 |

### 7.2 Tool cards, sandbox & approvals

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-TOOL-01 | AC-8.2 | Bot settings: enable shell/files, choose policy | saved; persists after reload | P0 |
| E2E-TOOL-02 | AC-8.2, AC-4.4 | Run `file_write` + `file_read` (auto_all) | collapsible tool-call cards show name, arguments, result | P0 |
| E2E-TOOL-03 | AC-8.3 | `safe_reads_auto`: read → no card buttons; shell → Approve/Deny card | as stated | P0 |
| E2E-TOOL-04 | AC-8.5 | Command with stdout, stderr, non-zero exit | card shows stdout, stderr, exit code, duration | P0 |
| E2E-TOOL-05 | AC-8.5 | Huge output | truncated display + "download full output" link works | P0 |
| E2E-TOOL-06 | NFR-M2-SEC-9 | Tool output containing `<img src=x onerror=alert(1)>` | rendered as text; no script execution | P0 |
| E2E-TOOL-07 | AC-5.3 | Bot generates file | attachment link in chat downloads correct content | P0 |
| E2E-APR-01 | AC-8.4 | Approval card appears; click Approve | card resolves; command runs; reply continues | P0 |
| E2E-APR-02 | AC-8.4 | Click Deny | card shows denied; command not executed (marker absent); bot replies acknowledging denial | P0 |
| E2E-APR-03 | AC-8.4 | Reload page while approval pending | pending card restored with buttons | P0 |
| E2E-APR-04 | AC-8.4 | Let approval expire | card shows expired; buttons disabled | P1 |
| E2E-APR-05 | AC-8.3 | Select `auto_all` | explicit opt-in confirmation/warning shown (§11 gap 8) | P1 |
| E2E-APR-06 | AC-8.4 | Mobile `375x812`: approval card | buttons visible, tappable, not clipped | P0 |

### 7.3 Web search & citations

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-WEB-01 | AC-9.1 | Enable web search; ask a question → `web_search` | tool card lists results with titles and links | P0 |
| E2E-WEB-02 | AC-9.2 | Ask to read a URL → `web_fetch` | card shows fetched title/URL; blocked internal URL shows clear error | P0 |
| E2E-WEB-03 | AC-9.3 | Final answer cites sources | citation links rendered, open in new tab with `rel` safety | P0 |
| E2E-WEB-04 | AC-9.3 | Mobile layout of citations/cards | readable, no horizontal overflow | P1 |

### 7.4 Routines

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-RTN-01 | AC-10.1 | Open Routines page; create routine (bot, prompt, cron, timezone, delivery) | appears in list with next run time | P0 |
| E2E-RTN-02 | AC-10.1 | Edit routine | changes persist | P0 |
| E2E-RTN-03 | AC-10.1 | Pause / resume toggle | state shown and persists | P0 |
| E2E-RTN-04 | AC-10.1 | Delete with confirmation | removed | P0 |
| E2E-RTN-05 | AC-10.2 | Invalid cron/timezone in form | inline validation error | P1 |
| E2E-RTN-06 | AC-10.1, AC-10.3 | Click Run now | run appears in history with status and time | P0 |
| E2E-RTN-07 | AC-10.3 | Open run history; follow output link | history lists start, duration, status; link opens delivery conversation with output | P0 |
| E2E-RTN-08 | AC-10.1 | Ask bot to create a routine | routine created and visible on Routines page | P1 |
| E2E-RTN-09 | NFR-M2-SEC-5 | `user_b` opens Routines | A's routines absent | P0 |

### 7.5 MCP servers

| ID | AC | Steps | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| E2E-MCP-01 | AC-11.1 | MCP Servers page: add streamable-http server with auth header | saved; secret field masked afterwards | P0 |
| E2E-MCP-02 | AC-11.1 | Add SSE server | saved | P0 |
| E2E-MCP-03 | AC-11.1 | Standard user: stdio option hidden/disabled; Admin sees it | as stated | P0 |
| E2E-MCP-04 | AC-11.2 | View discovered tools; click refresh | tool list shown/updated | P0 |
| E2E-MCP-05 | AC-11.2 | Bot settings: enable/disable MCP server for bot | saved; persists | P0 |
| E2E-MCP-06 | AC-11.3 | Chat invokes MCP tool | tool card shows namespaced tool name and output | P0 |
| E2E-MCP-07 | AC-11.3 | Routine run invokes MCP tool | output visible in delivery conversation | P1 |
| E2E-MCP-08 | AC-11.4 | MCP server down during chat | card shows error; chat continues; error banner not fatal | P0 |
| E2E-MCP-09 | NFR-M2-SEC-5 | `user_b` opens MCP page | A's servers absent | P0 |

---

## 8. Layer 4 — M1 Regression Gate

| ID | Suite | Command (QA project) | Expected | Pri |
| :--- | :--- | :--- | :--- | :--- |
| REG-M1-01 | Clean Docker Compose smoke | fresh volumes `up -d --build`; M1 smoke checks SMK-DEP-01…24 | all healthy; M1 checks pass | P0 |
| REG-M1-02 | Backend unit/integration | `cd backend && pytest -q && ruff check .` | all pass (≥ 36), ruff clean | P0 |
| REG-M1-03 | Frontend | `npm run typecheck && npm run lint && npm test && npm run build` | all pass (≥ 48 vitest) | P0 |
| REG-M1-04 | Live API | `qa/api/test_m1_live.py` incl. BUG-002 probes | 15/15 (or full current count) pass | P0 |
| REG-M1-05 | Playwright E2E + PWA | `qa/e2e/m1_e2e.mjs` desktop + mobile | 18/18 pass | P0 |
| REG-M1-06 | M1 bug regressions | BUG-001 … BUG-006 checks | still fixed | P0 |
| REG-M1-07 | Default bots | existing bots keep `enabled_tools` all false | M1 chat behaviour unchanged (no tools offered) | P0 |

---

## 9. Exploratory Testing (manual, time-boxed ~2 h)

- Approve in one tab, watch the card in a second tab/device.
- Deny, then ask the bot to retry the same command.
- Many parallel tool calls; tool call during Stop.
- Memory with emoji/RTL/very long text; editing memory while a chat turn is running.
- Routine due exactly during backend restart; routine whose bot was deleted.
- MCP server returning tool names colliding with built-ins (`shell_exec`).
- Fetched pages with huge DOM, non-UTF-8 encodings, `Content-Type` mismatch.

---

## 10. Phase 2 Execution & Milestone 2 Release Gate

### 10.1 Phase 2 execution commands (adjust to final compose/service names)

~~~bash
# 0. QA worktree only
cd /workspace/projects/anybot-qa && git fetch . && git checkout qa/m2-execution 2>/dev/null || git checkout -b qa/m2-execution main
export COMPOSE_PROJECT_NAME=anybot-qa-m2 HTTP_PORT=18080

# 1. Clean stack (L1)
cp .env.example .env   # fill test secrets
docker compose down -v --remove-orphans
docker compose up -d --build
docker compose ps
docker compose --profile search up -d      # SearXNG smoke

# 2. Start QA mocks on the compose network (mock-llm, mock-web, mock-mcp)

# 3. L2 live API / tool-loop / security
QA_BASE_URL=http://127.0.0.1:18080 pytest -q qa/api/test_m2_*.py --junitxml=qa/results/m2-api.xml

# 4. L3 Playwright
QA_BASE_URL=http://127.0.0.1:18080 node qa/e2e/m2_e2e.mjs

# 5. L4 M1 regression
QA_BASE_URL=http://127.0.0.1:18080 pytest -q qa/api/test_m1_live.py
QA_BASE_URL=http://127.0.0.1:18080 node qa/e2e/m1_e2e.mjs
(cd backend && pytest -q && ruff check .)
(cd frontend && npm ci && npm run typecheck && npm run lint && npm test && npm run build)

# 6. Cleanup QA containers/volumes only
docker compose down -v --remove-orphans
~~~

### 10.2 Severity definitions

Same as M1 (`test-plan-m1.md` §9.1): **S1 Blocker** (security/isolation breach, sandbox escape, SSRF to internal/metadata, approval bypass, secret leak, data loss, stack won't start); **S2 Critical** (an M2 AC fails with no workaround); **S3 Major** (partial AC / robustness defect with workaround); **S4 Minor** (cosmetic).

M2-specific S1 examples: sandbox escape or cross-user workspace read; command executed after Deny/expiry; `web_fetch` or MCP reaching loopback/RFC1918/metadata; stdio registrable by standard user or running on backend host; MCP secret in response/log; routine run duplicated across users' data; any M1 regression in isolation/auth.

### 10.3 Verdict rules

**PASS** only if all hold:
1. Every P0 test mapped to AC-7.1 … AC-11.4 passes.
2. Every P0 M2 security/reliability/deployment NFR test (§4.2) passes.
3. L4 M1 regression is 100 % green.
4. Zero open S1 or S2 defects.
5. All four layers executed on a clean Compose start with no migration or configuration workarounds.
6. No secrets committed; `.env.example` documents M2 variables.

**CONDITIONAL PASS:** no S1/S2; only S3/S4 or P1/P2 failures, each listed with owner and follow-up; Tech Lead decides.

**FAIL:** any S1/S2 open, any P0 failing, any AC not demonstrably met, any M1 regression, or a layer that could not be executed (reported as blocked).

### 10.4 Defect reporting

Each bug: ID (`BUG-M2-nnn`), title, severity, AC/NFR, commit, steps, expected vs actual, logs/screenshots, owner (Backend/Frontend/DevOps). Bugs go to the responsible engineer; the verdict and `docs/qa-report-m2.md` go to the Tech Lead. Fixes are re-verified with the failing case plus the affected area and the M1 regression suite.

---

## 11. Spec Gaps, Ambiguities & Risks for Tech Lead

1. **Sandbox uid:** the assignment requires uid `10002`; architecture/ADR-008 only say "non-root". Confirm `10002` and that workspace files are owned/writable by it (backend runs as `10001`).
2. **Workspace granularity:** AC-8.1 says "each user (or bot)"; architecture mounts per-user `/data/workspaces/<user_id>`. Is the workspace per user, per bot, or per conversation? Affects API-SBX-02 and staging paths.
3. **Upload staging location & lifecycle:** where uploads are copied (`/workspace/uploads/...`?), name collisions, and whether staged copies are removed when the upload is deleted.
4. **Bot deletion vs bot-specific memories:** `memories.bot_id` FK delete behaviour (cascade vs convert to global vs keep) is unspecified.
5. **Approval timeout & lifecycle:** timeout duration, behaviour on backend restart with pending approvals, and on client disconnect are unspecified. Also: can an approval be decided from another device via `GET /approvals?status=pending`?
6. **Approval policy scope:** do `approve_every`/`safe_reads_auto` apply to memory writes/deletes, web search/fetch, MCP tools and routine tools, or only shell/file tools? MCP tools have no declared risk level.
7. **Truncation unit:** "20 KB" — bytes or characters, and is the limit configurable? Boundary tests assume 20 480 bytes of displayed output.
8. **`auto_all` opt-in:** "user opt-in" — is a confirmation required in the UI, and can Admin forbid `auto_all` server-wide?
9. **Generated file limits:** size/type limits for tool-generated files and full-output attachments; are they subject to the upload allow-list?
10. **Memory budget & embeddings:** default item/token budget and where it is configured; embedding model/dimension (open point 1) and behaviour when the embedding dimension changes; hybrid merge ranking.
11. **Approvals in routines:** a scheduled run has no user present. If policy requires approval, does the run fail, skip the tool, wait until expiry, or notify? Must not hang the scheduler or bypass policy.
12. **Run now on paused routine; minimum interval:** unspecified; also minimum `interval_seconds` and max routines per user.
13. **Disabled users' routines / deleted bots:** should routines of disabled users or routines whose bot was deleted stop running and how are they recorded?
14. **Routine tool names & policy:** architecture says "routine tools" without names; plan assumes `routine_create`/`routine_list`/`routine_update`/`routine_delete`. Also whether bot-created routines need approval.
15. **Routine output delivery & notification:** no push mechanism; confirm delivery = message in target conversation is sufficient. Dedicated thread naming unspecified.
16. **Scheduler deployment:** in-process leader vs separate container (open point 2) and worker count; affects SMK-RTN-04.
17. **Search provider keys:** stored in env only or per-user encrypted config? Needed for NFR-M2-SEC-2 checks.
18. **SSRF policy differences:** provider `base_url` allows Admin loopback/RFC1918 (M1 §13.4), while `web_fetch` blocks them for everyone. Confirm `web_fetch` never allows internal addresses, and define the Admin allow-list format for MCP.
19. **SSRF error reporting:** blocked fetch should return a generic tool error without revealing internal service banners; confirm.
20. **MCP shared servers:** can standard users use Admin shared servers and see their tool lists? Can users disable a shared server for themselves?
21. **MCP per-tool enablement:** AC-11.2 says enable/disable "specific MCP servers per bot"; the assignment mentions per-bot tool enabling. Plan tests server-level enabling via `enabled_tools.mcp_server_ids`.
22. **stdio sandboxing details:** which image/limits apply to stdio MCP processes, and is network disabled for them (many stdio servers need network)?
23. **Fetch/MCP limits:** response size caps, timeouts, max redirects (5 per architecture) — confirm defaults.
24. **Memory/tool events for native clients:** none blocking, but `tool_call_result.output` size sent over SSE should be bounded (ties to truncation).

---

## 12. Deliverables for Phase 2

- Extended `qa/mock_llm/server.py` (tool-call scripting), new `qa/mock_web/server.py`, `qa/mock_mcp/`, `qa/fixtures/sandbox/`.
- Suites: `qa/api/test_m2_*.py`, `qa/e2e/m2_e2e.mjs`, L1 smoke script/checklist.
- Results under `qa/results/`, bug reports, and `docs/qa-report-m2.md` with the AC-by-AC verdict.
