# AnyBot — Milestone 3 QA Verification Report

**Project:** `anybot` (AnyBot)
**Task:** M3-QA-1 Phase 2 — Native Clients Verification (Flutter Android APK first, then Windows Desktop)
**QA Engineer:** QA Engineer
**Tested Commit (`main`):** `1b124a7` (includes `M3-DEVOPS-1` `9528444`, `M3-FE-1` `8855bfe`, `M3-FE-2` `902b675`)
**QA Branch:** `qa/m3-test-suite` (worktree `/workspace/projects/anybot-qa`)
**Date:** December 26, 2026 (UTC-5)
**Environment:** Linux box, Flutter `3.50.4` (stable), Dart `3.14.4`, OpenJDK `17.0.21.1` (Temurin), Android SDK `34/35/36` (build-tools `36.0.0`), Docker `26.1.5+dfsg1`, Docker Compose `v2.26.1-4`, PostgreSQL `pgvector/pgvector:pg16`, Redis `7-alpine`, `tecnativa/docker-socket-proxy:v0.5.0`, `anybot-sandbox:latest`, mock LLM/web/MCP servers
**Overall Verdict:** **FAIL** *(1 S2 defect `BUG-M3-01` violating AC-12.2 / §15.4 #6 + 2 S3 defects `BUG-M3-02`, `BUG-M3-03`; all other layers pass — quick, targeted fixes needed from Frontend Engineer before M3 sign-off)*

---

## Executive Summary

Milestone 3's Flutter client (`clients/anybot_app/`), Android release APK build, Windows CI/MSIX packaging configuration, and M1+M2 regressions were verified across six layers (**L1**–**L6**) against `main` @ `1b124a7` without modifying any application source code.

Overall quality is strong:
- `flutter analyze` passed with **0 issues**.
- **49/49** Flutter unit & widget tests passed (**38** baseline + **11** new QA edge-case tests in `test/qa_m3_edge_cases_test.dart`).
- **10/10** live cookie-less Dart/Flutter repository integration tests (`test/qa_m3_live_api_test.dart`) passed against an isolated PostgreSQL 16 Docker Compose stack (`anybot-qa-m3`).
- `make build-android-apk` produced a valid, signed **64.0 MB** release APK (`app-release.apk`) passing manifest, cleartext LAN HTTP, `allowBackup=false`, Share intent, ABI, and secret-free inspections.
- Windows CI workflow (`.github/workflows/clients.yml`) YAML is valid and `msix_config:` matches `msix-3.18.0/lib/src/configuration.dart`.
- All M1+M2 regressions (**98/98** backend `pytest`, `ruff` clean, **58/58** frontend `vitest`, `tsc`, `eslint`, `vite build` clean) remain green.

However, **1 S2 defect** and **2 S3 defects** were uncovered in code audit and live testing:
1. **`BUG-M3-01` (S2 — Blocker, Frontend Engineer):** `AuthController.bootstrap()` clears stored tokens on a **transient** `/api/v1/auth/refresh` failure (5xx/network/timeout) because `AuthInterceptor` rethrows the original `401` `DioException`, violating **AC-12.2 / §15.4 #6**.
2. **`BUG-M3-02` (S3, Frontend Engineer):** `replayDio` inside `AuthInterceptor` has no interceptor, so a `403` returned on a retried `/api/v1/admin/*` request after a `401` token refresh does not fire `onAdminForbidden` (§15.4 #21).
3. **`BUG-M3-03` (S3, Frontend Engineer):** `BotsRepository.updateBot()` unconditionally sends `'description': null`, `'provider_id': null`, and `'model_id': null` when omitted, wiping those fields on the live backend via `model_fields_set` (proven live: `BOT_PATCH_CHECK: desc=null, provider=null, model=null`; current `bots_screen.dart` always passes all fields so the UI form avoids triggering it today).

---

## L1–L6 Verification Results Summary

| Layer | Scope | Result | Counts / Key Evidence |
| :--- | :--- | :--- | :--- |
| **L1 — Static & Security** | `flutter pub get`, `flutter analyze`, static scan of `lib/` | **PASS** | `flutter analyze`: **0 issues**. Zero token/secret logging calls (`print`, `debugPrint`, `LogInterceptor`, `logger`); only a doc comment in `secure_token_store.dart:5`. Tokens stored exclusively via `FlutterSecureStorage`; `SharedPreferences` stores only `server_url` and `theme_mode`. Zero `badCertificateCallback` / TLS bypasses or `TODO`/`FIXME` markers. |
| **L2 — Unit & Widget** | Baseline `test/` + `test/qa_m3_edge_cases_test.dart` | **PASS** *(docs `BUG-M3-01`/`02`)* | **49 passed, 0 failed, 10 skipped** (L3 skipped unless `ANYBOT_LIVE_URL` is set): **38** existing baseline tests + **11** QA edge-case tests (URL normalization/ports/IPv6, no-`Cookie` Bearer check, `BUG-M3-01` & `BUG-M3-02` probes, SSE CRLF/keep-alive/`notice`/`error`/unknown/re-attach replace, Router guards, `switchServer` state isolation, `fileContent?download=true`). |
| **L3 — Live-API Integration** | `test/qa_m3_live_api_test.dart` against isolated Postgres 16 Compose stack (`anybot-qa-m3`) | **PASS** *(exposes `BUG-M3-03`)* | **10/10 passed** (3s) exercising real Flutter repositories cookie-lessly against `http://127.0.0.1:18080`: health probe & non-AnyBot rejection, Admin setup/login/getMe/single-flight JSON refresh rotation/revoked refresh `401`, Providers CRUD + Test Connection, Bots CRUD + duplicate + delete (live `BOT_PATCH_CHECK: desc=null, provider=null, model=null`), File upload/metadata/auth download/unauth `401`, SSE stream/history/re-attach/Stop (`STOP_CHECK: stopSent=true`), Memories CRUD (`global`), Routines CRUD/pause/resume/run/runs (`dedicated`), MCP `server`-scope refresh (`healthy`, 3 tools) + `personal`-scope SSRF block, Admin `must_change_password` `403` gating + password change + Admin `403` demotion hook + logout revocation. Backend logs clean (zero tracebacks, errors, or secret leaks). |
| **L4 — Android APK & Manifest** | `make build-android-apk` + `aapt`/`apksigner`/`unzip` | **PASS** | Built `app-release.apk` (**64,033,160 bytes / 64.0 MB**, SHA-256 `f0d4199895183542adb0381521efefab26bcec50243ce825106a05a145b54964`) in 69.6s. Package `com.anybot.anybot_app`, `versionCode=1`, `versionName=1.0.0`, `minSdk=24`, `targetSdk=36`, label `AnyBot`. Verified: `android:allowBackup="false"`, `android:usesCleartextTraffic="true"`, `android:networkSecurityConfig=@0x7f100002` (`res/8G.xml`: `cleartextTrafficPermitted="true"`, system trust anchors), `INTERNET` permission, `ACTION_SEND` (`text/plain`, `image/*`, `*/*`), `ACTION_SEND_MULTIPLE` (`image/*`, `*/*`), `apksigner verify` valid (v2 scheme, `CN=Android Debug` fallback per §15.4 #16), non-debuggable, 3 ABIs (`arm64-v8a`, `armeabi-v7a`, `x86_64`), zero bundled keystores/secrets. |
| **L5 — Windows Packaging & CI** | `.github/workflows/clients.yml`, `pubspec.yaml` `msix_config:`, `windows/runner/*` | **PASS** *(minor obs)* | Valid YAML with 4 jobs (`check-scaffold`, `analyze-and-test`, `build-android`, `build-windows`). Confirmed against installed `msix-3.18.0/lib/src/configuration.dart`: `--build-windows false` supported, `_updateBuildFilesFolder()` detects `build/windows/x64/runner/Release`, `identity_name: com.anybot.app`, `publisher_display_name: AnyBot`, `msix_version: 1.0.0.0`, `architecture: x64`, `capabilities: internetClient`, `install_certificate: false`, `store: false` all valid; falls back cleanly to bundled test cert. Uploads both `anybot-windows-x64.zip` and `*.msix` (14d retention, `if-no-files-found: error`). No hardcoded secrets. Minor polish noted in `OBS-M3-01`–`03`. |
| **L6 — Regression** | `.gitignore`, `Makefile`, Backend & Frontend suites | **PASS** | `.gitignore` ignores Flutter build outputs, `.dart_tool`, `dist-windows`, `*.jks`, `*.keystore`, `key.properties` while negating `!clients/**/lib/**/data/` (`git status` clean after APK build). `Makefile` exposes `flutter-analyze`, `flutter-test`, `build-android-apk`. Backend: `ruff check .` `All checks passed!`, `pytest -q` **98 passed** (16.33s). Frontend: `tsc -b` clean, `eslint .` clean, `vitest` **58 passed** (9 files, 3.77s), `vite build` clean (existing 823.69 kB chunk warning). |

---

## Acceptance Criteria Traceability Matrix (M3 — `AC-12.1`–`AC-12.14`)

| AC | Requirement (short) | Verdict | Evidence |
| :--- | :--- | :--- | :--- |
| **AC-12.1** | Custom Server URL & Health Probe | **PASS** | Unit tests (`url_utils_and_probe_test.dart`, `qa_m3_edge_cases_test.dart`) + L3 #01 live probe (`200 ok`, `/api/v1/` normalized, non-AnyBot rejected). Handles `503 degraded`, missing scheme, query/fragment, TLS vs protocol mismatch, unreachable/timeout. |
| **AC-12.2** | Secure Token Storage & JSON-Body Refresh Rotation | **FAIL** | Storage scan + L3 #02 single-flight JSON refresh rotation + revoked `401` pass, **but `BUG-M3-01` (S2)** causes `AuthController.bootstrap()` to clear valid tokens when refresh fails transiently (`5xx`/network/timeout) during startup `getMe()`, violating §15.4 #6. |
| **AC-12.3** | Auth Flows, Forced Password Change & Server Switching | **PASS** | L3 #02 & #10 (setup, login, wrong-pw exclusion, `must_change_password` `403` gating, password change, logout revocation) + `router_and_auth_guards_test.dart` + `qa_m3_edge_cases_test.dart` (`switchServer` isolation). |
| **AC-12.4** | Streaming Chat, Stop, Re-Attach & Reconnect | **PASS** | `sse_and_streaming_test.dart` + `qa_m3_edge_cases_test.dart` (CRLF, comments, `notice`, `error`, unknown, replace-not-append on re-attach, Stop before `message_start`) + L3 #06 live SSE stream/history/re-attach/Stop. |
| **AC-12.5** | Rich Message Rendering & Per-Chat Model Override | **PASS** | `chat_widgets_test.dart` (Markdown headings/code blocks/Copy) + `chat_repository.dart` (`updateConversation` explicit null override keys). |
| **AC-12.6** | Bots & LLM Providers CRUD | **PASS** *(latent `BUG-M3-03`)* | `management_screens_test.dart` (Bots `auto_all` warning, archive/delete choice; Providers masked key + Test Connection) + L3 #03 & #04 live CRUD. Note **`BUG-M3-03` (S3)** in `BotsRepository.updateBot()` for partial-PATCH callers. |
| **AC-12.7** | Files & Vision Attachments | **PASS** | L3 #05 live upload, metadata, authenticated `?download=true` bytes round-trip (UTF-8 emoji intact), unauth `401`; `file_download_service.dart` verified; `desktop_drop` + `file_picker` wired. |
| **AC-12.8** | Live Tool-Call Cards, Approvals & Truncated Output | **PASS** | `chat_widgets_test.dart` (Approve/Deny disabled while resolving, truncated output download button) + `ApiEndpoints.fileContent` check. |
| **AC-12.9** | Memories, Routines & MCP Servers | **PASS** | `management_screens_test.dart` + L3 #07 (Memories `global` CRUD/search), #08 (Routines `dedicated` CRUD/pause/resume/run/runs), #09 (MCP `server` refresh `healthy` + 3 tools + `personal` SSRF block). |
| **AC-12.10** | Admin Panel & Route Guard | **PASS** *(minor `BUG-M3-02`)* | `management_screens_test.dart` (Users/Settings/Health tabs, mid-session `403` demotion) + `router_and_auth_guards_test.dart` + L3 #10 (`403` + `onAdminForbidden`). Note **`BUG-M3-02` (S3)** on retried `403` after `401` refresh. |
| **AC-12.11** | Android Mobile UX & LAN Networking | **PASS** *(static/widget)* | `desktop_ux_and_shortcuts_test.dart` (`<840dp`), `chat_widgets_test.dart` (drawer + pending share pre-fill), `MainActivity.kt` (`ACTION_SEND`/`ACTION_SEND_MULTIPLE`, API 33+ safe extras), L4 APK manifest/NSC cleartext verification. *(On-device check pending per §15.4 #18.)* |
| **AC-12.12** | Android Installable APK | **PASS** | L4 `make build-android-apk` produced valid signed 64.0 MB `app-release.apk` (debug-fallback v2 cert per §15.4 #16). |
| **AC-12.13** | Windows Desktop UX & Shortcuts | **PASS** *(widget/static)* | `desktop_ux_and_shortcuts_test.dart` (`>=840dp` NavigationRail + sidebar + chat + collapsible inspector, `Ctrl+N`, `Ctrl+K`, `Esc`, `Enter`/`Shift+Enter`). *(Live Windows run pending per §15.4 #18.)* |
| **AC-12.14** | Windows Installable Package via CI | **PASS** *(CI audit)* | L5 audit of `.github/workflows/clients.yml` + `pubspec.yaml` `msix_config:` verified against `msix-3.18.0` source. Actual GitHub Actions `windows-latest` artifact run pending user-approved push. |

---

## Bug Reports

### `BUG-M3-01` — `AuthController.bootstrap()` clears tokens on transient `/auth/refresh` failure
- **Severity:** **S2** (violates **AC-12.2** & architecture ruling **§15.4 #6**)
- **Owner:** Frontend Engineer
- **Location:** `clients/anybot_app/lib/core/auth/auth_state.dart:168-176` (interacting with `clients/anybot_app/lib/core/api/api_client.dart:115-119`)
- **Steps to Reproduce:**
  1. App launches with an expired `access_token` and a valid `refresh_token` persisted in `FlutterSecureStorage`.
  2. `AuthController.bootstrap()` calls `repo.getMe()`.
  3. `GET /api/v1/auth/me` returns `401`.
  4. `AuthInterceptor` invokes `POST /api/v1/auth/refresh`, which fails transiently with `500` (or network error / timeout).
  5. `AuthInterceptor` preserves tokens and calls `handler.next(err)`, where `err` is the **original `401` `DioException`**.
  6. `bootstrap()` catches `ApiException` where `e.isUnauthorized == true` and executes `await tokenStore.clearTokens();`.
- **Expected:** Stored tokens remain intact and the app surfaces the offline/reconnect state, clearing tokens **only** when `/auth/refresh` explicitly returns `401` or `403` (§15.4 #6).
- **Actual:** `tokenStore.clearTokens()` wipes both tokens and redirects to `/login` with `"Your session expired. Please sign in again."` even on a transient server/network error.
- **Evidence:** Proven in `test/qa_m3_edge_cases_test.dart` (`BUG-M3-01 probe`), where `dio.get(ApiEndpoints.authMe)` throws status `401` while `store.clearCount == 0` and `refreshToken == 'valid-refresh'` — directly causing line 169 (`if (e.isUnauthorized)`) to wipe tokens in `bootstrap()`.
- **Suggested Fix:** Tag `err.requestOptions.extra['_refreshTransientError'] = true` (or emit a distinct `ApiException` flag/code) inside `AuthInterceptor` when `result.outcome == _RefreshOutcome.transientError`, and check that flag in `bootstrap()` before clearing tokens.

---

### `BUG-M3-02` — Retried `403` on `/api/v1/admin/*` after `401` refresh does not trigger `onAdminForbidden`
- **Severity:** **S3** (edge case on **§15.4 #21**)
- **Owner:** Frontend Engineer
- **Location:** `clients/anybot_app/lib/core/api/api_client.dart:105-112`
- **Steps to Reproduce:**
  1. An Admin is demoted mid-session right as their `access_token` expires.
  2. Next request to `/api/v1/admin/users` gets `401`.
  3. `AuthInterceptor` refreshes tokens successfully and replays the request on `replayDio` (which has no interceptors).
  4. Backend returns `403` on the replayed request.
- **Expected:** `onAdminForbidden` fires, refreshing `/auth/me`, hiding the Admin nav item, showing the permission notice, and redirecting `/admin` -> `/chat`.
- **Actual:** `replayDio` bypasses `AuthInterceptor.onError`, so `onAdminForbidden` is never called.
- **Evidence:** Proven in `test/qa_m3_edge_cases_test.dart` (`BUG-M3-02 probe`): `thrownStatus == 403`, `adminForbiddenFired == false`.
- **Suggested Fix:** In the `on DioException catch (retryErr)` block at `api_client.dart:109`, check `retryErr.response?.statusCode == 403 && options.path.startsWith(ApiEndpoints.adminPrefix)` and invoke `onAdminForbidden?.call()`.

---

### `BUG-M3-03` — `BotsRepository.updateBot()` sends explicit `null`s for omitted optional fields
- **Severity:** **S3** (latent repository contract bug; not triggered by current `bots_screen.dart` edit dialog which sends all fields)
- **Owner:** Frontend Engineer
- **Location:** `clients/anybot_app/lib/features/bots/data/bots_repository.dart:78-85`
- **Steps to Reproduce:**
  1. Create a bot with `description`, `providerId`, and `modelId` set.
  2. Call `botsRepo.updateBot(botId, name: 'Renamed')`, omitting `description`, `providerId`, and `modelId`.
- **Expected:** Unspecified fields remain unchanged on the backend.
- **Actual:** Dart sends `'description': null`, `'provider_id': null`, `'model_id': null`; FastAPI interprets explicit `null` keys via `model_fields_set` and wipes all three fields.
- **Evidence:** Live L3 output from `test/qa_m3_live_api_test.dart` #04:
  `BOT_PATCH_CHECK: desc=null, provider=null, model=null`
- **Suggested Fix:** Omit unset fields (or add explicit `clearDescription` / `clearProvider` flags, matching `ChatRepository.updateConversation`).

---

## Non-Blocking Observations

- **`OBS-M3-01` (Windows branding polish):** `clients/anybot_app/windows/runner/main.cpp:29` creates the window with title `L"anybot_app"` instead of `L"AnyBot"`; `windows/runner/Runner.rc` uses `anybot_app` for `FileDescription`, `InternalName`, and `ProductName`; `pubspec.yaml` `description:` is still `"A new Flutter project."`.
- **`OBS-M3-02` (MSIX icon):** `msix_config:` in `pubspec.yaml` omits `logo_path`, so `dart run msix:create` will use `msix`'s default placeholder icon.
- **`OBS-M3-03` (CI reproducibility & checksums):** `.github/workflows/clients.yml` uses `channel: stable` without pinning a Flutter version (e.g. `3.50.4`) and does not generate/upload `.sha256` checksums alongside artifacts.
- **`OBS-M3-04` (Android signing):** Local release APK is signed with the debug fallback certificate (`CN=Android Debug`, v2 scheme), acceptable for M3 per §15.4 #16 until release keystore secrets are provided.
- **`OBS-M3-05` (Frontend PWA bundle warning):** `vite build` emits the existing >500 kB chunk warning (`index-*.js` 823.69 kB), unchanged from M1/M2.
- **`OBS-M3-06` (Runtime device/CI verification pending per §15.4 #18):** Without a physical Android device/KVM emulator or Windows host on this Linux box, verify on-device Share intents, Keystore/Credential Manager storage, and Windows MSIX install/launch after CI runs on a user-approved push.

---

## Environment Cleanup

- Temporary Docker Compose stack `anybot-qa-m3`, `/tmp/anybot-qa-m3.env`, and volume `anybot_qa_workspaces` were torn down cleanly.
- `docker ps -a` returned empty. Pre-existing unrelated volumes (`anybot-devops_pgdata`, `anybot-devops_uploads`, `anybot_workspaces`) were left untouched.
- Application source trees (`lib/`, `android/`, `windows/`, `backend/`, `frontend/`, `.github/`) and `/workspace/projects/anybot` were **not** modified.


---

## Re-Verification (M3-QA-1) — `main` @ `e4e85e7`

**Date:** December 26, 2026 (UTC-5)
**QA Branch:** `qa/m3-reverify` (worktree `/workspace/projects/anybot-qa`, branched from `main` @ `e4e85e7`)
**Fixes under test:** `2bbde77` (`frontend/m3-qa-fixes`, merged as `e4e85e7`) — `BUG-M3-01`, `BUG-M3-02`, `BUG-M3-03`, `OBS-M3-01`.
**Final Re-Verification Verdict:** **PASS** — all three defects and the branding observation are fixed and verified; no new defects found.

### Fix Verification

| Item | Severity | Verification | Status |
|---|---|---|---|
| **`BUG-M3-01`** | S2 | Code: `AuthInterceptor` tags the original `401` with `refreshTransientErrorKey` when `/auth/refresh` fails transiently; `ApiException.isTransientRefreshError` carries it; `AuthController.bootstrap()` routes that case to `AuthPhase.noServer` + offline banner with a "sign-in is saved" message and does **not** call `clearTokens()`. Tests (`m3_qa_fixes_test.dart`): refresh `500` keeps access+refresh tokens, `clearCount == 0`, phase `noServer`; refresh connection drop (network error) keeps tokens; refresh `401` and `403` still clear tokens and return to sign-in with session-expired message; `401` on `/auth/me` with no refresh token logs out cleanly; successful refresh restores session; interceptor tags transient failure and does not tag revoked. QA probe in `qa_m3_edge_cases_test.dart` passes. | **FIXED / VERIFIED** |
| **`BUG-M3-02`** | S3 | Code: the `replayDio.fetch` `DioException` handler now fires `onAdminForbidden` when the replayed response is `403` on an admin path (`_isAdminPath`, also handles absolute URLs). Tests: `401` -> refresh -> replayed `403` on `/api/v1/admin/users` fires `onAdminForbidden` exactly once; replayed `403` on a non-admin path (`/bots`) does not fire. QA probe in `qa_m3_edge_cases_test.dart` was flipped to expect `adminForbiddenFired == true` and passes. | **FIXED / VERIFIED** |
| **`BUG-M3-03`** | S3 | Code: `updateBot()` builds a partial PATCH body — omitted `description`/`provider_id`/`model_id` are not sent; new `clearDescription`/`clearProviderId`/`clearModelId` flags send explicit `null`. `bots_screen.dart` editor sets the clear flags when the description/model field is emptied or provider is unset. Unit tests assert rename-only sends `{'name': ...}` only, clear flags send nulls, provided values sent as-is. **Live (Postgres 16):** `qa_m3_live_api_test.dart` #04 now asserts strictly (previously only logged `BOT_PATCH_CHECK`): rename-only PATCH kept `description=Original description`, `provider_id`, `model_id=mock-gpt-4o` in both the response and a fresh `GET /api/v1/bots`; description-only update left provider/model intact; explicit clears of description, model, provider each nulled only that field and persisted (`BOT_CLEAR_CHECK: desc=null, provider=null, model=null`); fields restored afterwards for chat tests. | **FIXED / VERIFIED (live)** |
| **`OBS-M3-01`** | Obs | `windows/runner/main.cpp:30` window title `L"AnyBot"`; `Runner.rc` `FileDescription` and `ProductName` = `"AnyBot"` (`InternalName`/`OriginalFilename` remain `anybot_app`, which is the binary name — acceptable); `pubspec.yaml` `description:` = `"AnyBot — Native Android and Windows client for your private AnyBot server."`. Static inspection only (no Windows host). | **FIXED / VERIFIED (static)** |

### Re-Run Results

| Check | Result |
|---|---|
| `flutter pub get` | OK |
| `flutter analyze` | **No issues found** (0 issues) |
| `flutter test` (offline) | **61 passed, 0 failed, 10 skipped** — 49 previous + 12 new in `test/m3_qa_fixes_test.dart`; the 10 skipped are the L3 live tests (need `ANYBOT_LIVE_URL`). |
| L3 live API `test/qa_m3_live_api_test.dart` vs isolated stack `anybot-qa-m3-reverify` (`http://127.0.0.1:18080`, Postgres 16 + pgvector, Redis 7, mock LLM/web/MCP) | **10/10 passed** (~3s), including the strengthened #04 `BUG-M3-03` assertions. Backend/nginx logs: no tracebacks, exceptions, or 5xx; 4xx responses are the expected negative cases (revoked refresh `401`, unauth download `401`, MCP SSRF/private `422`, `must_change_password` `403`, non-admin admin `403`). |
| `make build-android-apk` | **Built** `build/app/outputs/flutter-apk/app-release.apk` — **64,033,160 bytes (64.0 MB)**, SHA-256 `90e3d9e62abefcf59f2b9ade9e05644bc0b85cb85ae0ceaad1a6464c77466245`. `apksigner verify`: Verifies (v2 scheme, debug fallback cert `CN=Android Debug`, per §15.4 #16 / `OBS-M3-04`). `aapt dump badging`: `com.anybot.anybot_app`, versionName `1.0.0`, minSdk 24, target/compileSdk 36, label `AnyBot`, ABIs `arm64-v8a`, `armeabi-v7a`, `x86_64`. Manifest: `allowBackup=false`, `usesCleartextTraffic=true`, `networkSecurityConfig` set, `ACTION_SEND` (text/plain, image/*, */*) and `ACTION_SEND_MULTIPLE` present. |

### Remaining Non-Blocking Observations

`OBS-M3-02` (MSIX default icon), `OBS-M3-03` (unpinned Flutter channel / no checksums in CI), `OBS-M3-04` (debug signing fallback), `OBS-M3-05` (PWA chunk warning), `OBS-M3-06` (on-device Android / Windows runtime checks pending per §15.4 #18) remain open and non-blocking.

### Re-Verification Cleanup

- Stack `anybot-qa-m3-reverify` torn down with `down -v --remove-orphans`; volume `anybot_qa_workspaces` and project networks removed; `/tmp/anybot-qa-m3-reverify.env` deleted; `docker ps -a` empty afterwards.
- No application source modified by QA; only `docs/qa-report-m3.md` and `clients/anybot_app/test/qa_m3_live_api_test.dart` changed. `/workspace/projects/anybot` untouched (still `main` @ `e4e85e7`, clean).
