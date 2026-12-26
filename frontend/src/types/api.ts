// TypeScript types matching docs/architecture.md (§4, §6, §7, §13)

export type UserRole = 'admin' | 'user'

export interface User {
  id: string
  email: string
  username: string
  role: UserRole
  is_active: boolean
  must_change_password: boolean
  timezone: string
  created_at: string
  updated_at: string
  last_login_at: string | null
}

export interface SetupStatus {
  needs_setup: boolean
  allow_registration: boolean
}

export interface AuthTokenResponse {
  access_token: string
  refresh_token?: string | null
  token_type: string
  expires_in: number
  user: User
}

export type WebSearchBackend = 'none' | 'searxng' | 'brave' | 'tavily' | 'serper'

export interface AdminSettings {
  allow_registration: boolean
  max_upload_bytes: number
  allow_user_local_providers?: boolean
  default_provider_id: string | null
  default_model_id: string | null
  web_search_backend?: WebSearchBackend
  web_search_base_url?: string | null
  web_search_api_key?: string | null
  web_search_api_key_hint?: string | null
  sandbox_cpu_limit?: number | null
  sandbox_memory_mb?: number | null
  sandbox_timeout_seconds?: number | null
  memory_injection_budget?: number | null
  [key: string]: unknown
}

export interface SystemHealth {
  status: string
  db?: string
  redis?: string
  version?: string
  users_count?: number
  conversations_count?: number
  messages_count?: number
  providers_count?: number
  bots_count?: number
  files_count?: number
  [key: string]: unknown
}

export type ProviderType = 'openai' | 'anthropic' | 'xai' | 'ollama' | 'openai-compatible'
export type ProviderScope = 'server' | 'personal'

export interface LLMProvider {
  id: string
  owner_user_id: string | null
  name: string
  type: ProviderType
  base_url: string | null
  api_key_hint: string | null
  has_api_key?: boolean
  extra_config: Record<string, unknown>
  is_enabled: boolean
  created_at: string
  updated_at: string
}

export interface ProviderCreateInput {
  name: string
  type: ProviderType
  base_url?: string | null
  api_key?: string | null
  scope?: ProviderScope
  extra_config?: Record<string, unknown>
  is_enabled?: boolean
}

export interface ProviderUpdateInput {
  name?: string
  type?: ProviderType
  base_url?: string | null
  api_key?: string | null
  extra_config?: Record<string, unknown>
  is_enabled?: boolean
}

export interface ModelInfo {
  id: string
  name?: string
  supports_vision?: boolean
}

export interface ProviderTestResult {
  ok: boolean
  models?: ModelInfo[]
  latency_ms?: number
  error?: string
}

export interface EnabledTools {
  memory: boolean
  shell: boolean
  web_search: boolean
  mcp_server_ids: string[]
}

export type ExecutionPolicy = 'safe_reads_auto' | 'approve_every' | 'auto_all'

export interface Bot {
  id: string
  user_id: string
  name: string
  description: string | null
  avatar_icon: string | null
  system_prompt: string
  provider_id: string | null
  model_id: string | null
  temperature: number
  enabled_tools: EnabledTools
  execution_policy: ExecutionPolicy
  is_default: boolean
  created_at: string
  updated_at: string
}

export interface BotCreateInput {
  name: string
  description?: string | null
  avatar_icon?: string | null
  system_prompt?: string
  provider_id?: string | null
  model_id?: string | null
  temperature?: number
  enabled_tools?: Partial<EnabledTools>
  execution_policy?: ExecutionPolicy
}

export type BotUpdateInput = Partial<BotCreateInput>

export interface Conversation {
  id: string
  user_id: string
  bot_id: string | null
  title: string
  provider_id_override: string | null
  model_id_override: string | null
  is_archived: boolean
  kind: string
  last_message_at: string | null
  created_at: string
  updated_at: string
}

export interface ConversationCreateInput {
  bot_id: string
  title?: string
}

export interface ConversationUpdateInput {
  title?: string
  is_archived?: boolean
  provider_id_override?: string | null
  model_id_override?: string | null
}

export type MessageRole = 'user' | 'assistant' | 'system' | 'tool'
export type MessageStatus =
  | 'pending'
  | 'streaming'
  | 'complete'
  | 'stopped'
  | 'error'
  | 'awaiting_approval'

export type ToolCallStatus =
  | 'running'
  | 'done'
  | 'error'
  | 'awaiting_approval'
  | 'pending'
  | 'approved'
  | 'denied'
  | 'expired'

export interface ToolCallItem {
  id: string
  name: string
  arguments: Record<string, unknown> | string | null
  status: ToolCallStatus
  output?: unknown
  error?: string | null
  truncated?: boolean
  output_file_id?: string | null
  approval_id?: string | null
  expires_at?: string | null
  duration_ms?: number | null
  started_at?: string | null
  finished_at?: string | null
}

export interface MessageUsage {
  prompt_tokens?: number
  completion_tokens?: number
  total_tokens?: number
}

export interface Message {
  id: string
  conversation_id: string
  user_id: string
  role: MessageRole
  content: string
  status: MessageStatus
  tool_calls: ToolCallItem[]
  provider_id: string | null
  model_id: string | null
  usage: MessageUsage | null
  error: string | null
  seq: number
  created_at: string
  updated_at: string
  files?: FileRecord[]
  file_ids?: string[]
  notice?: string | null
}

export type FileKind = 'image' | 'document' | 'generated'
export type FileSource = 'upload' | 'tool'

export interface FileRecord {
  id: string
  user_id: string
  conversation_id: string | null
  message_id: string | null
  bot_id: string | null
  original_name: string
  sanitized_name?: string
  mime_type: string
  size_bytes: number
  kind: FileKind
  source: FileSource
  extracted_text?: string | null
  sha256?: string
  created_at: string
}

// SSE Event Payloads (§6.3)
export interface SseMessageStartEvent {
  conversation_id: string
  message_id: string
  user_message_id?: string
  model_id?: string | null
  provider_id?: string | null
  created_at?: string
  notice?: string | null
  seq?: number
}

export interface SseTokenEvent {
  message_id: string
  delta: string
}

export interface SseToolCallStartEvent {
  message_id: string
  tool_call_id: string
  name: string
  arguments: Record<string, unknown> | string | null
  started_at?: string
}

export interface SseToolApprovalRequiredEvent {
  message_id: string
  tool_call_id: string
  approval_id: string
  name: string
  arguments: Record<string, unknown> | string | null
  expires_at?: string
}

export interface SseToolCallResultEvent {
  message_id: string
  tool_call_id: string
  name: string
  status: 'done' | 'error' | 'denied'
  output?: unknown
  error?: string | null
  truncated?: boolean
  output_file_id?: string | null
  duration_ms?: number | null
  finished_at?: string
}

export interface SseMessageEndEvent {
  message_id: string
  finish_reason: 'stop' | 'stopped' | 'length' | 'error'
  usage?: MessageUsage | null
  notice?: string | null
}

export interface SseErrorEvent {
  message_id?: string
  code?: string
  message: string
}

export type SseEvent =
  | { event: 'message_start'; id?: string; data: SseMessageStartEvent }
  | { event: 'token'; id?: string; data: SseTokenEvent }
  | { event: 'tool_call_start'; id?: string; data: SseToolCallStartEvent }
  | { event: 'tool_approval_required'; id?: string; data: SseToolApprovalRequiredEvent }
  | { event: 'tool_call_result'; id?: string; data: SseToolCallResultEvent }
  | { event: 'message_end'; id?: string; data: SseMessageEndEvent }
  | { event: 'error'; id?: string; data: SseErrorEvent }
  | { event: 'notice'; id?: string; data: { message_id?: string; message: string } }

export interface ApiErrorBody {
  detail?: string | { msg?: string; message?: string; code?: string }[]
  code?: string
  message?: string
  error?: string
}

export interface AdminUserCreateInput {
  email: string
  username: string
  password: string
  role: UserRole
  timezone?: string
}

export interface AdminUserUpdateInput {
  is_active?: boolean
  role?: UserRole
  timezone?: string
}

export interface UserProfileUpdateInput {
  email?: string
  username?: string
  timezone?: string
  current_password?: string
  new_password?: string
}

// ---- Milestone 2: Approvals ----
export type ApprovalStatus = 'pending' | 'approved' | 'denied' | 'expired'

export interface ToolApproval {
  id: string
  user_id?: string
  conversation_id?: string
  message_id?: string
  tool_call_id: string
  tool_name: string
  arguments: Record<string, unknown> | string | null
  status: ApprovalStatus
  decided_at?: string | null
  expires_at?: string | null
  created_at?: string
}

export interface ApprovalDecisionResponse {
  id?: string
  status?: ApprovalStatus
  approval_id?: string
  decided_at?: string | null
  [key: string]: unknown
}

// ---- Milestone 2: Persistent Memory ----
export type MemoryScope = 'global' | 'bot'
export type MemorySource = 'user' | 'tool'

export interface Memory {
  id: string
  user_id: string
  bot_id: string | null
  scope: MemoryScope
  content: string
  tags: string[]
  source: MemorySource
  created_at: string
  updated_at: string
}

export interface MemoryCreateInput {
  scope: MemoryScope
  bot_id?: string | null
  content: string
  tags?: string[]
}

export interface MemoryUpdateInput {
  content?: string
  tags?: string[]
  scope?: MemoryScope
  bot_id?: string | null
}

// ---- Milestone 2: Scheduled Routines ----
export type RoutineScheduleType = 'cron' | 'interval' | 'once'
export type RoutineDeliveryMode = 'dedicated' | 'existing'
export type RoutineRunStatus = 'running' | 'success' | 'failed' | 'skipped'

export interface Routine {
  id: string
  user_id: string
  bot_id: string
  name: string
  prompt: string
  schedule_type: RoutineScheduleType
  schedule_expr: string
  timezone: string
  delivery_mode: RoutineDeliveryMode
  conversation_id: string | null
  is_paused: boolean
  next_run_at: string | null
  last_run_at: string | null
  last_status: RoutineRunStatus | string | null
  created_at: string
  updated_at: string
}

export interface RoutineCreateInput {
  bot_id: string
  name: string
  prompt: string
  schedule_type: RoutineScheduleType
  schedule_expr: string
  timezone: string
  delivery_mode: RoutineDeliveryMode
  conversation_id?: string | null
}

export interface RoutineUpdateInput {
  bot_id?: string
  name?: string
  prompt?: string
  schedule_type?: RoutineScheduleType
  schedule_expr?: string
  timezone?: string
  delivery_mode?: RoutineDeliveryMode
  conversation_id?: string | null
  is_paused?: boolean
}

export interface RoutineRun {
  id: string
  routine_id: string
  conversation_id: string | null
  message_id: string | null
  status: RoutineRunStatus | string
  started_at: string
  finished_at: string | null
  duration_ms: number | null
  output_summary: string | null
  error_message: string | null
}

// ---- Milestone 2: MCP Servers ----
export type McpTransport = 'streamable-http' | 'sse' | 'stdio'
export type McpScope = 'personal' | 'server'
export type McpHealthStatus = 'healthy' | 'degraded' | 'error' | 'unknown' | string

export interface McpServer {
  id: string
  user_id: string | null
  scope: McpScope
  name: string
  transport: McpTransport
  url: string | null
  command: string | null
  args: string[]
  has_headers: boolean
  has_env: boolean
  health_status: McpHealthStatus
  last_error: string | null
  tool_count: number
  last_refreshed_at: string | null
  created_at: string
  updated_at: string
}

export interface McpServerCreateInput {
  name: string
  transport: McpTransport
  scope?: McpScope
  url?: string | null
  command?: string | null
  args?: string[]
  headers?: Record<string, string>
  env?: Record<string, string>
}

export interface McpServerUpdateInput {
  name?: string
  transport?: McpTransport
  scope?: McpScope
  url?: string | null
  command?: string | null
  args?: string[]
  headers?: Record<string, string>
  env?: Record<string, string>
}

export interface McpTool {
  name: string
  namespaced_name: string
  description: string | null
  input_schema: Record<string, unknown> | null
}
