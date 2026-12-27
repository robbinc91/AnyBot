import { ApiError, apiFetch, apiFetchBlob } from './client'
import { consumeSse } from './sse'
import type {
  AdminSettings,
  AdminUserCreateInput,
  AdminUserUpdateInput,
  AuthTokenResponse,
  Bot,
  BotCreateInput,
  BotUpdateInput,
  Conversation,
  ConversationCreateInput,
  ConversationUpdateInput,
  DelegationRecord,
  FileRecord,
  ApprovalDecisionResponse,
  LLMProvider,
  McpServer,
  McpServerCreateInput,
  McpServerUpdateInput,
  McpTool,
  Memory,
  MemoryCreateInput,
  MemoryUpdateInput,
  Message,
  ModelInfo,
  ProviderCreateInput,
  ProviderTestResult,
  ProviderUpdateInput,
  SetupStatus,
  SseEvent,
  Routine,
  RoutineCreateInput,
  RoutineRun,
  Room,
  RoomCreateInput,
  RoomUpdateInput,
  RoutineUpdateInput,
  ManagementAuditRecord,
  StopGenerationResponse,
  Workflow,
  WorkflowCreateInput,
  WorkflowUpdateInput,
  SystemHealth,
  ToolApproval,
  User,
  UserProfileUpdateInput,
} from '../types/api'

// ---- Auth ----
export const authApi = {
  setupStatus: () => apiFetch<SetupStatus>('/api/v1/auth/setup-status', { skipAuth: true }),
  setup: (body: { email: string; username: string; password: string }) =>
    apiFetch<AuthTokenResponse>('/api/v1/auth/setup', {
      method: 'POST',
      skipAuth: true,
      body: JSON.stringify(body),
    }),
  login: (body: { login: string; password: string }) =>
    apiFetch<AuthTokenResponse>('/api/v1/auth/login', {
      method: 'POST',
      skipAuth: true,
      body: JSON.stringify(body),
    }),
  register: (body: { email: string; username: string; password: string }) =>
    apiFetch<AuthTokenResponse>('/api/v1/auth/register', {
      method: 'POST',
      skipAuth: true,
      body: JSON.stringify(body),
    }),
  logout: () =>
    apiFetch<void>('/api/v1/auth/logout', {
      method: 'POST',
      skipRefresh: true,
      body: JSON.stringify({}),
    }),
  me: async (): Promise<User> => {
    try {
      return await apiFetch<User>('/api/v1/auth/me')
    } catch (err) {
      // Compatibility fallback if backend only exposes /api/v1/users/me
      if (err instanceof ApiError && err.status === 404) {
        return apiFetch<User>('/api/v1/users/me')
      }
      throw err
    }
  },
  changePassword: (body: { current_password: string; new_password: string }) =>
    apiFetch<{ ok?: boolean; user?: User } | User>('/api/v1/auth/change-password', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
}

// ---- Users ----
export const usersApi = {
  me: () => apiFetch<User>('/api/v1/users/me'),
  updateMe: (body: UserProfileUpdateInput) =>
    apiFetch<User>('/api/v1/users/me', {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
}

// ---- Admin ----
export const adminApi = {
  listUsers: () => apiFetch<User[]>('/api/v1/admin/users'),
  createUser: (body: AdminUserCreateInput) =>
    apiFetch<User>('/api/v1/admin/users', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateUser: (userId: string, body: AdminUserUpdateInput) =>
    apiFetch<User>(`/api/v1/admin/users/${encodeURIComponent(userId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  resetPassword: (userId: string, body: { new_password: string }) =>
    apiFetch<{ ok?: boolean; must_change_password?: boolean }>(
      `/api/v1/admin/users/${encodeURIComponent(userId)}/reset-password`,
      {
        method: 'POST',
        body: JSON.stringify(body),
      },
    ),
  getSettings: () => apiFetch<AdminSettings>('/api/v1/admin/settings'),
  updateSettings: (body: Partial<AdminSettings>) =>
    apiFetch<AdminSettings>('/api/v1/admin/settings', {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  health: () => apiFetch<SystemHealth>('/api/v1/admin/health'),
}

// ---- LLM Providers ----
export const providersApi = {
  list: () => apiFetch<LLMProvider[]>('/api/v1/providers'),
  get: (providerId: string) =>
    apiFetch<LLMProvider>(`/api/v1/providers/${encodeURIComponent(providerId)}`),
  create: (body: ProviderCreateInput) =>
    apiFetch<LLMProvider>('/api/v1/providers', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  update: (providerId: string, body: ProviderUpdateInput) =>
    apiFetch<LLMProvider>(`/api/v1/providers/${encodeURIComponent(providerId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  delete: (providerId: string) =>
    apiFetch<void>(`/api/v1/providers/${encodeURIComponent(providerId)}`, {
      method: 'DELETE',
    }),
  testSaved: (providerId: string) =>
    apiFetch<ProviderTestResult>(`/api/v1/providers/${encodeURIComponent(providerId)}/test`, {
      method: 'POST',
    }),
  testUnsaved: (body: ProviderCreateInput) =>
    apiFetch<ProviderTestResult>('/api/v1/providers/test', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  listModels: (providerId: string) =>
    apiFetch<ModelInfo[]>(`/api/v1/providers/${encodeURIComponent(providerId)}/models`),
}

// ---- Bots ----
export const botsApi = {
  list: () => apiFetch<Bot[]>('/api/v1/bots'),
  get: (botId: string) => apiFetch<Bot>(`/api/v1/bots/${encodeURIComponent(botId)}`),
  create: (body: BotCreateInput) =>
    apiFetch<Bot>('/api/v1/bots', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  update: (botId: string, body: BotUpdateInput) =>
    apiFetch<Bot>(`/api/v1/bots/${encodeURIComponent(botId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  duplicate: (botId: string) =>
    apiFetch<Bot>(`/api/v1/bots/${encodeURIComponent(botId)}/duplicate`, {
      method: 'POST',
    }),
  delete: (botId: string, conversations: 'archive' | 'delete' = 'archive') =>
    apiFetch<void>(
      `/api/v1/bots/${encodeURIComponent(botId)}?conversations=${encodeURIComponent(conversations)}`,
      { method: 'DELETE' },
    ),
}

// ---- Conversations & Streaming Messages ----
export const conversationsApi = {
  list: (params?: { bot_id?: string; q?: string; archived?: boolean }) => {
    const search = new URLSearchParams()
    if (params?.bot_id) search.set('bot_id', params.bot_id)
    if (params?.q) search.set('q', params.q)
    if (typeof params?.archived === 'boolean') search.set('archived', String(params.archived))
    const qs = search.toString()
    return apiFetch<Conversation[]>(`/api/v1/conversations${qs ? `?${qs}` : ''}`)
  },
  get: (conversationId: string) =>
    apiFetch<Conversation>(`/api/v1/conversations/${encodeURIComponent(conversationId)}`),
  create: (body: ConversationCreateInput) =>
    apiFetch<Conversation>('/api/v1/conversations', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  update: (conversationId: string, body: ConversationUpdateInput) =>
    apiFetch<Conversation>(`/api/v1/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  delete: (conversationId: string) =>
    apiFetch<void>(`/api/v1/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'DELETE',
    }),
  listMessages: (conversationId: string, params?: { after_seq?: number; limit?: number }) => {
    const search = new URLSearchParams()
    if (typeof params?.after_seq === 'number') search.set('after_seq', String(params.after_seq))
    if (typeof params?.limit === 'number') search.set('limit', String(params.limit))
    const qs = search.toString()
    return apiFetch<Message[]>(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}/messages${qs ? `?${qs}` : ''}`,
    )
  },
  sendMessageStream: (
    conversationId: string,
    body: { content: string; file_ids?: string[] },
    onEvent: (event: SseEvent) => void,
    signal?: AbortSignal,
  ) =>
    consumeSse(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}/messages`,
      {
        method: 'POST',
        body: JSON.stringify(body),
        signal,
      },
      onEvent,
    ),
  stopMessage: (conversationId: string, messageId: string) =>
    apiFetch<{ ok?: boolean; status?: string }>(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/stop`,
      { method: 'POST' },
    ),
  reattachStream: (
    conversationId: string,
    afterSeq: number | undefined,
    onEvent: (event: SseEvent) => void,
    signal?: AbortSignal,
  ) => {
    const qs = typeof afterSeq === 'number' ? `?after_seq=${encodeURIComponent(String(afterSeq))}` : ''
    return consumeSse(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}/stream${qs}`,
      { method: 'GET', signal },
      onEvent,
    )
  },
}

// ---- Files ----
export const filesApi = {
  upload: (file: File, opts?: { conversation_id?: string; bot_id?: string }) => {
    const form = new FormData()
    form.append('file', file)
    if (opts?.conversation_id) form.append('conversation_id', opts.conversation_id)
    if (opts?.bot_id) form.append('bot_id', opts.bot_id)
    return apiFetch<FileRecord>('/api/v1/files', {
      method: 'POST',
      body: form,
    })
  },
  list: (conversationId?: string) => {
    const qs = conversationId ? `?conversation_id=${encodeURIComponent(conversationId)}` : ''
    return apiFetch<FileRecord[]>(`/api/v1/files${qs}`)
  },
  get: (fileId: string) => apiFetch<FileRecord>(`/api/v1/files/${encodeURIComponent(fileId)}`),
  fetchContentBlob: (fileId: string, signal?: AbortSignal) =>
    apiFetchBlob(`/api/v1/files/${encodeURIComponent(fileId)}/content`, signal),
  delete: (fileId: string) =>
    apiFetch<void>(`/api/v1/files/${encodeURIComponent(fileId)}`, {
      method: 'DELETE',
    }),
}

export async function downloadAuthenticatedFile(file: Pick<FileRecord, 'id' | 'original_name'>): Promise<void> {
  const blob = await filesApi.fetchContentBlob(file.id)
  const url = URL.createObjectURL(blob)
  try {
    const a = document.createElement('a')
    a.href = url
    a.download = file.original_name
    document.body.appendChild(a)
    a.click()
    a.remove()
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

// ---- Approvals (M2) ----
export const approvalsApi = {
  list: (status?: string) => {
    const qs = status ? `?status=${encodeURIComponent(status)}` : ''
    return apiFetch<ToolApproval[]>(`/api/v1/approvals${qs}`)
  },
  approve: (approvalId: string) =>
    apiFetch<ApprovalDecisionResponse>(
      `/api/v1/approvals/${encodeURIComponent(approvalId)}/approve`,
      { method: 'POST' },
    ),
  deny: (approvalId: string) =>
    apiFetch<ApprovalDecisionResponse>(
      `/api/v1/approvals/${encodeURIComponent(approvalId)}/deny`,
      { method: 'POST' },
    ),
}

// ---- Memories (M2) ----
export const memoriesApi = {
  list: (params?: { scope?: 'global' | 'bot'; bot_id?: string; q?: string }) => {
    const search = new URLSearchParams()
    if (params?.scope) search.set('scope', params.scope)
    if (params?.bot_id) search.set('bot_id', params.bot_id)
    if (params?.q?.trim()) search.set('q', params.q.trim())
    const qs = search.toString()
    return apiFetch<Memory[]>(`/api/v1/memories${qs ? `?${qs}` : ''}`)
  },
  get: (memoryId: string) =>
    apiFetch<Memory>(`/api/v1/memories/${encodeURIComponent(memoryId)}`),
  create: (body: MemoryCreateInput) =>
    apiFetch<Memory>('/api/v1/memories', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  update: (memoryId: string, body: MemoryUpdateInput) =>
    apiFetch<Memory>(`/api/v1/memories/${encodeURIComponent(memoryId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  delete: (memoryId: string) =>
    apiFetch<void>(`/api/v1/memories/${encodeURIComponent(memoryId)}`, {
      method: 'DELETE',
    }),
}

// ---- Routines (M2) ----
export const routinesApi = {
  list: () => apiFetch<Routine[]>('/api/v1/routines'),
  get: (routineId: string) =>
    apiFetch<Routine>(`/api/v1/routines/${encodeURIComponent(routineId)}`),
  create: (body: RoutineCreateInput) =>
    apiFetch<Routine>('/api/v1/routines', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  update: (routineId: string, body: RoutineUpdateInput) =>
    apiFetch<Routine>(`/api/v1/routines/${encodeURIComponent(routineId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  delete: (routineId: string) =>
    apiFetch<void>(`/api/v1/routines/${encodeURIComponent(routineId)}`, {
      method: 'DELETE',
    }),
  pause: (routineId: string) =>
    apiFetch<Routine>(`/api/v1/routines/${encodeURIComponent(routineId)}/pause`, {
      method: 'POST',
    }),
  resume: (routineId: string) =>
    apiFetch<Routine>(`/api/v1/routines/${encodeURIComponent(routineId)}/resume`, {
      method: 'POST',
    }),
  runNow: (routineId: string) =>
    apiFetch<RoutineRun>(`/api/v1/routines/${encodeURIComponent(routineId)}/run`, {
      method: 'POST',
    }),
  listRuns: (routineId: string) =>
    apiFetch<RoutineRun[]>(`/api/v1/routines/${encodeURIComponent(routineId)}/runs`),
}

// ---- MCP Servers (M2) ----
export const mcpApi = {
  listServers: () => apiFetch<McpServer[]>('/api/v1/mcp/servers'),
  getServer: (serverId: string) =>
    apiFetch<McpServer>(`/api/v1/mcp/servers/${encodeURIComponent(serverId)}`),
  createServer: (body: McpServerCreateInput) =>
    apiFetch<McpServer>('/api/v1/mcp/servers', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateServer: (serverId: string, body: McpServerUpdateInput) =>
    apiFetch<McpServer>(`/api/v1/mcp/servers/${encodeURIComponent(serverId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteServer: (serverId: string) =>
    apiFetch<void>(`/api/v1/mcp/servers/${encodeURIComponent(serverId)}`, {
      method: 'DELETE',
    }),
  refreshServer: (serverId: string) =>
    apiFetch<McpServer>(`/api/v1/mcp/servers/${encodeURIComponent(serverId)}/refresh`, {
      method: 'POST',
    }),
  listTools: (serverId: string) =>
    apiFetch<McpTool[]>(`/api/v1/mcp/servers/${encodeURIComponent(serverId)}/tools`),
}

// ---- Delegations (M4) ----
export const delegationsApi = {
  listByConversation: (conversationId: string) =>
    apiFetch<DelegationRecord[]>(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}/delegations`,
    ),
}

// ---- Group Rooms (M4) ----
export const roomsApi = {
  list: () => apiFetch<Room[]>('/api/v1/rooms'),
  get: (roomId: string) => apiFetch<Room>(`/api/v1/rooms/${encodeURIComponent(roomId)}`),
  create: (body: RoomCreateInput) =>
    apiFetch<Room>('/api/v1/rooms', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  update: (roomId: string, body: RoomUpdateInput) =>
    apiFetch<Room>(`/api/v1/rooms/${encodeURIComponent(roomId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  delete: (roomId: string) =>
    apiFetch<void>(`/api/v1/rooms/${encodeURIComponent(roomId)}`, {
      method: 'DELETE',
    }),
  addParticipant: (roomId: string, botId: string) =>
    apiFetch<Room>(`/api/v1/rooms/${encodeURIComponent(roomId)}/participants`, {
      method: 'POST',
      body: JSON.stringify({ bot_id: botId }),
    }),
  removeParticipant: (roomId: string, botId: string) =>
    apiFetch<Room>(
      `/api/v1/rooms/${encodeURIComponent(roomId)}/participants/${encodeURIComponent(botId)}`,
      { method: 'DELETE' },
    ),
  listMessages: (roomId: string, params?: { after_seq?: number; limit?: number }) => {
    const search = new URLSearchParams()
    if (typeof params?.after_seq === 'number') search.set('after_seq', String(params.after_seq))
    if (typeof params?.limit === 'number') search.set('limit', String(params.limit))
    const qs = search.toString()
    return apiFetch<Message[]>(
      `/api/v1/rooms/${encodeURIComponent(roomId)}/messages${qs ? `?${qs}` : ''}`,
    )
  },
  sendMessageStream: (
    roomId: string,
    body: { content: string; file_ids?: string[] },
    onEvent: (event: SseEvent) => void,
    signal?: AbortSignal,
  ) =>
    consumeSse(
      `/api/v1/rooms/${encodeURIComponent(roomId)}/messages`,
      {
        method: 'POST',
        body: JSON.stringify(body),
        signal,
      },
      onEvent,
    ),
  reattachStream: (
    roomId: string,
    afterSeq: number | undefined,
    onEvent: (event: SseEvent) => void,
    signal?: AbortSignal,
  ) => {
    const qs = typeof afterSeq === 'number' ? `?after_seq=${encodeURIComponent(String(afterSeq))}` : ''
    return consumeSse(
      `/api/v1/rooms/${encodeURIComponent(roomId)}/stream${qs}`,
      { method: 'GET', signal },
      onEvent,
    )
  },
  stop: (roomId: string) =>
    apiFetch<StopGenerationResponse>(`/api/v1/rooms/${encodeURIComponent(roomId)}/stop`, {
      method: 'POST',
    }),
}

// ---- Milestone 5: Workflows & Management Audit (§17.4) ----
export const workflowsApi = {
  listByRoom: (roomId: string) =>
    apiFetch<Workflow[]>(`/api/v1/rooms/${encodeURIComponent(roomId)}/workflows`),
  create: (roomId: string, body: WorkflowCreateInput) =>
    apiFetch<Workflow>(`/api/v1/rooms/${encodeURIComponent(roomId)}/workflows`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  get: (workflowId: string) =>
    apiFetch<Workflow>(`/api/v1/workflows/${encodeURIComponent(workflowId)}`),
  update: (workflowId: string, body: WorkflowUpdateInput) =>
    apiFetch<Workflow>(`/api/v1/workflows/${encodeURIComponent(workflowId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  delete: (workflowId: string) =>
    apiFetch<void>(`/api/v1/workflows/${encodeURIComponent(workflowId)}`, {
      method: 'DELETE',
    }),
}

export const managementAuditApi = {
  list: (limit = 50) =>
    apiFetch<ManagementAuditRecord[]>(
      `/api/v1/management-audit?limit=${encodeURIComponent(String(limit))}`,
    ),
}
