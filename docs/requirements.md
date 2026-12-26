# Agent Hub — Product Requirements Document

**Project:** `agent-hub` (working title; renameable)  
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

- **Milestone 1 (P0 — Core Platform & PWA MVP):** Multi-user auth, LLM provider management (cloud + local), custom bots/agents, streaming chat, file uploads, Docker deployment, and installable PWA.
- **Milestone 2 (P0 — Agentic Capabilities):** Persistent memory, sandboxed server-side tool/shell execution, web search & fetch, scheduled routines, and MCP integrations.
- **Milestone 3 (P1 — Native Clients):** Native Android client connecting to the self-hosted server, followed by native Windows desktop client.
- **Backlog (P2 — Future Enhancements):** Multi-bot group rooms, voice input/output, push notifications via WebPush/FCM, usage/cost dashboards.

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
- As a User, I want a native Android app (first) and a native Windows desktop app (second) that connect to my self-hosted server URL with the same full feature set as the PWA.

**Acceptance Criteria:**
- [ ] **AC-12.1:** Both clients allow configuring a custom server URL (HTTPS or local LAN/Tailscale URL) on the sign-in screen and store auth tokens securely (Android Keystore / Windows Credential Manager).
- [ ] **AC-12.2:** Feature parity with PWA for chat streaming, bot switching, file upload/download, tool approvals, memory management, and routine management.
- [ ] **AC-12.3:** Android client builds as a signed/installable APK; Windows client builds as an installable desktop package (MSIX/EXE).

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
- Multi-bot group chat rooms with agent-to-agent autonomous messaging
- Built-in billing/subscription system
- Public SaaS multi-tenant signup portal
