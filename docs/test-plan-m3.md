# AnyBot — Milestone 3 Test Plan

**Project:** `anybot` (AnyBot)
**Task:** M3-QA-1 (Phase 1 — test plan; Phase 2 — execution & verdict)
**Owner:** QA Engineer
**Branch:** `qa/m3-test-plan` (from `main` @ `3be4731`)
**Sources:** [`docs/requirements.md`](requirements.md) §4.12 (`AC-12.1` – `AC-12.14`), §5 NFRs; [`docs/architecture.md`](architecture.md) §6 (API contract), §6.3 (SSE schema), §6.4 (streaming/cancellation), §8.2, §13 (M1 rulings), §15 (M3 architecture & rulings); [`docs/status.md`](status.md) (M3 task breakdown); [`docs/test-plan-m2.md`](test-plan-m2.md) (structure & conventions); backend source on `main` @ `3be4731` (`backend/app/api/v1/{auth,health,files,conversations,admin,approvals}.py`, `backend/app/api/deps.py`, `backend/app/services/{auth,chat}.py`)
**Status:** Ready for Tech Lead review

---

## 1. Purpose & Scope

This plan defines how Milestone 3 (Native Clients — Flutter Android APK first, then Windows desktop) is verified before it is declared done. It maps **every** M3 acceptance criterion (`AC-12.1` … `AC-12.14`, 14 criteria) and the M3-relevant security, reliability and packaging requirements to concrete, executable test cases across six layers, and gates the release on full Milestone 1 and Milestone 2 regression runs (backend, PWA and live API/E2E suites), since M3 must not change the shared backend contract.

| Layer | Tooling | Target |
| :--- | :--- | :--- |
| **L1 — Static analysis & Flutter unit tests** | `flutter analyze`, `dart format --set-exit-if-changed`, `flutter test` (pure Dart unit tests), `grep`/`git ls-files` secret & log scans | URL normalization, health-probe classification, auth interceptor / single-flight refresh, secure-storage wrapper, SSE frame parser, router redirect logic, Markdown/code rendering helpers, shortcut mapping, static security scans |
| **L2 — Flutter widget, state & navigation tests** | `flutter test` with widget tester, `ProviderScope` overrides, fake `Dio` adapter (`http_mock_adapter` or custom `HttpClientAdapter`), fake secure storage, golden-free layout assertions at fixed surface sizes | Screens and flows: server setup, login/bootstrap/register/forced password change, chat streaming UI, Stop, reconnect banner, Markdown + copy, tool cards & Approve/Deny, files, bots, providers, memories, routines, MCP, admin, adaptive layout at `< 840dp` / `>= 840dp`, Windows shortcuts, Android share intake |
| **L3 — Live integration against the Docker Compose backend** | `flutter test integration_test/ -d <device>` (Android emulator/device, Windows desktop or Linux desktop target as proxy) and/or Dart integration tests run on the host VM; `curl`/pytest contract probes of the backend | Real `/api/v1` contract: cookie-less JSON refresh rotation, reuse detection, `must_change_password` `403`, SSE streaming/stop/re-attach, file download with Bearer, approvals, admin gating, server switching, cross-server/account isolation |
| **L4 — Android APK build, manifest, cleartext & share-intent verification** | `flutter build apk --release`, `apkanalyzer` / `aapt2 dump` / `apkanalyzer manifest print`, `apksigner verify`, `adb install`, Android emulator (API 34+) | Reproducible installable APK, `INTERNET` permission, `network_security_config` cleartext, `ACTION_SEND` intent filters, backup rules excluding secure storage, install + LAN HTTP smoke on emulator |
| **L5 — Windows desktop layout, shortcuts & CI packaging validation** | Windows runner artifacts from GitHub Actions (`windows-latest`), workflow YAML review (`actionlint`), ZIP/EXE/MSIX inspection; local Windows execution only if a Windows machine is available (otherwise marked *blocked/CI-evidence*) | Multi-pane layout, drag-and-drop, keyboard shortcuts, CI workflow correctness, installable package artifacts, documented build/install steps |
| **L6 — M1/M2 regression gate** | backend `pytest` + `ruff`, frontend typecheck/lint/vitest/build, `qa/api/test_m1_live.py`, `qa/api/test_m2_live.py`, `qa/e2e/m1_e2e.mjs`, `qa/e2e/m2_e2e.mjs`, Compose smoke | All M1/M2 suites remain 100 % green; backend contract unchanged |

**In scope:** Flutter client `clients/anybot_app/` (server connection, auth/session lifecycle, M1+M2 feature parity, Android UX/packaging, Windows UX/packaging), M3 CI workflows and docs, backend contract compatibility as consumed by native clients, M1/M2 regression.
**Out of scope:** multi-bot collaboration (M4, `AC-13.x`), iOS/macOS/Linux/web Flutter targets (not required by §4.12), app-store publishing/signing with production keys (requires user approval and secrets), push notifications (backlog), real paid LLM keys (mock LLM only unless the user provides keys), performance/load targets (none defined).

### 1.1 Test case ID convention

`<LAYER>-<AREA>-<nn>`, extending the M1/M2 convention:

- Layer: `UT` (L1 unit/static), `WT` (L2 widget/state/navigation), `IT` (L3 live integration), `AND` (L4 Android build/manifest), `WIN` (L5 Windows layout/CI packaging), `REG` (L6 regression).
- Area: `URL` (server URL & probe), `AUTH` (login/refresh/logout), `PWD` (forced password change), `SRV` (switch server / isolation), `SSE` (streaming/stop/re-attach/reconnect), `MD` (Markdown/model override), `BOT`, `PRV` (providers), `FILE`, `TOOL` (tool cards/approvals/truncated output), `MEM`, `RTN` (routines), `MCP`, `ADM` (admin), `SEC` (token storage/logging/security), `UX` (layout/ergonomics), `SHR` (share/pickers), `NET` (cleartext/networking), `PKG` (packaging/build), `CI`, `DOC`, `M1`, `M2`.
- Priority: **P0** = blocking for M3 release; **P1** = should pass, non-blocking if documented and accepted by the Tech Lead; **P2** = informational.

### 1.2 Contract assumptions used by this plan

Taken from the docs and backend code on `main` @ `3be4731`. Where the docs are silent, the plan states the assumption and lists it in §13 so the Tech Lead can confirm or override it.

| Topic | Assumption (verified in backend code unless noted) | Source |
| :--- | :--- | :--- |
| Health probe | `GET /api/v1/health` is unauthenticated; `200` `{"status":"ok","db":"ok","redis":"ok","version":…}`; `503` with `{"status":"degraded",…}` when DB or Redis is down | `backend/app/api/v1/health.py` |
| Setup status | `GET /api/v1/auth/setup-status` → `{"needs_setup": bool, "allow_registration": bool}`, unauthenticated | `auth.py` |
| Token response | `setup`, `register`, `login`, `refresh`, `change-password` return `{access_token, refresh_token, token_type:"bearer", expires_in, user}` in the JSON body; `user.must_change_password` is included | `schemas/auth.py` |
| Refresh/logout body | `POST /auth/refresh` and `POST /auth/logout` accept `{"refresh_token": "…"}`; body token takes precedence over the PWA cookie; missing token → `401 invalid_refresh_token` | `auth.py` `_extract_refresh_token` |
| Refresh rotation & reuse | Each refresh revokes the presented token and issues a new one in the same family. Re-presenting a rotated/revoked token → `401 refresh_token_reused` **and revokes the whole family** (so the newest token also stops working). Expired → `401 refresh_token_expired`; inactive user → `401 account_disabled` | `services/auth.py` `rotate_refresh_token` |
| Logout | Revokes only the presented refresh token; returns `{"ok": true}`; idempotent for unknown tokens | `services/auth.py` `revoke_refresh_token` |
| Access token | Bearer JWT, default TTL 15 min (`access_token_ttl_minutes`); invalid/expired → `401 invalid_token` | `core/config.py`, `deps.py` |
| `must_change_password` | Every non-auth endpoint returns `403 {"code":"password_change_required"}`; `GET /auth/me` and `POST /auth/change-password` remain allowed. Wrong current password on change → `401 invalid_credentials`. Success clears the flag, **revokes all of the user's refresh tokens** and returns a new token pair | architecture §13.3; `deps.py`; `services/auth.py` `change_user_password` |
| Admin reset password | Sets `must_change_password = true` and revokes the user's refresh tokens | `admin.py` `reset_user_password` |
| Disabled user | Disabling revokes refresh tokens; requests with a still-valid access token → `401 account_disabled` | `admin.py`, `deps.py` |
| SSE send | `POST /conversations/{id}/messages` `{content, file_ids?}` → `text/event-stream`; events `message_start`, `token`, `tool_call_start`, `tool_approval_required`, `tool_call_result`, `message_end`, `error`, plus undocumented `notice` events; `: ping` heartbeats every 15 s | architecture §6.3; `services/chat.py` |
| Stop | `POST /conversations/{id}/messages/{message_id}/stop` → `{ok, message_id, status}`; stream ends with `message_end` `finish_reason:"stopped"`; stopping a finished message is a no-op returning its status | `conversations.py`, `services/chat.py` |
| Re-attach | `GET /conversations/{id}/stream?after_seq=`: if a stream is active **in the same backend process**, replays `message_start` + notices + one `token` with the full accumulated text, then continues live; `after_seq` is **ignored** in this branch. If no active stream, replays the latest assistant message with `seq > after_seq` (or nothing) and ends. Tool events emitted before re-attach are not replayed | `services/chat.py` `attach_conversation_stream` |
| Catch-up | `GET /conversations/{id}/messages?after_seq=&limit=` returns persisted messages including `tool_calls` (with `truncated`, `output_file_id`) | `conversations.py`, `schemas/conversations.py` |
| Disconnect | Client disconnect does not cancel generation | architecture §6.4 |
| Files | `POST /files` multipart (`file`, optional `conversation_id`, `bot_id`); `GET /files/{id}/content` requires Bearer; `Content-Disposition: attachment` except inline for `image/png|jpeg|webp` unless `?download=true`; other user's file → `404` | `files.py` |
| Truncated tool output | `tool_call_result.truncated = true` with `output_file_id`; full output downloadable via `/files/{output_file_id}/content`; truncation default 20 480 bytes | architecture §6.3; `core/config.py` |
| Approvals | `GET /approvals?status=pending`, `POST /approvals/{id}/approve|deny` | `approvals.py` |
| Admin | `/admin/*` requires admin; standard user → `403 admin_required` | `deps.py` `require_admin` |
| CORS | Backend enables CORS only if `CORS_ORIGINS` is set (default empty). Irrelevant for native Android/Windows HTTP stacks; relevant only if a Flutter web build is served | `main.py` |
| Layout breakpoint | `< 840dp` mobile layout, `>= 840dp` desktop multi-pane | architecture §15.3 |
| Secure storage | `flutter_secure_storage` for `access_token`/`refresh_token`; `shared_preferences` for theme and last-used normalized `server_url` | architecture §15.2 |

---

## 2. Test Environment & Prerequisites

### 2.1 Components

| Component | Version / image | Notes |
| :--- | :--- | :--- |
| Flutter SDK | 3.50.4 stable (installed at `/home/box/sdks/flutter`) | `flutter doctor` must show Android toolchain OK before L4 |
| JDK | 17 (`/home/box/sdks/jdk-17`) | Android Gradle builds |
| Android SDK | `/home/box/sdks/android-sdk` (platform-tools `adb` present) | Emulator image/AVD availability to be confirmed in Phase 2; if no emulator can run (no KVM), device-level L3/L4 cases fall back to `integration_test` on the Linux desktop target plus static APK inspection, and are reported as partially executed |
| Backend stack | Docker Compose (`nginx`, `backend`, `pgvector/pgvector:pg16`, `redis:7-alpine`, M2 sandbox services) | QA project `COMPOSE_PROJECT_NAME=anybot-qa-m3`, `HTTP_PORT=18080`; `down -v` only on the QA project |
| Mock LLM | `qa/mock_llm/server.py` (M2 tool-call scripting) | Deterministic streaming, slow streams for Stop/re-attach, tool calls with large output for truncation, approval-gated shell commands |
| HTTPS endpoint | Optional local TLS terminator (e.g. Caddy/nginx with a self-signed cert) in front of the QA stack | For TLS/protocol-mismatch cases; self-signed trust behaviour is a §13 question |
| Windows | GitHub Actions `windows-latest` artifacts; a user Windows PC only if the user approves | Local box is Linux; Windows GUI checks rely on CI evidence unless a Windows target is available |
| CI | `.github/workflows/` (M3 Flutter workflow from M3-DEVOPS-1) | Workflow files are reviewed statically; runs are not pushed by QA |

### 2.2 Network reachability from clients

- Android emulator reaches the host's `localhost:18080` via `http://10.0.2.2:18080` (cleartext LAN-style URL — doubles as the cleartext test).
- Windows/Linux desktop targets reach `http://localhost:18080` or the LAN IP.
- Unreachable-host cases use a reserved TEST-NET address (`http://192.0.2.1:8080`) or a closed port (`http://127.0.0.1:9`).

### 2.3 Test accounts & data

| Fixture | Purpose |
| :--- | :--- |
| Fresh DB (zero users) | Bootstrap Admin setup (`needs_setup = true`) |
| `admin_a` | Admin panel, reset password, registration toggle, server health |
| `user_a`, `user_b` | Standard users; admin-guard and cross-user file checks |
| `user_pw` | Created/reset by admin so `must_change_password = true` |
| `user_disabled` | Disabled mid-session |
| Bots | `bot_plain` (no tools), `bot_tools` (shell + memory + web, `approve_every`), `bot_vision` |
| Second server | A second Compose project on `HTTP_PORT=18081` with different users/bots, for Switch Server isolation |
| Files | PNG/JPEG images, PDF, text, > limit file (413), disallowed MIME (415) |
| Tool output | Mock LLM script producing > 20 KB shell output so `truncated = true` |

### 2.4 Reset rules

- Each integration test creates its own users/bots via the API where possible; DB resets only via QA project `down -v`.
- App state reset between tests: clear secure storage + `shared_preferences` (or uninstall/reinstall the APK for device runs).
- Mock LLM exposes `/_qa/requests` and `/_qa/reset`.

---

## 3. Harness Design

### 3.1 Fakes for L1/L2
- **Fake `HttpClientAdapter`** recording requests (method, URL, headers, body) and returning scripted status/bodies, including streamed byte chunks for SSE (split mid-frame, mid-UTF-8 multibyte character, CRLF vs LF separators, `\r` line ends).
- **Fake secure storage** (in-memory map) with hooks to assert writes/deletes and to simulate read failures.
- **Fake connectivity** stream to drive offline/online transitions.
- **Clock control** for probe timeouts and approval countdowns.
- **Log capture** (`debugPrint` override / logger sink) to assert tokens never appear in logs.

### 3.2 Live integration (L3)
- App under test pointed at the QA Compose stack through Nginx; backend request logs and DB rows (`refresh_tokens.revoked_at`, `replaced_by`, `family_id`) inspected with `psql` to prove rotation and revocation.
- Access-token expiry simulated by shortening `ACCESS_TOKEN_TTL_MINUTES` on the QA stack (e.g. 1) or by overwriting the stored access token with an invalid one to force `401`.

### 3.3 Static artifact inspection (L4/L5)
- `apkanalyzer manifest print app-release.apk`, `aapt2 dump xmltree --file res/xml/network_security_config.xml`, `apksigner verify --print-certs`, `unzip -l` for embedded assets.
- Windows: `unzip -l` on the portable ZIP, MSIX manifest inspection (`AppxManifest.xml`), Inno Setup script review, workflow YAML review with `actionlint`.

---

## 4. Traceability Matrix

### 4.1 Acceptance criteria → test cases

| AC | Requirement (short) | L1 unit/static | L2 widget/state | L3 live integration | L4 Android | L5 Windows | Priority |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| AC-12.1 | Custom server URL, normalization, health probe, error feedback, persisted URL | UT-URL-01 … UT-URL-14 | WT-URL-01 … WT-URL-09 | IT-URL-01 … IT-URL-07 | AND-NET-03 | WIN-UX-07 | P0 |
| AC-12.2 | Secure token storage; 401 → single-flight JSON refresh rotation; retry once; revoked → sign-in | UT-AUTH-01 … UT-AUTH-12, UT-SEC-01 … UT-SEC-05 | WT-AUTH-01 … WT-AUTH-05 | IT-AUTH-01 … IT-AUTH-12 | AND-SEC-01 … AND-SEC-03 | WIN-SEC-01, WIN-SEC-02 | P0 |
| AC-12.3 | Login, bootstrap, registration, forced password change, Logout / Switch Server isolation | UT-PWD-01 … UT-PWD-04, UT-SRV-01 … UT-SRV-03 | WT-AUTH-06 … WT-AUTH-12, WT-PWD-01 … WT-PWD-06, WT-SRV-01 … WT-SRV-05 | IT-AUTH-13 … IT-AUTH-17, IT-PWD-01 … IT-PWD-05, IT-SRV-01 … IT-SRV-04 | AND-UX-06 | — | P0 |
| AC-12.4 | SSE streaming, Stop, re-attach on reopen/foreground, reconnect banner | UT-SSE-01 … UT-SSE-10 | WT-SSE-01 … WT-SSE-10 | IT-SSE-01 … IT-SSE-10 | AND-UX-05 | WIN-UX-06 | P0 |
| AC-12.5 | Markdown rendering, code highlighting + Copy, per-chat model override | UT-MD-01 … UT-MD-05 | WT-MD-01 … WT-MD-07 | IT-MD-01 … IT-MD-03 | — | — | P0 |
| AC-12.6 | Bots & Providers CRUD, masked keys, Test Connection | UT-PRV-01, UT-PRV-02 | WT-BOT-01 … WT-BOT-06, WT-PRV-01 … WT-PRV-07 | IT-BOT-01 … IT-BOT-03, IT-PRV-01 … IT-PRV-04 | — | — | P0 |
| AC-12.7 | Upload files/images, vision preview, download to device | UT-FILE-01 … UT-FILE-03 | WT-FILE-01 … WT-FILE-07 | IT-FILE-01 … IT-FILE-06 | AND-SHR-01, AND-SHR-02 | WIN-UX-04, WIN-UX-05 | P0 |
| AC-12.8 | Live tool-call cards, Approve/Deny, truncated output download | UT-TOOL-01 … UT-TOOL-03 | WT-TOOL-01 … WT-TOOL-08 | IT-TOOL-01 … IT-TOOL-07 | — | — | P0 |
| AC-12.9 | Memories, Routines, MCP management parity | — | WT-MEM-01 … WT-MEM-05, WT-RTN-01 … WT-RTN-06, WT-MCP-01 … WT-MCP-05 | IT-MEM-01, IT-MEM-02, IT-RTN-01, IT-RTN-02, IT-MCP-01, IT-MCP-02 | — | — | P0 |
| AC-12.10 | Admin panel; hidden/inaccessible for standard users | UT-ADM-01, UT-ADM-02 | WT-ADM-01 … WT-ADM-09 | IT-ADM-01 … IT-ADM-04 | — | — | P0 |
| AC-12.11 | Android mobile UX, pickers, Share target, cleartext LAN HTTP | UT-SHR-01 | WT-UX-01 … WT-UX-05, WT-SHR-01 … WT-SHR-04 | IT-NET-01 | AND-UX-01 … AND-UX-04, AND-SHR-03 … AND-SHR-05, AND-NET-01, AND-NET-02, AND-NET-04 | — | P0 |
| AC-12.12 | Installable Android APK, docs, passing unit/widget tests | UT-PKG-01 | — | — | AND-PKG-01 … AND-PKG-06, AND-DOC-01 | — | P0 |
| AC-12.13 | Windows multi-pane layout, picker, drag-and-drop, shortcuts | UT-UX-01, UT-UX-02 | WT-UX-06 … WT-UX-09, WT-WIN-01 … WT-WIN-07 | — | — | WIN-UX-01 … WIN-UX-03, WIN-UX-08 | P0 |
| AC-12.14 | Windows CI package (EXE/MSIX), docs, passing tests | UT-PKG-02 | — | — | — | WIN-CI-01 … WIN-CI-06, WIN-PKG-01 … WIN-PKG-04, WIN-DOC-01 | P0 |

### 4.2 M3 security, reliability & packaging requirements → test cases

| ID | Requirement | Source | Test cases | Priority |
| :--- | :--- | :--- | :--- | :--- |
| NFR-M3-SEC-1 | Tokens only in OS secure storage; never plaintext prefs/files | AC-12.2; §15.2 | UT-SEC-01, UT-SEC-02, AND-SEC-01, AND-SEC-02, WIN-SEC-01 | P0 |
| NFR-M3-SEC-2 | Tokens never logged (incl. Dio `LogInterceptor`, error reports) | AC-12.2; §15.2 | UT-SEC-03, UT-SEC-04, IT-AUTH-11 | P0 |
| NFR-M3-SEC-3 | No keystores/signing secrets committed | §15.3.4 | AND-PKG-05, WIN-CI-05 | P0 |
| NFR-M3-SEC-4 | Refresh single-flight to avoid reuse-detection family revocation | §15.2; backend reuse detection | UT-AUTH-03, UT-AUTH-04, IT-AUTH-04, IT-AUTH-05 | P0 |
| NFR-M3-SEC-5 | Admin-only UI and API guarded for standard users | AC-12.10 | UT-ADM-01, WT-ADM-07, WT-ADM-08, IT-ADM-03 | P0 |
| NFR-M3-SEC-6 | No cross-account/cross-server data leakage after logout/switch | AC-12.3 | UT-SRV-01 … UT-SRV-03, WT-SRV-02 … WT-SRV-05, IT-SRV-01 … IT-SRV-04 | P0 |
| NFR-M3-SEC-7 | Rendered Markdown/tool output is XSS-safe (no raw HTML/script execution, safe link handling) | architecture §8.1 parity | UT-MD-04, UT-MD-05, WT-TOOL-08 | P0 |
| NFR-M3-SEC-8 | Provider API keys never displayed back | AC-12.6 | WT-PRV-03, IT-PRV-02 | P0 |
| NFR-M3-REL-1 | Reconnect recovers without duplicate/missing content | AC-12.4 | UT-SSE-06 … UT-SSE-08, WT-SSE-06 … WT-SSE-08, IT-SSE-05 … IT-SSE-08 | P0 |
| NFR-M3-REL-2 | Logout/switch succeed locally even if server revoke fails (best-effort) | §15.2 | UT-SRV-02, WT-SRV-04, IT-SRV-03 | P0 |
| NFR-M3-REL-3 | Probe and requests time out with clear feedback (no infinite spinner) | AC-12.1 | UT-URL-11, WT-URL-06 | P1 |
| NFR-M3-PKG-1 | Reproducible Android APK build | AC-12.12 | AND-PKG-01, AND-PKG-02 | P0 |
| NFR-M3-PKG-2 | Windows CI produces installable package artifacts | AC-12.14; §15.3.4 | WIN-CI-01 … WIN-CI-04, WIN-PKG-01 … WIN-PKG-03 | P0 |
| NFR-M3-API-1 | Same `/api/v1` contract; zero backend changes | §15; requirements §5 API-first | IT-API-01, IT-API-02, REG-M1-*, REG-M2-* | P0 |
| NFR-M3-REG-1 | M1 and M2 suites remain 100 % green | M3-QA-1 assignment | REG-M1-01 … REG-M1-06, REG-M2-01 … REG-M2-05 | P0 |
| NFR-M3-DOC-1 | Build/install steps documented for Android and Windows | AC-12.12, AC-12.14 | AND-DOC-01, WIN-DOC-01 | P1 |

---

## 5. Layer 1 — Static Analysis & Flutter Unit Tests

Run `flutter analyze`, `dart format --output=none --set-exit-if-changed .`, `flutter test test/` in `clients/anybot_app/`.

### 5.1 Server URL normalization & health-probe classification — AC-12.1

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-URL-01 | AC-12.1 | P0 | Normalizer unit under test | Normalize `http://192.168.1.10:8080/` | `http://192.168.1.10:8080` (single trailing slash removed) |
| UT-URL-02 | AC-12.1 | P0 | — | Normalize `https://bot.example.com///` | `https://bot.example.com` (all trailing slashes removed) |
| UT-URL-03 | AC-12.1 | P1 | — | Normalize `  HTTP://Bot.Example.com:8080  ` (surrounding whitespace, uppercase scheme/host) | Trimmed; scheme and host lower-cased → `http://bot.example.com:8080` |
| UT-URL-04 | AC-12.1 | P0 | — | Normalize `192.168.1.10:8080` (no scheme) | Either rejected as invalid URL with a clear message, or defaulted to a scheme per Tech Lead ruling (§13 gap 2); behaviour must be deterministic and documented |
| UT-URL-05 | AC-12.1 | P0 | — | Normalize `ftp://host`, `javascript:alert(1)`, `file:///etc/passwd` | Rejected as invalid URL (only `http`/`https` allowed); no probe sent |
| UT-URL-06 | AC-12.1 | P1 | — | Normalize `http://`, `http://:8080`, `http://host:99999`, `http://host:abc` | Rejected as invalid URL |
| UT-URL-07 | AC-12.1 | P1 | — | Normalize `https://host/anybot/` (reverse-proxy sub-path) | Sub-path preserved without trailing slash (`https://host/anybot`); requests go to `https://host/anybot/api/v1/...` (§13 gap 3) |
| UT-URL-08 | AC-12.1 | P1 | — | Normalize `http://host:8080/api/v1` (user pasted API path) | Handled per ruling (§13 gap 3): stripped or rejected with hint; must not produce `/api/v1/api/v1/health` |
| UT-URL-09 | AC-12.1 | P1 | — | Normalize `http://[fd7a:115c:a1e0::1]:8080` (Tailscale IPv6) and `http://myhost.tailnet.ts.net:8080` | Accepted and preserved |
| UT-URL-10 | AC-12.1 | P1 | — | Normalize `http://host:8080/?x=1#frag` | Query/fragment rejected or stripped (§13 gap 3); never sent to probe |
| UT-URL-11 | AC-12.1 | P0 | Fake adapter: connection refused / DNS failure / timeout | Classify probe result for each failure | Distinct "unreachable host" error (timeout bounded, e.g. ≤ 10 s); no crash |
| UT-URL-12 | AC-12.1 | P0 | Fake adapter: TLS handshake error (self-signed / `https` URL pointing at plain HTTP port) | Classify | "TLS/protocol mismatch" error distinct from unreachable (§13 gap 4) |
| UT-URL-13 | AC-12.1 | P0 | Fake adapter: `200` HTML page, `404` JSON, `200` JSON without `status`/`version` | Classify | "Not an AnyBot server" / invalid server error; URL not persisted as connected |
| UT-URL-14 | AC-12.1 | P0 | Fake adapter: `503` `{"status":"degraded","db":"error",…}` | Classify | Treated per ruling (§13 gap 1): reachable-but-degraded warning vs blocking error; result recorded |

### 5.2 Auth interceptor, single-flight refresh & secure storage — AC-12.2

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-AUTH-01 | AC-12.2 | P0 | Stored access token | Issue any authenticated request | `Authorization: Bearer <access_token>` attached; no cookie header relied upon |
| UT-AUTH-02 | AC-12.2 | P0 | Fake adapter returns `401` once, then `200` | Request protected resource | Exactly one `POST /api/v1/auth/refresh` with JSON body `{"refresh_token": "<stored>"}` and `Content-Type: application/json`; new tokens persisted; original request retried once with new Bearer and succeeds |
| UT-AUTH-03 | AC-12.2 | P0 | Three concurrent requests all get `401` | Fire in parallel | Exactly **one** refresh call (single-flight `Completer`); all three retried with the new access token |
| UT-AUTH-04 | AC-12.2 | P0 | Refresh in flight; a retried request gets `401` again | Observe | No second refresh loop; session cleared; routed to `/login` (retry at most once) |
| UT-AUTH-05 | AC-12.2 | P0 | Refresh returns `401 refresh_token_reused` / `refresh_token_expired` / `invalid_refresh_token` | Trigger `401` on a request | Secure storage tokens deleted; in-memory auth state cleared; navigation to `/login`; queued requests fail cleanly |
| UT-AUTH-06 | AC-12.2 | P0 | Refresh endpoint itself returns `401` | Observe interceptor | Refresh call uses the separate un-intercepted `Dio`; no recursive refresh |
| UT-AUTH-07 | AC-12.2 | P0 | `POST /auth/login` returns `401` (bad credentials); `POST /auth/change-password` returns `401 invalid_credentials` | Submit | No refresh attempt; error surfaced to the form; user stays on the screen |
| UT-AUTH-08 | AC-12.3 | P0 | Endpoint returns `403 password_change_required` | Request | No refresh attempt; router redirects to `/change-password` |
| UT-AUTH-09 | AC-12.2 | P1 | Refresh returns `200` but body lacks `refresh_token` or is malformed | Trigger | Treated as refresh failure; tokens cleared; `/login`; no partial state |
| UT-AUTH-10 | AC-12.2 | P0 | Refresh succeeds | Inspect storage writes | Rotated `refresh_token` **and** new `access_token` written to secure storage before queued retries proceed |
| UT-AUTH-11 | AC-12.2 | P1 | Refresh call fails with network error (offline), not `401` | Trigger | Tokens **not** cleared (offline ≠ revoked); reconnect banner shown; retry possible later (§13 gap 6) |
| UT-AUTH-12 | AC-12.2 | P1 | SSE streamed request gets `401` before stream starts | Send message | Refresh + single retry of the stream request; if refresh fails → `/login` |
| UT-SEC-01 | AC-12.2 | P0 | Login success | Inspect fake secure storage vs fake `shared_preferences` | Both tokens only in secure storage; `shared_preferences` holds only non-secrets (theme, `server_url`) |
| UT-SEC-02 | AC-12.2 | P0 | Logout | Inspect storage | `access_token` and `refresh_token` keys deleted |
| UT-SEC-03 | AC-12.2 | P0 | Log capture enabled; login, refresh, failed request | Scan captured logs | No access/refresh token substring, no `Authorization` header value, no password |
| UT-SEC-04 | AC-12.2 | P1 | Static scan | `grep -rn "LogInterceptor\|print(\|debugPrint(" lib/` and review | No request/response body logging of auth endpoints in release; any debug logging redacts headers |
| UT-SEC-05 | AC-12.2 | P1 | Static scan | Search repo for hard-coded tokens/keys; check `pubspec` deps include `flutter_secure_storage` | None found; dependency present |

### 5.3 Forced password change & server switching logic — AC-12.3

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-PWD-01 | AC-12.3 | P0 | Router redirect logic; authenticated, `must_change_password = true` | Evaluate redirect for `/`, `/c/123`, `/bots`, `/admin`, `/settings` | All redirect to `/change-password` |
| UT-PWD-02 | AC-12.3 | P0 | `must_change_password = true` | Evaluate redirect for `/change-password` and `/login` | `/change-password` allowed; no loop |
| UT-PWD-03 | AC-12.3 | P0 | `must_change_password = false` | Navigate to `/change-password` | Redirected away (to home) or allowed as voluntary change per ruling; no forced screen |
| UT-PWD-04 | AC-12.3 | P0 | Change-password success response with new token pair | Handle response | New `access_token`/`refresh_token` replace stored ones (server revoked old refresh tokens); flag cleared; redirect to home |
| UT-SRV-01 | AC-12.3 | P0 | Switch Server invoked | Run switch routine | Best-effort `POST /auth/logout` with JSON refresh token to the **old** server; secure storage wiped; all Riverpod providers invalidated (auth, bots, conversations, messages, memories, routines, MCP, admin, providers) |
| UT-SRV-02 | AC-12.3 | P0 | Old server unreachable during switch/logout | Run switch | Local wipe still completes; user lands on server setup/login; no exception |
| UT-SRV-03 | AC-12.3 | P1 | Switch Server | Inspect persisted `server_url` | Old URL kept as pre-filled suggestion or cleared per ruling (§13 gap 8); tokens never carried to new server |

### 5.4 SSE parser & stream state — AC-12.4

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-SSE-01 | AC-12.4 | P0 | Parser | Feed `event: token\ndata: {"delta":"Hi"}\n\n` | One `token` event with delta `Hi` |
| UT-SSE-02 | AC-12.4 | P0 | Parser | Feed a frame split across chunks, including a split inside a multibyte UTF-8 char (e.g. "ñ", emoji) | Correct reassembly; no replacement characters |
| UT-SSE-03 | AC-12.4 | P1 | Parser | Feed CRLF-separated frames and `data:` split over multiple lines | Parsed per SSE spec |
| UT-SSE-04 | AC-12.4 | P1 | Parser | Feed `: ping` heartbeat comments | Ignored; connection considered alive |
| UT-SSE-05 | AC-12.4 | P0 | Parser | Feed each event type incl. `tool_call_start`, `tool_approval_required`, `tool_call_result`, `message_end` (`stop`/`stopped`/`length`/`error`), `error`, and `notice` | Each mapped to typed model; unknown event types ignored without crash (§13 gap 10) |
| UT-SSE-06 | AC-12.4 | P0 | Re-attach handler | Simulate re-attach replay: `message_start`, `token` with full accumulated text, then live tokens | Assistant message content **replaced** by snapshot then appended; no duplicated prefix (§13 gap 9) |
| UT-SSE-07 | AC-12.4 | P0 | Re-attach when generation already finished | Replay of final message + `message_end` | Final content shown once; streaming indicator cleared |
| UT-SSE-08 | AC-12.4 | P1 | Re-attach replay contains no tool events | Then `GET .../messages?after_seq=` returns message with `tool_calls` | Tool cards restored from persisted `tool_calls` (§13 gap 11) |
| UT-SSE-09 | AC-12.4 | P0 | Stop controller | Press Stop while streaming | `POST /conversations/{id}/messages/{message_id}/stop` sent with Bearer; local stream cancelled/closed after; partial text kept; status `stopped` |
| UT-SSE-10 | AC-12.4 | P1 | Malformed JSON in a `data:` line | Feed | Event skipped or error surfaced; parser keeps reading; no crash |

### 5.5 Markdown, files, tools, admin, layout, packaging units

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| UT-MD-01 | AC-12.5 | P1 | Markdown parser/renderer helpers | Parse headings, lists, tables, links, inline code, fenced code with language | AST/widgets contain each element type |
| UT-MD-02 | AC-12.5 | P1 | — | Fenced block without closing fence (mid-stream) | Rendered as code without crash |
| UT-MD-03 | AC-12.5 | P1 | — | Unknown language tag in fenced block | Plain code style; no crash |
| UT-MD-04 | AC-12.5 | P0 | — | Message containing `<script>`, `<img onerror>`, raw HTML | Rendered as text or stripped; never executed |
| UT-MD-05 | AC-12.5 | P1 | — | Link with `javascript:` / `file:` scheme | Not opened; only `http`/`https`/`mailto` allowed |
| UT-FILE-01 | AC-12.7 | P0 | Download helper | Build download request for a file | `GET /api/v1/files/{id}/content?download=true` with Bearer header (not an unauthenticated URL launch) |
| UT-FILE-02 | AC-12.7 | P1 | — | Parse `Content-Disposition: attachment; filename="…"` | Filename extracted and sanitized for local FS (no path separators) |
| UT-FILE-03 | AC-12.7 | P1 | — | Upload validation pre-check for > limit / disallowed type | Client shows server `413`/`415` error messages cleanly |
| UT-TOOL-01 | AC-12.8 | P0 | Tool card model | Map `tool_call_result` with `truncated: true`, `output_file_id` | Card exposes full-output/download action bound to `output_file_id` |
| UT-TOOL-02 | AC-12.8 | P1 | — | `truncated: false` | No download action |
| UT-TOOL-03 | AC-12.8 | P1 | — | `status` `done`/`error`/`denied`; approval `expires_at` in past | Status mapped; expired approval shows timed-out state, controls disabled |
| UT-ADM-01 | AC-12.10 | P0 | Router guard; role `user` | Evaluate redirect for `/admin` and sub-routes | Redirect to home; admin content never built |
| UT-ADM-02 | AC-12.10 | P0 | Role `admin` | Evaluate `/admin` | Allowed |
| UT-SHR-01 | AC-12.11 | P1 | Share payload mapper | Map shared `text/plain`, single image, multiple files (`ACTION_SEND_MULTIPLE` if declared) | Composer prefilled / attachments queued; unsupported types reported |
| UT-UX-01 | AC-12.13 | P0 | Breakpoint function | Widths 839, 840, 360, 1280 dp | `< 840` → mobile layout; `>= 840` → desktop multi-pane |
| UT-UX-02 | AC-12.13 | P0 | Shortcut map | Map `Ctrl+N`, `Ctrl+K`, `Enter`, `Shift+Enter`, `Esc` | Correct intents: new chat, quick switch/search, send, newline, stop/dismiss |
| UT-PRV-01 | AC-12.6 | P1 | Provider form validation | Empty name, invalid `base_url` | Validation errors; no request |
| UT-PRV-02 | AC-12.6 | P1 | Provider edit | Leave API key blank on edit | `api_key` omitted from PATCH (stored key kept) |
| UT-PKG-01 | AC-12.12 | P1 | `pubspec.yaml`, analysis options | `flutter analyze` | No errors; warnings triaged |
| UT-PKG-02 | AC-12.14 | P1 | Windows packaging config (`msix` config / Inno script) | Static review | App name, version, publisher present; version consistent with `pubspec.yaml` |

---

## 6. Layer 2 — Flutter Widget, State & Navigation Tests

`flutter test test/` widget tests with fake adapters and ProviderScope overrides. Surface sizes: phone `390x844`, tablet/desktop `1280x800`.

### 6.1 Server setup — AC-12.1

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-URL-01 | AC-12.1 | P0 | Fresh install, no stored URL | Launch app | Server setup screen shown; Continue disabled until input |
| WT-URL-02 | AC-12.1 | P0 | Fake health `200 ok` | Enter `http://192.168.1.10:8080/`, tap Connect | Probe `GET http://192.168.1.10:8080/api/v1/health` (normalized); success feedback; proceeds to `setup-status` → login/bootstrap |
| WT-URL-03 | AC-12.1 | P0 | Fake adapter connection error | Enter unreachable host | Clear "unreachable" message; stays on setup; input preserved |
| WT-URL-04 | AC-12.1 | P0 | — | Enter `not a url` / `ftp://x` | "Invalid URL" message; no network call |
| WT-URL-05 | AC-12.1 | P0 | Fake TLS error | Enter `https://` URL with bad cert / protocol mismatch | TLS/protocol mismatch message distinct from unreachable |
| WT-URL-06 | AC-12.1 | P1 | Fake adapter never responds | Connect | Loading indicator; times out with error; button re-enabled |
| WT-URL-07 | AC-12.1 | P0 | URL previously saved | Restart app (rebuild with same prefs) | Last-used normalized URL pre-filled / auto-used per design; tokens restored if valid |
| WT-URL-08 | AC-12.1 | P1 | On login screen | Use "Change server" affordance | Returns to server setup with current URL editable |
| WT-URL-09 | AC-12.1 | P1 | `setup-status` returns `needs_setup: true` | Connect | Bootstrap Admin setup screen shown instead of login |

### 6.2 Auth flows — AC-12.2, AC-12.3

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-AUTH-01 | AC-12.2 | P0 | Valid stored tokens | Launch | Goes straight to home without login |
| WT-AUTH-02 | AC-12.2 | P0 | Stored access expired, refresh valid | Launch; first API call `401` | Transparent refresh; home loads; no login flash |
| WT-AUTH-03 | AC-12.2 | P0 | Stored refresh revoked | Launch | Tokens cleared; login screen; message "session expired" optional |
| WT-AUTH-04 | AC-12.2 | P1 | Secure storage read throws (e.g. keystore invalidated) | Launch | Treated as logged out; no crash |
| WT-AUTH-05 | AC-12.2 | P0 | Session active; refresh fails mid-use | Trigger failing request | Returned to `/login`; back navigation cannot return to authenticated screens |
| WT-AUTH-06 | AC-12.3 | P0 | `needs_setup: false` | Login with email + password; separately username + password | Both succeed; tokens stored; home shown |
| WT-AUTH-07 | AC-12.3 | P0 | — | Wrong password | Error message; stays on login; no tokens stored |
| WT-AUTH-08 | AC-12.3 | P1 | Server returns `429` | Login repeatedly | Rate-limit message shown |
| WT-AUTH-09 | AC-12.3 | P0 | `needs_setup: true` | Complete bootstrap form (email, username, password ≥ 8) | `POST /auth/setup`; logged in as admin; validation errors for short password |
| WT-AUTH-10 | AC-12.3 | P0 | `allow_registration: true` | Open login | "Register" link visible; registration creates account and logs in |
| WT-AUTH-11 | AC-12.3 | P0 | `allow_registration: false` | Open login; deep-navigate to `/register` | No register link; route redirected to login |
| WT-AUTH-12 | AC-12.3 | P1 | Disabled account | Login | `401 account_disabled` message shown |

### 6.3 Forced password change — AC-12.3

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-PWD-01 | AC-12.3 | P0 | Login response `user.must_change_password = true` | Login | Routed to `/change-password`; app content not shown |
| WT-PWD-02 | AC-12.3 | P0 | On forced change screen | Attempt to navigate to `/bots`, `/admin`, back button | Stays on `/change-password` |
| WT-PWD-03 | AC-12.3 | P0 | On forced change screen | Relaunch app | Still forced to `/change-password` (flag re-read from `/auth/me` or stored user) |
| WT-PWD-04 | AC-12.3 | P0 | — | Wrong current password (`401 invalid_credentials`) | Error shown; not logged out; no refresh loop |
| WT-PWD-05 | AC-12.3 | P0 | — | Valid change | New tokens stored; home shown |
| WT-PWD-06 | AC-12.3 | P1 | — | New password too short / mismatch confirm | Validation error; no request |

### 6.4 Logout & Switch Server — AC-12.3

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-SRV-01 | AC-12.3 | P0 | Logged in as `user_a` | Logout | `POST /auth/logout` with JSON refresh token; storage wiped; login screen |
| WT-SRV-02 | AC-12.3 | P0 | `user_a` had conversations/bots loaded | Logout, log in as `user_b` | No `user_a` conversations, bots, memories, drafts or attachments visible |
| WT-SRV-03 | AC-12.3 | P0 | Logged in | Switch Server | Tokens wiped, providers invalidated, server setup shown |
| WT-SRV-04 | AC-12.3 | P1 | Server offline | Logout | Local logout completes; login screen |
| WT-SRV-05 | AC-12.3 | P0 | Active SSE stream | Logout / Switch Server during streaming | Stream cancelled locally; no late events update UI after logout |

### 6.5 Streaming chat, Stop, re-attach, reconnect — AC-12.4

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-SSE-01 | AC-12.4 | P0 | Fake stream emits `message_start`, tokens, `message_end stop` | Send message | Tokens render incrementally; streaming indicator ends |
| WT-SSE-02 | AC-12.4 | P0 | Streaming | Stop button visible during generation; tap | Stop request sent; partial text remains; "stopped" state; composer re-enabled |
| WT-SSE-03 | AC-12.4 | P1 | Stream emits `error` event | Send | Error shown on message; composer re-enabled |
| WT-SSE-04 | AC-12.4 | P0 | Conversation with active run | Reopen conversation | Re-attach `GET .../stream?after_seq=`; content continues live |
| WT-SSE-05 | AC-12.4 | P0 | App backgrounded during streaming | Simulate `AppLifecycleState.resumed` | Re-attach or catch-up performed; banner cleared |
| WT-SSE-06 | AC-12.4 | P0 | Connectivity fake goes offline | Drop | Offline/reconnect banner visible |
| WT-SSE-07 | AC-12.4 | P0 | Offline then online | Restore | Banner shows recovered then hides; missed messages fetched via `after_seq` |
| WT-SSE-08 | AC-12.4 | P0 | Re-attach snapshot replay | Replay full accumulated text after partial local render | No duplicated text |
| WT-SSE-09 | AC-12.4 | P1 | Pending approval while backgrounded | Resume | Pending Approve/Deny restored (from stream or `GET /approvals?status=pending`) |
| WT-SSE-10 | AC-12.4 | P1 | Conversation list | Search conversations | Filtered list matches query |

### 6.6 Markdown & model override — AC-12.5

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-MD-01 | AC-12.5 | P0 | Assistant message with headings, lists, table, link | Render | All elements visible and formatted |
| WT-MD-02 | AC-12.5 | P0 | Fenced code block | Render | Monospace, syntax highlighting applied |
| WT-MD-03 | AC-12.5 | P0 | Fenced code block | Tap Copy | Clipboard contains exact code text; confirmation shown |
| WT-MD-04 | AC-12.5 | P1 | Inline code | Render | Inline code styled |
| WT-MD-05 | AC-12.5 | P0 | Chat with bot default model | Open model picker | Defaults to bot's provider/model |
| WT-MD-06 | AC-12.5 | P0 | — | Override provider/model for chat | `PATCH /conversations/{id}` with overrides; subsequent sends use override; indicator shows override |
| WT-MD-07 | AC-12.5 | P1 | Override set | Clear override | Reverts to bot default |

### 6.7 Bots & providers — AC-12.6

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-BOT-01 | AC-12.6 | P0 | Logged in | List bots | Own bots listed incl. default bot |
| WT-BOT-02 | AC-12.6 | P0 | — | Create bot with name, system prompt, provider/model, enabled tools, memory, MCP servers | `POST /bots` payload matches; bot appears |
| WT-BOT-03 | AC-12.6 | P0 | — | Edit bot | `PATCH /bots/{id}`; changes persist |
| WT-BOT-04 | AC-12.6 | P0 | — | Delete bot | Confirmation asks delete vs archive conversations; correct query param sent |
| WT-BOT-05 | AC-12.6 | P1 | — | Duplicate bot | Copy appears |
| WT-BOT-06 | AC-12.6 | P1 | — | Validation: empty name | Error shown |
| WT-PRV-01 | AC-12.6 | P0 | — | List providers | Server-wide + own listed |
| WT-PRV-02 | AC-12.6 | P0 | — | Create provider (cloud and local types) | Created; appears in list |
| WT-PRV-03 | AC-12.6 | P0 | Provider with key | View/edit | Only masked hint shown; never full key |
| WT-PRV-04 | AC-12.6 | P0 | — | Test Connection success | Pass feedback with models/latency |
| WT-PRV-05 | AC-12.6 | P0 | Mock failure | Test Connection failure (incl. 404 from provider) | Fail feedback with error text |
| WT-PRV-06 | AC-12.6 | P1 | Unsaved config | Test before create (`POST /providers/test`) | Result shown |
| WT-PRV-07 | AC-12.6 | P1 | — | Delete provider | Removed after confirmation |

### 6.8 Files & vision — AC-12.7

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-FILE-01 | AC-12.7 | P0 | Fake picker returns image | Attach image | Upload multipart; attachment chip with progress |
| WT-FILE-02 | AC-12.7 | P0 | Image attached | View composer/message | Image preview thumbnail shown |
| WT-FILE-03 | AC-12.7 | P0 | Upload returns `413`/`415` | Attach | Clear error; attachment not added |
| WT-FILE-04 | AC-12.7 | P0 | Message with file | Tap download | Authenticated download; saved/opened via platform; success feedback |
| WT-FILE-05 | AC-12.7 | P1 | Assistant-generated file | Download | Works same as uploaded |
| WT-FILE-06 | AC-12.7 | P1 | Remove attachment before send | Tap remove | Removed; not sent |
| WT-FILE-07 | AC-12.7 | P1 | Download returns `404` | Download | Error shown; no empty file saved |

### 6.9 Tool cards, approvals, truncated output — AC-12.8

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-TOOL-01 | AC-12.8 | P0 | Stream `tool_call_start` | Receive | Card shows tool name, arguments, running status |
| WT-TOOL-02 | AC-12.8 | P0 | `tool_call_result done` | Receive | Status completed; output visible when expanded |
| WT-TOOL-03 | AC-12.8 | P1 | `tool_call_result error` | Receive | Failed status shown |
| WT-TOOL-04 | AC-12.8 | P0 | `tool_approval_required` | Receive | Approve / Deny buttons inline |
| WT-TOOL-05 | AC-12.8 | P0 | Pending approval | Tap Approve | `POST /approvals/{id}/approve`; card updates |
| WT-TOOL-06 | AC-12.8 | P0 | Pending approval | Tap Deny | `POST /approvals/{id}/deny`; denied status |
| WT-TOOL-07 | AC-12.8 | P1 | Approval expired / already resolved (`409`/`404`) | Tap Approve | Clean "expired/already resolved" message; buttons disabled |
| WT-TOOL-08 | AC-12.8 | P0 | `tool_call_result truncated: true` + `output_file_id`; output contains HTML | Tap download/full output | Authenticated `GET /files/{output_file_id}/content?download=true`; output rendered as text |

### 6.10 Memories, routines, MCP — AC-12.9

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-MEM-01 | AC-12.9 | P0 | — | Open Memories | Lists user-global and bot-specific with scope labels |
| WT-MEM-02 | AC-12.9 | P0 | — | Search memories | Filtered results |
| WT-MEM-03 | AC-12.9 | P0 | — | Create memory in each scope | Created in correct scope |
| WT-MEM-04 | AC-12.9 | P0 | — | Edit memory | Updated |
| WT-MEM-05 | AC-12.9 | P0 | — | Delete memory | Confirmation; removed |
| WT-RTN-01 | AC-12.9 | P0 | — | Create routine with cron + timezone | Created; validation error on invalid cron |
| WT-RTN-02 | AC-12.9 | P0 | — | Edit routine | Updated |
| WT-RTN-03 | AC-12.9 | P0 | — | Pause / resume | State toggles |
| WT-RTN-04 | AC-12.9 | P0 | — | Run now | `POST /routines/{id}/run`; feedback |
| WT-RTN-05 | AC-12.9 | P0 | — | View run history | Runs listed with status/time |
| WT-RTN-06 | AC-12.9 | P0 | — | Delete routine | Removed after confirmation |
| WT-MCP-01 | AC-12.9 | P0 | Standard user | Create `streamable-http`/`sse` server | Created |
| WT-MCP-02 | AC-12.9 | P0 | Standard user | Open transport selector | `stdio` hidden/disabled for standard user |
| WT-MCP-03 | AC-12.9 | P0 | Admin | Create `stdio` server | Allowed |
| WT-MCP-04 | AC-12.9 | P0 | — | View discovered tools; refresh discovery | Tool list shown |
| WT-MCP-05 | AC-12.9 | P0 | — | Toggle MCP server per bot; edit/delete server | Persisted via bot `enabled_tools.mcp_server_ids` |

### 6.11 Admin — AC-12.10

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-ADM-01 | AC-12.10 | P0 | Admin | Open Admin | Users list shown |
| WT-ADM-02 | AC-12.10 | P0 | Admin | Create user | Created; appears |
| WT-ADM-03 | AC-12.10 | P0 | Admin | Disable/enable user | State changes; cannot disable self (server `400`) shown cleanly |
| WT-ADM-04 | AC-12.10 | P0 | Admin | Reset password | `must_change_password` set; confirmation |
| WT-ADM-05 | AC-12.10 | P0 | Admin | Manage server-wide default providers | Settings updated |
| WT-ADM-06 | AC-12.10 | P0 | Admin | Toggle self-registration | Saved; reflected in `setup-status` |
| WT-ADM-07 | AC-12.10 | P0 | Standard user | Open navigation | Admin entry hidden |
| WT-ADM-08 | AC-12.10 | P0 | Standard user | Navigate directly to `/admin` | Redirected; no admin data fetched/shown |
| WT-ADM-09 | AC-12.10 | P1 | Admin | View server health | `GET /admin/health` details shown |

### 6.12 Adaptive layout, Android UX, share, Windows shortcuts — AC-12.11, AC-12.13

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WT-UX-01 | AC-12.11 | P0 | Surface `390x844` | Open chat | Mobile layout with drawer navigation |
| WT-UX-02 | AC-12.11 | P1 | Phone | Open model picker / attachments | Shown as bottom sheets |
| WT-UX-03 | AC-12.11 | P1 | Phone | Measure tappable controls | Touch targets ≥ 48x48 dp |
| WT-UX-04 | AC-12.11 | P0 | Phone | Show on-screen keyboard (`viewInsets`) | Composer stays visible above keyboard |
| WT-UX-05 | AC-12.11 | P1 | Phone landscape `844x390` | Rotate | Usable layout; no overflow exceptions |
| WT-UX-06 | AC-12.13 | P0 | Surface `1280x800` | Open chat | Navigation rail + conversation sidebar + chat pane + collapsible details panel |
| WT-UX-07 | AC-12.13 | P1 | Desktop | Collapse details panel; resize across 840 dp | Panel toggles; layout switches at breakpoint without losing state |
| WT-UX-08 | AC-12.13 | P1 | Desktop | Drag file over window (simulated `desktop_drop`) | Drop overlay; upload on drop |
| WT-UX-09 | AC-12.13 | P2 | Tablet `1024x768` | Open | Desktop layout per breakpoint ruling |
| WT-WIN-01 | AC-12.13 | P0 | Desktop chat | `Ctrl+N` | New chat created/opened |
| WT-WIN-02 | AC-12.13 | P0 | Desktop | `Ctrl+K` | Quick switch/search opens and focuses |
| WT-WIN-03 | AC-12.13 | P0 | Composer focused with text | `Enter` | Message sent |
| WT-WIN-04 | AC-12.13 | P0 | Composer focused | `Shift+Enter` | Newline inserted; not sent |
| WT-WIN-05 | AC-12.13 | P0 | Generating | `Esc` | Generation stopped |
| WT-WIN-06 | AC-12.13 | P1 | Dialog/search open, not generating | `Esc` | Dialog dismissed |
| WT-WIN-07 | AC-12.13 | P1 | Composer empty | `Enter` | Nothing sent |
| WT-SHR-01 | AC-12.11 | P0 | Logged in; incoming shared text | Deliver share payload | Composer prefilled with text (after choosing conversation if needed) |
| WT-SHR-02 | AC-12.11 | P0 | Incoming shared image/file | Deliver | Uploaded as attachment |
| WT-SHR-03 | AC-12.11 | P1 | Not logged in when share arrives | Deliver | Login first; shared content retained and applied after login (§13 gap 13) |
| WT-SHR-04 | AC-12.11 | P1 | `must_change_password` | Deliver share | Forced change first; content not lost or leaked |

---

## 7. Layer 3 — Live Integration Against the Docker Compose Backend

App under test (Android emulator via `http://10.0.2.2:18080`, or desktop target via `http://localhost:18080`) against QA Compose project `anybot-qa-m3` with the mock LLM. DB assertions via `docker compose exec postgres psql`.

### 7.1 Contract & server probe — AC-12.1

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-API-01 | NFR-M3-API-1 | P0 | Stack up | `GET /api/v1/openapi.json`; diff backend tree vs `3be4731` | All §15.1 endpoints present; no backend changes introduced by M3 (or each change reviewed) |
| IT-API-02 | NFR-M3-API-1 | P0 | — | `curl` login, refresh, logout with JSON body and no cookies | Token pair in JSON body; refresh rotates; logout revokes |
| IT-URL-01 | AC-12.1 | P0 | Stack healthy | Enter `http://10.0.2.2:18080/` in app | Probe succeeds; login shown |
| IT-URL-02 | AC-12.1 | P0 | — | Enter closed port / TEST-NET IP | Unreachable error within timeout |
| IT-URL-03 | AC-12.1 | P0 | — | Enter URL of a non-AnyBot HTTP server (e.g. mock web) | "Not an AnyBot server" error |
| IT-URL-04 | AC-12.1 | P0 | TLS terminator with self-signed cert; plain HTTP port | Enter `https://` to plain-HTTP port and self-signed HTTPS | TLS/protocol mismatch error (self-signed handling per §13 gap 4) |
| IT-URL-05 | AC-12.1 | P1 | Stop Redis or Postgres in QA stack | Probe | `503 degraded` handled per §13 gap 1 |
| IT-URL-06 | AC-12.1 | P0 | Connected once | Kill and relaunch app | Last-used URL restored |
| IT-URL-07 | AC-12.1 | P1 | Fresh DB | Probe + `setup-status` | Bootstrap screen shown; after setup, login screen on next launch |

### 7.2 Token storage, refresh rotation, revocation — AC-12.2

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-AUTH-01 | AC-12.2 | P0 | Fresh login | Inspect app data dir (`adb shell run-as <pkg>` on debug build, or Windows `%APPDATA%`) and `shared_preferences` XML | No plaintext access/refresh token in prefs/files; tokens in Keystore-backed storage / Credential Manager |
| IT-AUTH-02 | AC-12.2 | P0 | Logged in; access token invalid | Trigger API call | One `POST /auth/refresh` JSON body (backend log shows no cookie); rotated refresh persisted; request retried and succeeds |
| IT-AUTH-03 | AC-12.2 | P0 | After rotation | `psql`: inspect `refresh_tokens` | Old token `revoked_at` set, `replaced_by` points to new row; same `family_id` |
| IT-AUTH-04 | AC-12.2 | P0 | Access invalid; app loads several screens at once (bots, conversations, memories) | Trigger parallel `401`s | Exactly one refresh request in backend logs; all calls succeed; user stays logged in |
| IT-AUTH-05 | AC-12.2 | P0 | Demonstrate reuse risk | Replay the pre-rotation refresh token via `curl` | `401 refresh_token_reused`; family revoked; app's next refresh fails → app returns to login (documents why single-flight is required) |
| IT-AUTH-06 | AC-12.2 | P0 | Revoke user's refresh tokens server-side (admin reset password / disable) | Use app | Refresh fails; tokens cleared; login screen |
| IT-AUTH-07 | AC-12.2 | P0 | Disable user while access token valid | Use app | `401 account_disabled`; after failed refresh → login with clear message |
| IT-AUTH-08 | AC-12.2 | P1 | Refresh token expired (shorten TTL or DB update `expires_at`) | Use app | `401 refresh_token_expired` → login |
| IT-AUTH-09 | AC-12.2 | P0 | Logged in | Logout | Server refresh token revoked (DB); local storage empty; relaunch shows login |
| IT-AUTH-10 | AC-12.2 | P1 | Logged in | Kill app, relaunch | Session restored from secure storage |
| IT-AUTH-11 | AC-12.2 | P0 | Login, refresh, logout | Capture `adb logcat` / desktop stdout for app process | No token values present |
| IT-AUTH-12 | AC-12.2 | P1 | Server stopped mid-session | Make request, restart server | Network error shown with reconnect banner; tokens retained; works after recovery |

### 7.3 Auth flows & forced password change — AC-12.3

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-AUTH-13 | AC-12.3 | P0 | Zero users | Bootstrap admin from app | Admin created; logged in |
| IT-AUTH-14 | AC-12.3 | P0 | Users exist | Login with email; with username | Both succeed |
| IT-AUTH-15 | AC-12.3 | P0 | Registration enabled | Register from app | Account created, logged in |
| IT-AUTH-16 | AC-12.3 | P0 | Registration disabled by admin | Check login screen; call register via API | No register option; API `403` |
| IT-AUTH-17 | AC-12.3 | P1 | Wrong password | Login | Error; still logged out |
| IT-PWD-01 | AC-12.3 | P0 | Admin resets `user_pw` password | Login as `user_pw` in app | Forced `/change-password`; other screens blocked |
| IT-PWD-02 | AC-12.3 | P0 | `user_pw` logged in pre-change | Call data endpoints from app (trigger list load) | Server `403 password_change_required` handled by redirect, not error loop |
| IT-PWD-03 | AC-12.3 | P0 | Forced change | Submit new password | Success; DB `must_change_password = false`; app stores new token pair; home accessible |
| IT-PWD-04 | AC-12.3 | P0 | After change | Wait for access expiry / force `401` | Refresh with the **new** refresh token succeeds (old ones revoked by change-password) |
| IT-PWD-05 | AC-12.3 | P1 | Forced change pending | Kill and relaunch app | Still forced to change password |

### 7.4 Switch Server & isolation — AC-12.3

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-SRV-01 | AC-12.3 | P0 | Logged in on server A (`:18080`) | Switch Server → server B (`:18081`), log in | Only server B data shown; no server A bots/conversations |
| IT-SRV-02 | AC-12.3 | P0 | After switch | Check server A DB | Old refresh token on A revoked |
| IT-SRV-03 | AC-12.3 | P1 | Server A down | Switch Server | Local state cleared; can connect to B |
| IT-SRV-04 | AC-12.3 | P0 | Switch back to A | Connect to A | Login required on A (no stale session) |

### 7.5 Streaming, Stop, re-attach, reconnect — AC-12.4

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-SSE-01 | AC-12.4 | P0 | Mock LLM slow stream | Send message | Incremental tokens visible before completion (through Nginx, no buffering) |
| IT-SSE-02 | AC-12.4 | P0 | Streaming | Tap Stop | Stop endpoint called; DB message `status = stopped`; partial content kept |
| IT-SSE-03 | AC-12.4 | P1 | Generation finished | Tap Stop late / call stop | No error; final state unchanged |
| IT-SSE-04 | AC-12.4 | P0 | Streaming | Navigate away and back to conversation | Re-attaches; continues live to completion |
| IT-SSE-05 | AC-12.4 | P0 | Streaming | Background app (Android Home) and foreground | Re-attach; content complete, no duplicates |
| IT-SSE-06 | AC-12.4 | P0 | Streaming | Disable network (emulator airplane mode) | Offline banner |
| IT-SSE-07 | AC-12.4 | P0 | Offline | Re-enable network after generation finished | Banner recovers; final message fetched via catch-up; shown once |
| IT-SSE-08 | AC-12.4 | P1 | Streaming with tool calls | Background during tool execution, resume | Tool cards restored (from history `tool_calls`), final answer correct |
| IT-SSE-09 | AC-12.4 | P1 | Approval pending | Background, resume | Approve/Deny still available and functional |
| IT-SSE-10 | AC-12.4 | P1 | Mock LLM returns provider error | Send | Error event rendered; conversation usable |

### 7.6 Parity features — AC-12.5 … AC-12.10

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| IT-MD-01 | AC-12.5 | P0 | Mock LLM returns Markdown with table + code | Send | Rendered correctly; Copy works |
| IT-MD-02 | AC-12.5 | P0 | Two providers/models via mock | Set per-chat override | `message_start.model_id`/`provider_id` reflect override |
| IT-MD-03 | AC-12.5 | P1 | Override cleared | Send | Bot default model used |
| IT-BOT-01 | AC-12.6 | P0 | — | Create/edit/delete bot in app | Reflected via API `GET /bots` |
| IT-BOT-02 | AC-12.6 | P1 | Bot with tools/memory/MCP config | Edit in app, verify via API | Config persisted |
| IT-BOT-03 | AC-12.6 | P1 | Delete bot with conversations | Choose archive | Conversations archived |
| IT-PRV-01 | AC-12.6 | P0 | Mock LLM as provider | Create provider, Test Connection | Pass with model list |
| IT-PRV-02 | AC-12.6 | P0 | Provider with key | Reload provider in app; inspect API response | Masked key only |
| IT-PRV-03 | AC-12.6 | P0 | Bad base URL | Test Connection | Fail feedback (e.g. provider 404) |
| IT-PRV-04 | AC-12.6 | P1 | — | Update/delete provider | Persisted |
| IT-FILE-01 | AC-12.7 | P0 | Image on device | Upload image, send to vision bot | Stored; mock LLM receives image part |
| IT-FILE-02 | AC-12.7 | P0 | Uploaded file | Download | Bytes identical (checksum) to upload; saved to device location |
| IT-FILE-03 | AC-12.7 | P0 | Tool-generated file | Download | Succeeds with Bearer |
| IT-FILE-04 | AC-12.7 | P0 | `user_b` file id | Request content as `user_a` through app path | `404`; error shown |
| IT-FILE-05 | AC-12.7 | P1 | Oversized / disallowed file | Upload | `413`/`415` message |
| IT-FILE-06 | AC-12.7 | P1 | Access token expired | Download | Refresh + retry; download succeeds |
| IT-TOOL-01 | AC-12.8 | P0 | `bot_tools`, mock tool call | Send | Live card running → completed |
| IT-TOOL-02 | AC-12.8 | P0 | `approve_every` shell | Send | Approval card; Approve executes |
| IT-TOOL-03 | AC-12.8 | P0 | Approval | Deny | Command not executed; denied status |
| IT-TOOL-04 | AC-12.8 | P1 | Approval timeout (shortened) | Wait | Timed-out state shown cleanly |
| IT-TOOL-05 | AC-12.8 | P0 | Shell output > 20 KB | Send | `truncated: true`; download action visible |
| IT-TOOL-06 | AC-12.8 | P0 | Truncated output | Download full output | File from `/files/{output_file_id}/content` saved; full size > displayed snippet |
| IT-TOOL-07 | AC-12.8 | P1 | Other user's output file | Attempt download | `404` |
| IT-MEM-01 | AC-12.9 | P0 | — | CRUD + search memories in app | Matches API state |
| IT-MEM-02 | AC-12.9 | P1 | Bot-specific scope | Filter by bot | Correct scope |
| IT-RTN-01 | AC-12.9 | P0 | — | Create, edit, pause, resume, run now, delete | Matches API state |
| IT-RTN-02 | AC-12.9 | P1 | Routine ran | View history | Runs listed |
| IT-MCP-01 | AC-12.9 | P0 | Mock MCP | Add server, view tools, toggle per bot, delete | Works |
| IT-MCP-02 | AC-12.9 | P1 | Standard user | Attempt `stdio` via API from app path | Rejected; UI hides option |
| IT-ADM-01 | AC-12.10 | P0 | Admin | List/create/disable users, reset password | Works; reset user forced to change password |
| IT-ADM-02 | AC-12.10 | P0 | Admin | Toggle registration; view health | Works |
| IT-ADM-03 | AC-12.10 | P0 | Standard user | Call `/admin/users` with user token | `403 admin_required`; app hides/blocks admin |
| IT-ADM-04 | AC-12.10 | P1 | Admin demoted while in admin panel | Perform admin action | `403` handled; admin UI removed after refresh of profile |
| IT-NET-01 | AC-12.11 | P0 | Android emulator, cleartext `http://10.0.2.2:18080` | Connect, login, stream chat | Works over cleartext HTTP |

---

## 8. Layer 4 — Android APK Build, Manifest, Cleartext & Share-Intent Verification

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| AND-PKG-01 | AC-12.12 | P0 | Clean checkout of M3 merge commit | `flutter pub get && flutter build apk --release` | Exit 0; `build/app/outputs/flutter-apk/app-release.apk` exists |
| AND-PKG-02 | AC-12.12 | P1 | Repeat build from clean (`flutter clean`) | Build twice | Both succeed; same contents (reproducible apart from timestamps/signatures) |
| AND-PKG-03 | AC-12.12 | P0 | APK built | `flutter test` (unit + widget) | All pass |
| AND-PKG-04 | AC-12.12 | P0 | APK built | `apksigner verify --print-certs` | Valid signature; signing mode recorded (release key vs debug fallback) |
| AND-PKG-05 | NFR-M3-SEC-3 | P0 | Repo | `git ls-files | grep -Ei '\.(jks|keystore|p12)$|key.properties$'`; check `.gitignore` | No keystores or `key.properties` committed; ignored |
| AND-PKG-06 | AC-12.12 | P0 | Emulator/device | `adb install -r app-release.apk`; launch | Installs and launches without crash |
| AND-DOC-01 | AC-12.12 | P1 | `clients/README.md` | Follow documented build/install steps verbatim | Steps accurate and complete |
| AND-NET-01 | AC-12.11 | P0 | APK | `apkanalyzer manifest print`; inspect `networkSecurityConfig` | `INTERNET` permission present; `android:networkSecurityConfig` references `@xml/network_security_config` |
| AND-NET-02 | AC-12.11 | P0 | APK | Dump `res/xml/network_security_config.xml` | Cleartext permitted (`cleartextTrafficPermitted="true"` on base-config or domain-config) per §15.3.2; scope recorded (§13 gap 14) |
| AND-NET-03 | AC-12.1, AC-12.11 | P0 | Emulator | Connect to `http://10.0.2.2:18080` and LAN IP | Works; HTTPS URL also works |
| AND-NET-04 | AC-12.11 | P1 | APK | Check `minSdk`/`targetSdk` | Compatible with network security config behaviour (config honoured on API ≥ 24) |
| AND-SHR-01 | AC-12.7 | P0 | Emulator | Use file/photo picker to attach | Picker opens; file uploaded |
| AND-SHR-02 | AC-12.7 | P1 | Emulator | Download file | Saved to accessible location (Downloads/share sheet) |
| AND-SHR-03 | AC-12.11 | P0 | APK | Manifest intent filters | `ACTION_SEND` with `text/plain`, `image/*`, `*/*` (and `ACTION_SEND_MULTIPLE` if supported) |
| AND-SHR-04 | AC-12.11 | P0 | Emulator, logged in | Share text from another app → AnyBot | Text lands in composer |
| AND-SHR-05 | AC-12.11 | P0 | Emulator | Share image/file → AnyBot | Attached to chat |
| AND-SEC-01 | AC-12.2 | P0 | Debug build installed | `run-as` inspect `shared_prefs/` and files | No plaintext tokens |
| AND-SEC-02 | AC-12.2 | P1 | Manifest | Check `allowBackup` / `dataExtractionRules` / `fullBackupContent` | Secure storage excluded from cloud backup/device transfer, or documented (§13 gap 15) |
| AND-SEC-03 | AC-12.2 | P1 | Release build | `adb logcat` during login/refresh | No tokens logged |
| AND-UX-01 | AC-12.11 | P0 | Emulator portrait | Navigate app | Drawer navigation; no overflow |
| AND-UX-02 | AC-12.11 | P1 | Emulator | Open keyboard in chat | Composer visible |
| AND-UX-03 | AC-12.11 | P1 | Emulator | Rotate to landscape | Layout adapts |
| AND-UX-04 | AC-12.11 | P2 | Emulator | Dark/light theme | Follows system / toggle persisted |
| AND-UX-05 | AC-12.4 | P1 | Emulator streaming | Background/foreground | Re-attach works on device |
| AND-UX-06 | AC-12.3 | P1 | Emulator | Logout, login other user | No data leak |

---

## 9. Layer 5 — Windows Desktop Layout, Shortcuts & CI Packaging Validation

The QA box is Linux. Layout/shortcut behaviour is covered by L2 widget tests at desktop sizes on any host; native Windows execution and package installation are verified from GitHub Actions `windows-latest` artifacts/logs, or on a Windows machine only with user approval. Cases that cannot be executed are reported as **blocked**, not passed.

| ID | AC | Pri | Preconditions | Steps | Expected |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WIN-UX-01 | AC-12.13 | P0 | Windows build running (or CI screenshot/integration test) | Open chat at ≥ 840 dp width | Rail + sidebar + chat pane + collapsible details |
| WIN-UX-02 | AC-12.13 | P0 | Windows | Exercise all shortcuts | Behave as WT-WIN-01 … WT-WIN-06 |
| WIN-UX-03 | AC-12.13 | P1 | Windows | Resize window below 840 dp | Switches to compact layout without errors |
| WIN-UX-04 | AC-12.13, AC-12.7 | P0 | Windows | Native file picker upload | File uploaded |
| WIN-UX-05 | AC-12.13, AC-12.7 | P0 | Windows | Drag-and-drop file onto window | Uploaded |
| WIN-UX-06 | AC-12.4 | P1 | Windows | Minimize/restore during streaming | Re-attach/catch-up works |
| WIN-UX-07 | AC-12.1 | P1 | Windows | Connect to LAN HTTP URL | Works |
| WIN-UX-08 | AC-12.7 | P1 | Windows | Download file | Saved via save dialog/Downloads |
| WIN-SEC-01 | AC-12.2 | P0 | Windows logged in | Inspect Credential Manager / app data | Tokens in Credential Manager; none plaintext in files/prefs |
| WIN-SEC-02 | AC-12.2 | P1 | Windows | Logout | Credentials removed |
| WIN-CI-01 | AC-12.14 | P0 | Workflow file from M3-DEVOPS-1 | Review YAML (`actionlint`) | Job runs on `windows-latest`; checks out code; installs pinned Flutter |
| WIN-CI-02 | AC-12.14 | P0 | Workflow | Review steps | Runs `flutter analyze` and `flutter test`; fails job on failure |
| WIN-CI-03 | AC-12.14 | P0 | Workflow | Review build step | `flutter build windows --release` |
| WIN-CI-04 | AC-12.14 | P0 | Workflow | Review packaging + upload | Produces portable ZIP and Inno Setup EXE and/or MSIX; uploaded via `actions/upload-artifact` |
| WIN-CI-05 | NFR-M3-SEC-3 | P0 | Workflow + repo | Check secrets usage | Signing secrets only from GitHub secrets; none committed; unsigned fallback documented |
| WIN-CI-06 | AC-12.12 | P0 | Android CI job | Review | `ubuntu-latest` builds APK, runs analyze/test, uploads APK artifact |
| WIN-PKG-01 | AC-12.14 | P0 | CI artifacts (if accessible) | Download/inspect | Artifact present, non-empty |
| WIN-PKG-02 | AC-12.14 | P0 | Portable ZIP | `unzip -l` | Contains `anybot_app.exe` (actual name), `flutter_windows.dll`, `data/` |
| WIN-PKG-03 | AC-12.14 | P1 | MSIX/EXE | Inspect manifest/installer script | Identity, version, install location correct |
| WIN-PKG-04 | AC-12.14 | P1 | Windows machine (if approved) | Install and launch | Installs, launches, connects |
| WIN-DOC-01 | AC-12.14 | P1 | Docs | Follow Windows build/install docs | Accurate |

---

## 10. Layer 6 — M1/M2 Regression Gate

| ID | Suite | Pri | Command (QA project) | Expected |
| :--- | :--- | :--- | :--- | :--- |
| REG-M1-01 | Backend unit/integration | P0 | `cd backend && pytest -q && ruff check .` | All pass (≥ 98), ruff clean |
| REG-M1-02 | Frontend PWA | P0 | `npm run typecheck && npm run lint && npm test && npm run build` | All pass (≥ 58 vitest) |
| REG-M1-03 | Live API M1 | P0 | `qa/api/test_m1_live.py` | All pass |
| REG-M1-04 | Playwright M1 E2E + PWA | P0 | `qa/e2e/m1_e2e.mjs` | All pass |
| REG-M1-05 | Clean Compose smoke | P0 | fresh QA volumes `up -d --build` | All services healthy |
| REG-M1-06 | Cookie refresh still works for PWA | P0 | PWA login + refresh via cookie | Unchanged by native JSON-body support |
| REG-M2-01 | Live API M2 | P0 | `qa/api/test_m2_live.py` | All pass |
| REG-M2-02 | Playwright M2 E2E | P0 | `qa/e2e/m2_e2e.mjs` | All pass |
| REG-M2-03 | Sandbox hardening | P0 | M2 L1 sandbox checks | Unchanged |
| REG-M2-04 | M2 bug regressions | P0 | `BUG-M2-001` … `BUG-M2-004` checks | Still fixed |
| REG-M2-05 | Backend diff | P0 | `git diff 3be4731..HEAD -- backend/` | Empty, or reviewed and approved |

---

## 11. Exploratory Testing (manual, time-boxed ~2 h)

- Switch server while a stream is active and while an upload is in progress.
- Rotate device during streaming and during forced password change.
- Share into the app while it is cold-started vs already running.
- Very long server URLs, Unicode hostnames (IDN), trailing spaces pasted from chat apps.
- Token expiry exactly while Stop is pressed.
- Two app instances on Windows (if allowed) refreshing concurrently.
- Large Markdown message (100 KB) rendering performance.

---

## 12. Phase 2 Execution & Milestone 3 Release Gate

### 12.1 Execution order
1. QA worktree only; record commit under test.
2. L6 regression on clean Compose QA stack.
3. L1 + L2 `flutter analyze` / `flutter test`.
4. L3 live integration against QA stack with mock LLM.
5. L4 APK build + manifest inspection + emulator checks.
6. L5 Windows workflow review + artifact inspection.
7. Exploratory session; report `docs/qa-report-m3.md`.

### 12.2 Severity definitions
Same as M1/M2: **S1 Blocker** (token leak, cross-account/server data leak, auth bypass, admin access for standard user, forced password change bypass); **S2 Critical** (an M3 AC fails with no workaround, APK not installable); **S3 Major** (partial AC with workaround); **S4 Minor** (cosmetic).

### 12.3 Verdict rules
**PASS** only if: every P0 test mapped to `AC-12.1` … `AC-12.14` passes; every P0 NFR-M3 test passes; L6 regression 100 % green; zero open S1/S2; Android APK built and installed; Windows packaging verified via CI evidence or executed; no secrets committed.
**CONDITIONAL PASS:** no S1/S2; only S3/S4 or P1/P2 failures or blocked Windows GUI checks with CI evidence, each listed; Tech Lead decides.
**FAIL:** any S1/S2 open, any P0 failing, any AC not demonstrably met, any regression, or a required layer not executed.

### 12.4 Defect reporting
Each bug: ID (`BUG-M3-nnn`), title, severity, AC/NFR, commit, steps, expected vs actual, logs/screenshots, owner (Frontend/DevOps/Backend).

---

## 13. Ambiguities & Spec Gaps for Tech Lead Ruling

1. **Health `503 degraded`:** `/api/v1/health` returns `503` with a valid AnyBot JSON body when DB/Redis is down. Should the probe treat this as "reachable but degraded" (allow continuing to login, with a warning) or as failure? (UT-URL-14, IT-URL-05)
2. **Missing scheme:** AC-12.1 does not say what happens for `192.168.1.10:8080`. Default to `http://` (LAN-friendly), default to `https://`, or reject? (UT-URL-04)
3. **Normalization details:** handling of sub-paths (`https://host/anybot`), pasted `/api/v1` suffix, query strings/fragments, case, and default ports is unspecified. (UT-URL-03, UT-URL-07, UT-URL-08, UT-URL-10)
4. **TLS errors & self-signed certificates:** self-hosted HTTPS often uses self-signed certs. Is there any user-approved trust option, or always a hard "TLS/protocol mismatch" error? Also, is a distinct message required for protocol mismatch vs certificate error? (UT-URL-12, IT-URL-04)
5. **Non-AnyBot server detection:** must the probe validate the health JSON shape (`status`, `version`) to reject other HTTP servers? Assumed yes. (UT-URL-13)
6. **Refresh on network failure:** §15.2 says clear tokens on refresh failure/revocation. A network error during refresh is a failure but not a revocation; clearing tokens would log users out when briefly offline. Proposed: clear only on `401` refresh responses. (UT-AUTH-11, IT-AUTH-12)
7. **`401` on credential endpoints:** `/auth/change-password` returns `401 invalid_credentials` for a wrong current password, and login returns `401`. The interceptor must exclude auth endpoints from refresh-on-401, otherwise a wrong current password triggers refresh/logout. Confirm. (UT-AUTH-07, WT-PWD-04)
8. **Switch Server URL handling:** should the previous server URL stay pre-filled after Switch Server, and should a list of recent servers be kept? Also confirm Switch Server revokes the old refresh token on the old server (best-effort) as Logout does. (UT-SRV-03, IT-SRV-01)
9. **Re-attach ignores `after_seq` for active streams:** in `attach_conversation_stream`, an active in-process stream replays `message_start` + the full accumulated text as one `token`, ignoring `after_seq`. `after_seq` only filters which completed assistant message is replayed. The client must replace (not append) the in-progress message content, and `after_seq` semantics differ from `GET .../messages?after_seq=`. Also the active-stream registry is in-process, so with multiple uvicorn workers re-attach may hit the DB replay path. Confirm expected client behaviour. (UT-SSE-06, WT-SSE-08)
10. **Undocumented `notice` SSE event:** the backend emits `event: notice` (e.g. non-vision image notice, §13.5 M1), which is not in the §6.3 schema or §15.2 event list. Client must handle/display it without crashing. (UT-SSE-05)
11. **Tool cards on re-attach:** tool events emitted before re-attaching are not replayed by `/stream`, and the completed-message replay does not include `tool_calls`. Assumed the client restores cards and pending approvals from `GET .../messages` (`tool_calls`) and `GET /approvals?status=pending`. Confirm. (UT-SSE-08, IT-SSE-08, IT-SSE-09)
12. **Stop semantics:** confirm Stop must call the stop endpoint (disconnect alone does not cancel, §6.4), and define behaviour when Stop is pressed before `message_start` provides `message_id`. (UT-SSE-09)
13. **Share target while logged out / forced password change:** where shared content is held, and whether it survives login, is unspecified. (WT-SHR-03, WT-SHR-04)
14. **Cleartext scope:** §15.3.2 allows cleartext HTTP globally via network security config. Confirm global cleartext is acceptable (vs limiting to user-entered hosts, which Android cannot do dynamically), and whether `usesCleartextTraffic` is also set. (AND-NET-02)
15. **Android backup:** should `flutter_secure_storage` data be excluded from Android auto-backup/device transfer? Not specified. (AND-SEC-02)
16. **Android signing for release APK:** §15.3.4 allows debug-signing fallback. Is a debug-signed APK acceptable for AC-12.12 "installable APK" sign-off? (AND-PKG-04)
17. **Windows package format:** AC-12.14 and §15.3.4 say "EXE installer and/or MSIX" plus portable ZIP. Which artifact(s) are mandatory for sign-off? (WIN-CI-04, WIN-PKG-03)
18. **Windows execution environment:** no Windows machine is available to QA on the box, and pushing/running CI may need user approval. Is CI workflow review + artifact inspection sufficient evidence for AC-12.13/AC-12.14 device behaviour, or is a Windows run required? (L5)
19. **Android emulator availability:** emulator/KVM availability on the box is unconfirmed; if unavailable, device-level checks may need to fall back to desktop-target integration tests + static APK inspection. (L3/L4)
20. **Download on native platforms:** file content requires a Bearer header, so the app must download via authenticated HTTP and save locally; confirm expected save location/UX (Downloads vs share sheet vs save dialog). Also confirm `?download=true` should be used for images. (UT-FILE-01, WIN-UX-08)
21. **Voluntary password change & profile:** AC-12.3 covers forced change only; is a profile screen with voluntary password change/timezone in M3 parity scope? (UT-PWD-03)
22. **Admin entry for demoted admin:** behaviour when an admin is demoted mid-session is unspecified. (IT-ADM-04)

---

## 14. Deliverables for Phase 2

- Flutter test additions under review only (no app source changes by QA unless agreed): `clients/anybot_app/test/`, `integration_test/` if added by FE.
- QA scripts: APK manifest/cleartext inspection, live contract probes, log token scans.
- `docs/qa-report-m3.md` with AC-by-AC verdict.
