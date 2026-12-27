# AnyBot — Product Requirements Document

**Project:** `anybot` (working title; renameable)  
**Target Deployment:** Self-hosted Linux server via Docker / Docker Compose  
**Clients:** Installable Progressive Web App (PWA) first (mobile + desktop responsive), followed by Native Android app, then Native Windows desktop app  
**Users:** Multi-user (Admin + Standard Users with strict data and workspace isolation)  
**LLM Backends:** Cloud APIs (OpenAI, Anthropic, xAI, OpenAI-compatible endpoints) + Local models (Ollama, vLLM, or any local OpenAI-compatible server)

---

## 1. Product Vision & Goals

Build a custom, self-hosted AI assistant platform inspired by Grok Bot that the owner deploys on their own private Linux server and connects to from mobile and desktop clients. Users can create multiple specialized bots, chat with streaming responses, upload files, persist long-term memory, run sandboxed server-side shell/code tools, search the web, schedule automated routines, and connect external MCP servers—all while keeping full ownership of their data and model providers.

---

## 2. Delivery Milestones & Priorities

To deliver a working, testable product early while covering every requested feature:

- **Milestone 1 (P0 — Core Platform & PWA MVP)** *(Completed — `v0.1.0-m1`)*: Multi-user auth, LLM provider management (cloud + local), custom bots/agents, streaming chat, file uploads, Docker deployment, and installable PWA.
- **Milestone 2 (P0 — Agentic Capabilities)** *(Completed — `v0.2.0-m2`)*: Persistent memory, sandboxed server-side tool/shell execution, web search & fetch, scheduled routines, and MCP integrations.
- **Milestone 3 (P1 — Native Clients)** *(Completed — `v0.3.0-m3`)*: Native Android client first, then native Windows desktop client, with full M1+M2 feature parity against the self-hosted `/api/v1` backend.
- **Milestone 4 (P1 — Multi-Bot Collaboration)** *(Completed — `v0.4.0-m4`)*: Direct bot-to-bot messaging/delegation tools and multi-bot group chat rooms within a user's workspace, across backend, PWA, and Flutter native clients.
- **Milestone 5 (P1 — Default Bot, Teams & Workflows)** *(In Progress)*: A single default bot per user that oversees and manages all other bots, is the only bot that can create bots, creates groups and workflows, and designates team leaders; each group's leader receives user requests and gives the answer.
- **Backlog (P2 — Future Enhancements):** Voice input/output & live voice calls, push notifications via WebPush/FCM, usage/cost dashboards.

---

## 3. User Roles

| Role | Capabilities |
| :--- | :--- |
| **Admin** | First registered user (or seeded via env). Manages users (create/invite/disable), configures server-wide default LLM providers, views system health, and sets sandbox/resource limits. |
| **User** | Manages own profile, personal LLM API keys (optional override), custom bots, conversations, memories, uploaded files, routines, and MCP connections. Cannot access any other user's data, files, or sandbox. |

---

## 4. Functional Requirements & Testable Acceptance Criteria

### 4.1 Authentication & Multi-User Isolation (Milestone 1 — P0)

**User Stories:**
- As an Admin, I want to register the initial admin account and create or invite other users so multiple people can safely share one private server.
- As a User, I want to sign in from any device (PWA, Android, Windows) using my server URL and credentials, with my data isolated from other users.

**Acceptance Criteria:**
- [ ] **AC-1.1:** On first launch with zero users, the server allows creating the first Admin account (or seeds one from environment variables).
- [ ] **AC-1.2:** Users can sign in with email/username + password and receive authenticated session tokens (access + refresh tokens) usable by both browser/PWA and native clients.
- [ ] **AC-1.3:** Passwords are stored hashed (Argon2id or bcrypt); plaintext passwords are never logged or returned.
- [ ] **AC-1.4:** Admin can create, disable, or reset passwords for standard user accounts; open public self-registration is disabled by default (configurable by Admin).
- [ ] **AC-1.5:** Every API endpoint enforces authorization: User A attempting to read, modify, or delete User B's bots, chats, files, memories, routines, or MCP configs receives `403` or `404`.

---

### 4.2 LLM Provider & Model Configuration (Milestone 1 — P0)

**User Stories:**
- As a User/Admin, I want to configure both cloud LLM APIs and local model servers (e.g., Ollama on the same server or LAN) and pick which model each bot uses.

**Acceptance Criteria:**
- [ ] **AC-2.1:** Supports configuring multiple providers of type: `openai`, `anthropic`, `xai`, `ollama`, and generic `openai-compatible` (custom base URL + optional API key).
- [ ] **AC-2.2:** Provider API keys are encrypted at rest in the database and masked in API responses (e.g., `sk-...1234`).
- [ ] **AC-2.3:** A "Test Connection" action verifies connectivity and returns available models (or a clear error message if unreachable/unauthorized).
- [ ] **AC-2.4:** Users can switch a bot's model or override the model per conversation without losing chat history.

---

### 4.3 Custom Bots / Agents (Milestone 1 — P0)

**User Stories:**
- As a User, I want to create multiple custom bots with distinct personas, system prompts, models, and enabled tools (e.g., Coding Assistant, Research Bot, Daily Planner).

**Acceptance Criteria:**
- [ ] **AC-3.1:** Users can create, edit, duplicate, and delete custom bots with: `name`, `description`, `avatar/icon`, `system_prompt`, `provider_id`, `model_id`, `temperature`, and `enabled_tools` (toggles for memory, shell/sandbox, web search, MCP servers).
- [ ] **AC-3.2:** A default general-purpose bot is created automatically for every new user so they can chat immediately after sign-in.
- [ ] **AC-3.3:** Deleting a bot prompts for confirmation and removes or archives its associated conversations according to the user's choice.

---

### 4.4 Real-Time Chat & Conversations (Milestone 1 — P0)

**User Stories:**
- As a User, I want to have multi-turn conversations with any of my bots with live token streaming, Markdown/code formatting, and tool-call visibility.

**Acceptance Criteria:**
- [ ] **AC-4.1:** Users can create, rename, search, and delete conversations under any bot.
- [ ] **AC-4.2:** Assistant replies stream token-by-token (SSE or WebSocket) with a "Stop generating" control that cleanly cancels the in-flight request.
- [ ] **AC-4.3:** Messages render Markdown including headings, lists, tables, inline code, and syntax-highlighted fenced code blocks with a one-click copy button.
- [ ] **AC-4.4:** When a bot invokes tools (web search, shell, memory, MCP), the UI displays collapsible tool-call cards showing tool name, arguments, status (running/done/error), and output.
- [ ] **AC-4.5:** Conversation history persists in the database and syncs across all devices signed into the same account.

---

### 4.5 File Uploads & Attachments (Milestone 1 — P0)

**User Stories:**
- As a User, I want to upload documents, code files, and images into a chat or a bot's workspace so the bot can read, analyze, or process them.

**Acceptance Criteria:**
- [ ] **AC-5.1:** Users can attach files to chat messages (images: PNG/JPG/WEBP; documents: PDF, TXT, MD, CSV, JSON, code files) up to a configurable max size (default 25 MB).
- [ ] **AC-5.2:** Image attachments are sent to vision-capable models; text/PDF/CSV files have their content extracted or mounted into the bot's workspace so the model can inspect them.
- [ ] **AC-5.3:** Files generated by tools on the server can be returned as downloadable links/attachments in chat.
- [ ] **AC-5.4:** Uploaded files are stored in user-isolated directories and served only to the owning user.

---

### 4.6 Installable Progressive Web App (PWA) (Milestone 1 — P0)

**User Stories:**
- As a User, I want to install the web app on my Android phone and Windows PC right away so it feels like a native app while native clients are built next.

**Acceptance Criteria:**
- [ ] **AC-6.1:** Includes a valid Web App Manifest (`manifest.webmanifest`), app icons, and Service Worker passing standard PWA installability checks in Chrome/Edge on Android and Windows.
- [ ] **AC-6.2:** Responsive layout: mobile view uses a clean drawer/navigation pattern suitable for one-handed phone use; desktop view uses a multi-pane sidebar + chat + optional inspector layout.
- [ ] **AC-6.3:** Supports light and dark themes (defaulting to system preference with manual toggle).
- [ ] **AC-6.4:** Gracefully handles temporary network drops (shows connection banner and reloads missed messages on reconnect).

---

### 4.7 Persistent Memory (Milestone 2 — P0)

**User Stories:**
- As a User, I want my bots to remember durable facts about me, my preferences, and ongoing projects across conversations, and I want full visibility and control to edit or delete memories.

**Acceptance Criteria:**
- [ ] **AC-7.1:** Supports two memory scopes: **User-global memory** (shared across all of the user's bots) and **Bot-specific memory** (scoped to one bot).
- [ ] **AC-7.2:** Bots have built-in tools (`memory_save`, `memory_search`, `memory_delete`) to store and recall facts during conversations.
- [ ] **AC-7.3:** Relevant memories are automatically injected into the bot's system context at the start of a turn (bounded by a configurable token/item budget).
- [ ] **AC-7.4:** Users have a Memory management view in the UI to browse, search, manually add, edit, and delete any stored memory.

---

### 4.8 Sandboxed Server-Side Tool & Shell Execution (Milestone 2 — P0)

**User Stories:**
- As a User, I want my bots to run shell commands, Python/Node scripts, and file operations in an isolated workspace on my private server, with safety controls so nothing destructive runs unexpectedly.

**Acceptance Criteria:**
- [ ] **AC-8.1:** Each user (or bot) has an isolated persistent workspace directory mounted into a sandboxed execution environment (non-root container/runner with CPU, memory, and execution timeout limits).
- [ ] **AC-8.2:** Bots with shell/files enabled can run commands (`shell_exec`), read files (`file_read`), write files (`file_write`), and list directories (`file_list`) inside their workspace.
- [ ] **AC-8.3:** Supports configurable execution policy per bot: **Auto-approve safe reads / ask for shell**, **Approve every command**, or **Auto-approve all** (user opt-in).
- [ ] **AC-8.4:** When approval is required, the chat pauses the tool call and presents an Approve / Deny card to the user; denying returns a structured denial to the model without executing the command.
- [ ] **AC-8.5:** Command stdout, stderr, exit code, and execution duration are captured and displayed (truncated safely if huge, with full output saved to a file).

---

### 4.9 Web Search & URL Fetch (Milestone 2 — P0)

**User Stories:**
- As a User, I want my bots to search the web and read web pages for up-to-date information.

**Acceptance Criteria:**
- [ ] **AC-9.1:** Provides `web_search` tool supporting pluggable search backends (e.g., self-hosted SearXNG included as an optional Docker service, plus Brave/Tavily/Serper API options).
- [ ] **AC-9.2:** Provides `web_fetch` tool that fetches a public URL, strips boilerplate to clean Markdown/text, and enforces SSRF protection (blocks private/loopback/link-local IPs such as `127.0.0.1`, `169.254.169.254`, `10.0.0.0/8`, `192.168.0.0/16`).
- [ ] **AC-9.3:** Tool results include source URLs and titles so the bot can cite links in its response.

---

### 4.10 Scheduled Routines (Milestone 2 — P0)

**User Stories:**
- As a User, I want to schedule recurring or one-off prompts (e.g., daily morning briefing, hourly monitor) that run automatically on the server even when my phone/PC is offline.

**Acceptance Criteria:**
- [ ] **AC-10.1:** Users can create, edit, pause/resume, trigger manually ("Run now"), and delete routines via UI or by asking a bot.
- [ ] **AC-10.2:** Each routine specifies: target bot, prompt, schedule (5-field cron expression in the user's configured timezone or interval), and delivery target (existing or dedicated conversation thread).
- [ ] **AC-10.3:** Scheduler executes routines reliably in the background, persists run history (start time, duration, status: success/failed, output summary/link), and prevents overlapping runs of the same routine.
- [ ] **AC-10.4:** Routines survive server restarts (persisted in database).

---

### 4.11 MCP (Model Context Protocol) Integrations (Milestone 2 — P0)

**User Stories:**
- As a User, I want to connect external MCP servers (HTTP/SSE or stdio) to extend my bots with custom tools and integrations.

**Acceptance Criteria:**
- [ ] **AC-11.1:** Users (and Admins for shared servers) can register MCP servers with transport type (`streamable-http` / `sse`, and Admin-gated `stdio`), URL/command, and encrypted auth headers/env vars.
- [ ] **AC-11.2:** Platform discovers available tools from each connected MCP server, caches their schemas, and lets users enable/disable specific MCP servers per bot.
- [ ] **AC-11.3:** Bots can invoke discovered MCP tools during chat and routine runs, with tool outputs returned cleanly to the model and visible in tool-call cards.
- [ ] **AC-11.4:** Connection failures or timeouts on one MCP server are isolated and reported cleanly without crashing the chat or other tools.

---

### 4.12 Native Clients — Android First, Then Windows (Milestone 3 — P1)

**User Stories:**
- As a User, I want a native Android app (delivered first) and a native Windows desktop app (delivered second) that connect to my self-hosted AnyBot server URL (HTTPS or local LAN/Tailscale HTTP) with full M1+M2 feature parity.
- As a User, I want my credentials stored in platform secure storage, sessions refreshed automatically, and native UX polish (mobile ergonomics & share/file picking on Android; multi-pane layout & keyboard shortcuts on Windows).

#### 4.12.1 Server Connection, Auth & Session Lifecycle
- [ ] **AC-12.1 (Custom Server URL & Health Probe):** Setup and sign-in screens accept any custom server URL (HTTPS or local LAN/Tailscale HTTP such as `http://192.168.x.x:8080`, normalizing trailing slashes), probe `GET /api/v1/health` before sign-in, display clear reachability/error feedback (unreachable host, invalid URL, TLS/protocol mismatch), and persist the last-used server URL.
- [ ] **AC-12.2 (Secure Token Storage & JSON-Body Refresh Rotation):** Access and refresh tokens are stored exclusively in OS secure storage (Android Keystore / Windows Credential Manager), never in plaintext storage or logs. When an access token expires (`401`), the client transparently refreshes via JSON-body `POST /api/v1/auth/refresh`, persists the rotated refresh token, and retries the failed request once; if refresh fails or is revoked, local tokens are cleared and the user is returned cleanly to sign-in.
- [ ] **AC-12.3 (Auth Flows, Forced Password Change & Server Switching):** Supports email/username + password login, first-time Admin bootstrap when zero users exist, self-registration when enabled on the server, forced password change when `must_change_password` is `true` (blocking app access until updated), and explicit Logout / Switch Server actions that revoke/clear stored tokens and cached user state without leaking data between accounts or servers.

#### 4.12.2 Feature Parity with M1+M2 PWA
- [ ] **AC-12.4 (Streaming Chat, Stop, Re-Attach & Reconnect):** Real-time SSE token streaming for chat responses with a working **Stop** button to cancel generation, automatic re-attach to an active run when reopening or foregrounding a conversation, and a visible reconnect/offline banner when connectivity drops or recovers.
- [ ] **AC-12.5 (Rich Message Rendering & Per-Chat Model Override):** Messages render Markdown (headings, lists, tables, links, inline and fenced code blocks with syntax highlighting and one-tap **Copy**) and allow overriding the LLM provider/model per chat while defaulting to the selected bot's configured model.
- [ ] **AC-12.6 (Bots & LLM Providers CRUD):** Full create, read, update, and delete flows for Custom Bots (name, system prompt, default provider/model, enabled tools, memory, and MCP servers) and LLM Providers (cloud + local endpoints, encrypted API keys never echoed back, and a working **Test Connection** button with clear pass/fail feedback).
- [ ] **AC-12.7 (Files & Vision Attachments):** Users can upload files and images into conversations (device file picker/gallery on Android; file picker/drag-and-drop on Windows), preview attached images sent to vision-capable models, and download uploaded or assistant-generated files to the device.
- [ ] **AC-12.8 (Live Tool-Call Cards, Approvals & Truncated Output):** Chat displays live expandable tool-call cards (tool name, arguments, running/completed/failed status), inline **Approve / Deny** controls for gated sandbox commands (handling timeouts/rejections cleanly), and a download/full-output action whenever tool output is truncated.
- [ ] **AC-12.9 (Memories, Routines & MCP Servers):** Full management UI matching the PWA for Persistent Memories (list, search, create, edit, delete across User-global and Bot-specific scopes), Scheduled Routines (create, edit, cron/timezone, pause/resume, manual **Run now**, delete, and run history viewer), and MCP Servers (create/edit/delete `streamable-http`/`sse` and Admin-gated `stdio`, view discovered tools, and toggle per bot).
- [ ] **AC-12.10 (Admin Panel):** When signed in as an Admin, provides the Admin panel to list/create/disable users, reset passwords (setting `must_change_password`), manage server-wide default providers, toggle self-registration, and view server health; hidden and inaccessible for standard Users.

#### 4.12.3 Platform-Specific UX & Packaging (Android First, Then Windows)
- [ ] **AC-12.11 (Android Mobile UX & LAN Networking):** Adaptive mobile layout (navigation drawer, bottom sheets, touch-friendly targets, keyboard-safe composer, portrait/landscape support), native file/photo picker and Android Share target support to send text/files into a chat, and explicit Android network-security cleartext HTTP support for local LAN/Tailscale URLs (e.g., `http://192.168.x.x:8080`) alongside HTTPS.
- [ ] **AC-12.12 (Android Installable APK):** Automated reproducible build produces an installable Android APK artifact with documented build/install steps and passing unit/widget tests.
- [ ] **AC-12.13 (Windows Desktop UX & Shortcuts):** Responsive multi-pane desktop layout (sidebar + chat pane + collapsible details/drawer), native file picker and drag-and-drop upload, and desktop keyboard shortcuts (`Ctrl+N` new chat, `Ctrl+K` quick switch/search, `Enter` send / `Shift+Enter` newline, `Esc` stop/dismiss).
- [ ] **AC-12.14 (Windows Installable Package via CI):** Automated CI build (GitHub Actions Windows runner) produces an installable Windows desktop package (EXE installer and/or MSIX) with documented build/install steps and passing unit/widget tests.

---

### 4.13 Multi-Bot Collaboration — Direct Messaging & Group Rooms (Milestone 4 — P1)

**User Stories:**
- As a User, I want my custom bots to message and delegate tasks to each other (1:1 bot-to-bot handoffs) so specialized bots can collaborate on complex work without manual copy-pasting.
- As a User, I want multi-bot group chat rooms where I can add two or more of my bots to a shared thread, `@mention` specific bots or let them coordinate by role, and watch each bot stream its reply and tool calls clearly.
- As a User, I want full multi-bot collaboration support in both the PWA and the Flutter native clients (Android and Windows) while keeping strict per-user isolation and loop/approval safety guardrails.

#### 4.13.1 Direct 1:1 Bot-to-Bot Messaging & Delegation
- [ ] **AC-13.1 (Per-Bot Opt-In, Allowlist & Strict Tenant Isolation):** Each bot supports a collaboration toggle (enabling bot-to-bot delegation) and an optional target-bot allowlist (empty = any other bot owned by the same user; non-empty = restricted to listed bot IDs). Server-side authorization enforces strict tenant isolation: a bot cannot list, message, or delegate to any bot owned by another user (`403`/`404` or permission error), and cannot delegate to itself.
- [ ] **AC-13.2 (Structured Delegation Tool — Sync & Async Handoff):** Enabled bots expose a built-in `delegate_to_bot` (or `message_bot`) tool accepting `target_bot` (bot ID or unique name), `task`/`message`, optional `context`, and optional `mode` (`sync` default, running the target bot and returning its final reply as the tool output; `async`, queuing/delivering the handoff to the target bot's conversation/inbox and returning a handoff/run reference ID).
- [ ] **AC-13.3 (Depth, Cycle & Timeout Guardrails):** Server enforces configurable guardrails on delegation chains: maximum delegation depth (default `3`, configurable via env/config), cycle detection blocking loops (e.g., `A -> B -> A`), and per-delegation timeout (default `120s`). Exceeding depth, forming a cycle, timing out, or hitting a target-bot failure returns a clean structured error to the calling bot without crashing the parent run.
- [ ] **AC-13.4 (Delegation Visibility & Audit Trail):** Every bot-to-bot delegation is persisted in the database (caller bot, target bot, parent conversation/run, depth, task/context, mode, status, response/error, duration, timestamps) and rendered in the parent chat as an expandable tool-call / delegation card showing target bot name, live status (`running`/`completed`/`failed`/`timed_out`), input task, and returned output.
- [ ] **AC-13.5 (Tool & Approval Policy During Delegation):** A delegated bot runs with its own system prompt, model/provider, memories, tools, and MCP servers, while never bypassing user approval gates: if a delegated bot invokes an approval-gated tool, either the approval request surfaces in the parent chat (pausing the delegated run until Approve/Deny/timeout) or the policy explicitly denies gated tools during delegation with a clear approval-required error returned to the bot.

#### 4.13.2 Multi-Bot Group Chat Rooms
- [ ] **AC-13.6 (Room CRUD & Participant Management):** Users can create, edit (title, optional room instructions, routing mode, max bot turns), and delete multi-bot group rooms containing `2+` bots owned by that user. Users can add or remove bot participants at any time while preserving existing message history. Strict tenant isolation blocks viewing, modifying, or adding another user's bots or rooms (`403`/`404`).
- [ ] **AC-13.7 (Turn Routing & `@BotName` Mentions):** Group rooms support explicit `@BotName` mentions and configurable default routing when no bot is mentioned:
  - **Mention-targeted:** When a user message contains one or more valid `@BotName` mentions, only the mentioned participant bot(s) respond (in mention order).
  - **Default unmentioned routing:** Configurable per room as either `round_robin` / `all` (all participants take sequential turns) or `coordinator` (a designated lead bot responds first and may `@mention` or delegate to other room participants).
- [ ] **AC-13.8 (Loop Prevention, Turn Caps & Stop Control):** Server enforces a hard cap on consecutive bot turns per user message (configurable per room, default `5`, hard ceiling `10`) to prevent infinite bot-to-bot loops. Clicking/tapping **Stop** immediately cancels the active bot stream and halts any remaining queued bot turns for that user message.
- [ ] **AC-13.9 (Per-Bot Attributed Streaming & SSE Events):** Room SSE streams carry explicit speaker attribution (`bot_id`, `bot_name`, turn metadata) so clients render each bot's reply as a distinct, attributed message bubble (bot name/avatar/badge) persisted with `sender_bot_id` in message history, with run re-attach and reconnect handling matching 1:1 chats.
- [ ] **AC-13.10 (Files, Vision & Tool-Call/Approval Cards in Rooms):** Users can upload/download files and images in group rooms (shared with participating bots, including vision inputs for vision-capable models), and participating bots can invoke their enabled tools with bot-attributed live tool-call cards and Approve/Deny controls inline in the room timeline.

#### 4.13.3 Client Parity & Regression Safety
- [ ] **AC-13.11 (PWA Group Rooms & Delegation UI):** The web PWA (`frontend/`) supports room CRUD and participant/routing settings, `@` mention autocomplete in the room composer, bot-attributed streaming messages, inline Stop and tool-approval cards, delegation cards in 1:1 and room chats, and bot-collaboration settings in the Bot editor.
- [ ] **AC-13.12 (Flutter Native Client Parity — Android & Windows):** The Flutter app (`clients/anybot_app/`) provides full Milestone 4 parity on both Android (adaptive mobile layout) and Windows (multi-pane desktop layout + keyboard shortcuts): room CRUD, participant/routing configuration, `@` mention picker, bot-attributed streaming & re-attach, Stop control, files/tool approvals in rooms, delegation cards, and bot-collaboration settings.
- [ ] **AC-13.13 (M1–M3 Regression Safety):** Existing 1:1 chats, single-bot routines, memories, files, MCP servers, and M1–M3 API/client behaviors remain backward-compatible with zero regressions across backend, PWA, and Flutter automated test suites.

---

### 4.14 Default Bot, Teams & Workflows (Milestone 5 — P1)

**User Stories:**
- As a User, I want one default bot that knows about and manages all my other bots, so I can organize my assistants by talking to it.
- As a User, I want to ask the default bot to create a new bot, form a group, add bots to it, and name that group's leader.
- As a User, I want the default bot to define a workflow that sets how a team works and in what order its members act.
- As a User, when I write in a group, I want that group's leader to take my request, run the team, and give me the answer.

#### 4.14.1 Default Bot
- [ ] **AC-14.1 (Exactly One Default Bot):** Every user has exactly one default bot (`is_default = true`), created with the account. The migration restores one for any existing user who no longer has one. The default bot cannot be deleted through the API or UI, duplicating it produces an ordinary bot, and no bot can grant or transfer the default role.
- [ ] **AC-14.2 (Oversight of Other Bots):** The default bot can list and inspect every bot owned by the same user: configuration (name, description, system prompt, provider/model, enabled tools, execution policy), bot-specific memories, recent conversation history, routines, delegation history, and group memberships. It can also list and inspect all of that user's groups and workflows. Provider API keys and MCP secrets are never exposed.
- [ ] **AC-14.3 (Management of Other Bots):** The default bot can update another bot's name, description, system prompt, provider/model, temperature, enabled tools, and execution policy, and can delete another bot. Deleting a bot always requires the user's explicit Approve/Deny confirmation.
- [ ] **AC-14.4 (Exclusive Bot Creation):** Only the default bot has a `create_bot` tool. It creates a new bot under the same user with a name, description, system prompt, optional provider/model (defaulting to the default bot's provider and model), and enabled tools, and returns the new bot's ID and name. Creation is limited to a configurable maximum per user message (default `5`) and a configurable cap on bots created by the default bot per user (default `50`); exceeding either returns a clear error. The user can still create bots manually in the UI.
- [ ] **AC-14.5 (Privilege Enforcement):** All default-bot management tools (AC-14.2–AC-14.4, AC-14.6, AC-14.8) are available only to the default bot and are enforced server-side; no other bot can be given them through settings, the API, or tool arguments. They act only on the same user's data. They run only in an interactive chat the user started, and are unavailable during routines and delegated runs.
- [ ] **AC-14.6 (Group Creation, Membership & Leader Assignment):** The default bot can create a group (room) with a title, instructions, and members; edit its title and instructions; add or remove members; and designate or change the group's leader. The leader must be a member of that group. A group may contain the default bot itself, which may also be its leader.
- [ ] **AC-14.7 (Approval & Audit for Management Actions):** Creating or updating a bot, creating a group, changing membership or leader, and creating or changing a workflow follow the default bot's execution policy: with `safe_reads_auto` they run when the user asks in chat, and with `approve_every` each one waits for Approve/Deny. Deleting a bot or a workflow, and granting shell access or `auto_all` to another bot, always require approval regardless of policy. Every management action is shown in the chat as a tool-call card and persisted in an audit log (action, target, before/after summary, timestamp).

#### 4.14.2 Workflows
- [ ] **AC-14.8 (Workflow Definition):** The default bot can create, view, edit, and delete workflows for a group. A workflow has a name, a description of when to use it, overall working rules (how the team collaborates), and an ordered list of steps. Each step names one or more member bots, the instructions for that step, and whether its members work in sequence or in parallel. A group can have several workflows, one of which may be marked as its default.
- [ ] **AC-14.9 (Workflow Execution):** When a request matches a workflow, or the group has a default workflow, the leader runs the steps in the defined order. Each step receives the user's request and the outputs of earlier steps. The leader may choose a different workflow of that group, or none, when the request calls for it. Steps that reference a removed bot are skipped with a visible notice.
- [ ] **AC-14.10 (Workflow Limits & Stop):** Workflow runs have their own configurable step budget (default `20` member turns per user message) separate from the M4 room turn cap. Stop cancels the running step and all remaining steps. A failed step is reported to the leader, which decides whether to continue or report the failure.

#### 4.14.3 Team Leader
- [ ] **AC-14.11 (One Leader per Group):** Every group has exactly one leader, chosen from its members. New groups use leader routing by default. Existing groups are migrated to leader routing, using their coordinator or, if none, their first member. If the leader is removed or deleted, the next remaining member becomes leader.
- [ ] **AC-14.12 (Leader Receives Requests and Answers):** Every user message in a group goes to the leader. The leader decides how to handle it, assigns work to members through a workflow or delegation, and writes the final answer to the user. Members do not reply to the user on their own. If the user `@mentions` a member, the leader still receives the message and is instructed to involve that member.
- [ ] **AC-14.13 (Visible Team Work):** Members' contributions appear in the group timeline attributed to each member and to their workflow step, and the leader's final answer is clearly marked as the answer. Tool approvals requested by members still surface to the user in the group.

#### 4.14.4 Client Parity & Regression Safety
- [ ] **AC-14.14 (PWA and Flutter Parity):** Both the PWA and the Flutter client (Android and Windows) identify the default bot, hide its delete action, show the leader of each group and let the user change it, list, view, edit, and delete workflows, render workflow step progress and management-action cards, and refresh the bot and group lists after the default bot changes them.
- [ ] **AC-14.15 (Regression Safety):** Existing 1:1 chats, delegation, routines, memories, files, and MCP behavior keep working. M4 room tests that assume round-robin or mention-only routing are updated to the leader-routing behavior defined here.

---

## 5. Non-Functional Requirements

- **Self-Hosted Docker Deployment:** Full stack starts with `docker compose up -d` on a standard Linux server (x86_64/arm64), configured via `.env` with a documented `.env.example`.
- **Reverse Proxy & TLS Ready:** Cleanly runs behind Nginx/Caddy/Traefik or Tailscale with proper WebSocket/SSE streaming support (no buffering issues).
- **Security:**
  - All secrets (LLM API keys, MCP tokens) encrypted at rest with a server master key from env.
  - SSRF protection on web fetch and webhook/MCP URLs where appropriate.
  - Strict tenant/user isolation across DB queries, file storage, and sandbox workspaces.
  - Rate limiting on auth endpoints.
- **API-First Design:** Clean, versioned REST + SSE/WebSocket API (`/api/v1/...`) documented with OpenAPI so the PWA, Android client, and Windows client all consume the exact same backend contract.
- **Reliability & Backups:** Persistent Docker volumes for database, uploaded files, and user workspaces; `/api/v1/health` endpoint for container health checks.

---

## 6. Out of Scope for Initial Releases (Backlog)

- Live voice calls / real-time audio streaming
- Push notifications (WebPush / FCM)
- Usage and token/cost analytics dashboards
- Built-in billing/subscription system
- Public SaaS multi-tenant signup portal
