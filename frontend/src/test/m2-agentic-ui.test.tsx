import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToolCallCard } from '../components/chat/ToolCallCard'
import { Sidebar } from '../components/layout/Sidebar'
import { MemoriesPage } from '../features/memories/MemoriesPage'
import { RoutinesPage } from '../features/routines/RoutinesPage'
import { McpPage } from '../features/mcp/McpPage'
import { BotsPage } from '../features/bots/BotsPage'
import { AdminPage } from '../features/admin/AdminPage'
import { useAuthStore } from '../stores/authStore'
import type {
  AdminSettings,
  Bot,
  McpServer,
  McpTool,
  Memory,
  Routine,
  RoutineRun,
  User,
} from '../types/api'

const adminUser: User = {
  id: 'u-admin',
  email: 'admin@example.com',
  username: 'admin',
  role: 'admin',
  is_active: true,
  must_change_password: false,
  timezone: 'America/Havana',
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
  last_login_at: null,
}

const standardUser: User = {
  ...adminUser,
  id: 'u-std',
  email: 'user@example.com',
  username: 'alice',
  role: 'user',
}

const sampleBot: Bot = {
  id: 'b-1',
  user_id: 'u-admin',
  name: 'Research Bot',
  description: 'Helpful researcher',
  avatar_icon: '🔬',
  system_prompt: 'You research thoroughly.',
  provider_id: null,
  model_id: 'gpt-4o',
  temperature: 0.4,
  enabled_tools: { memory: true, shell: false, web_search: true, mcp_server_ids: [] },
  execution_policy: 'safe_reads_auto',
  is_default: false,
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
}

const sampleMemories: Memory[] = [
  {
    id: 'mem-1',
    user_id: 'u-admin',
    bot_id: null,
    scope: 'global',
    content: 'User prefers concise TypeScript examples.',
    tags: ['typescript', 'style'],
    source: 'user',
    created_at: '2026-12-26T10:00:00Z',
    updated_at: '2026-12-26T10:00:00Z',
  },
  {
    id: 'mem-2',
    user_id: 'u-admin',
    bot_id: 'b-1',
    scope: 'bot',
    content: 'Focus on peer-reviewed neuroimaging papers.',
    tags: ['neuro'],
    source: 'tool',
    created_at: '2026-12-26T10:05:00Z',
    updated_at: '2026-12-26T10:05:00Z',
  },
]

const sampleRoutine: Routine = {
  id: 'r-1',
  user_id: 'u-admin',
  bot_id: 'b-1',
  name: 'Daily Digest',
  prompt: 'Summarize recent AI papers.',
  schedule_type: 'cron',
  schedule_expr: '0 9 * * 1-5',
  timezone: 'America/Havana',
  delivery_mode: 'dedicated',
  conversation_id: null,
  is_paused: false,
  next_run_at: '2026-12-27T14:00:00Z',
  last_run_at: '2026-12-26T14:00:00Z',
  last_status: 'success',
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-26T14:00:00Z',
}

const sampleRun: RoutineRun = {
  id: 'run-1',
  routine_id: 'r-1',
  conversation_id: 'c-99',
  message_id: 'm-1',
  status: 'success',
  started_at: '2026-12-26T14:00:00Z',
  finished_at: '2026-12-26T14:00:04Z',
  duration_ms: 4000,
  output_summary: 'Summarized 5 new papers.',
  error_message: null,
}

const sampleMcpServer: McpServer = {
  id: 'mcp-1',
  user_id: 'u-admin',
  scope: 'personal',
  name: 'GitHub MCP',
  transport: 'streamable-http',
  url: 'https://mcp.example.com/github',
  command: null,
  args: [],
  has_headers: true,
  has_env: false,
  health_status: 'healthy',
  last_error: null,
  tool_count: 1,
  last_refreshed_at: '2026-12-26T10:00:00Z',
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-26T10:00:00Z',
}

const sampleMcpTool: McpTool = {
  name: 'list_issues',
  namespaced_name: 'mcp__github__list_issues',
  description: 'List repository issues.',
  input_schema: { type: 'object', properties: { repo: { type: 'string' } } },
}

const sampleAdminSettings: AdminSettings = {
  allow_registration: false,
  max_upload_bytes: 26214400,
  allow_user_local_providers: true,
  default_provider_id: null,
  default_model_id: 'gpt-4o',
  web_search_backend: 'searxng',
  web_search_base_url: 'http://searxng:8080',
  web_search_api_key_hint: 'tvly-...1234',
  sandbox_cpu_limit: 1,
  sandbox_memory_mb: 512,
  sandbox_timeout_seconds: 60,
  memory_injection_budget: 10,
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function wrap(ui: React.ReactElement, initialEntries = ['/']) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

function mockCommonFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response> | undefined,
) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
    const custom = await handler(url, init)
    if (custom) return custom
    if (url.endsWith('/api/v1/bots')) return jsonResponse([sampleBot])
    if (url.includes('/api/v1/conversations')) return jsonResponse([])
    if (url.endsWith('/api/v1/providers')) return jsonResponse([])
    if (url.endsWith('/api/v1/mcp/servers')) return jsonResponse([sampleMcpServer])
    return jsonResponse({})
  })
}

beforeEach(() => {
  useAuthStore.setState({ user: adminUser, accessToken: 'test-token' })
})

describe('ToolCallCard M2 approvals & output download', () => {
  it('approves a pending tool call and updates status badge', async () => {
    const user = userEvent.setup()
    const onDecision = vi.fn()
    const fetchMock = mockCommonFetch((url, init) => {
      if (url.endsWith('/api/v1/approvals/appr-1/approve') && init?.method === 'POST') {
        return jsonResponse({ id: 'appr-1', status: 'approved' })
      }
      return undefined
    })

    render(
      <ToolCallCard
        toolCall={{
          id: 'tc-appr-1',
          name: 'shell_exec',
          arguments: { command: 'ls -la /workspace' },
          status: 'awaiting_approval',
          approval_id: 'appr-1',
          expires_at: '2026-12-26T16:00:00Z',
        }}
        onApprovalDecision={onDecision}
      />,
    )

    expect(screen.getByText('Approval required')).toBeInTheDocument()
    expect(screen.getByText('ls -la /workspace')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Approve' }))

    await waitFor(() => expect(screen.getByText('Approved')).toBeInTheDocument())
    expect(onDecision).toHaveBeenCalledWith('tc-appr-1', 'appr-1', 'approved')
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/approvals/appr-1/approve',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('denies a pending tool call and handles expired error cleanly', async () => {
    const user = userEvent.setup()
    mockCommonFetch((url, init) => {
      if (url.endsWith('/api/v1/approvals/appr-2/deny') && init?.method === 'POST') {
        return jsonResponse({ id: 'appr-2', status: 'denied' })
      }
      if (url.endsWith('/api/v1/approvals/appr-3/approve') && init?.method === 'POST') {
        return jsonResponse({ detail: 'Approval has expired' }, 410)
      }
      return undefined
    })

    const { rerender } = render(
      <ToolCallCard
        toolCall={{
          id: 'tc-deny',
          name: 'shell_exec',
          arguments: { command: 'rm -rf tmp' },
          status: 'pending',
          approval_id: 'appr-2',
        }}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Deny' }))
    await waitFor(() => expect(screen.getByText('Denied')).toBeInTheDocument())

    rerender(
      <ToolCallCard
        key="expired-case"
        toolCall={{
          id: 'tc-exp',
          name: 'shell_exec',
          arguments: { command: 'uname -a' },
          status: 'awaiting_approval',
          approval_id: 'appr-3',
        }}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(screen.getByText('Expired')).toBeInTheDocument())
    expect(screen.getByText(/has expired/i)).toBeInTheDocument()
  })

  it('downloads full output via authenticated file endpoint when output_file_id is set', async () => {
    const user = userEvent.setup()
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const fetchMock = mockCommonFetch((url) => {
      if (url.endsWith('/api/v1/files/file-out-1/content')) {
        return new Response('full stdout content', {
          status: 200,
          headers: { 'Content-Type': 'text/plain' },
        })
      }
      return undefined
    })

    render(
      <ToolCallCard
        defaultExpanded
        toolCall={{
          id: 'tc-out',
          name: 'shell_exec',
          arguments: { command: 'cat big.log' },
          status: 'done',
          output: 'truncated preview…',
          truncated: true,
          output_file_id: 'file-out-1',
        }}
      />,
    )

    expect(screen.getByText('Truncated')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Full output/i }))
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/v1/files/file-out-1/content',
        expect.anything(),
      )
    })
    expect(clickSpy).toHaveBeenCalled()
  })
})

describe('Sidebar M2 navigation', () => {
  it('renders links to Memories, Routines, and MCP', () => {
    mockCommonFetch(() => undefined)
    wrap(<Sidebar />)
    expect(screen.getByRole('link', { name: /Memories/i })).toHaveAttribute('href', '/memories')
    expect(screen.getByRole('link', { name: /Routines/i })).toHaveAttribute('href', '/routines')
    expect(screen.getByRole('link', { name: /MCP/i })).toHaveAttribute('href', '/mcp')
  })
})

describe('MemoriesPage', () => {
  it('lists, filters by scope, searches, creates, inline edits, and deletes memories', async () => {
    const user = userEvent.setup()
    let store = [...sampleMemories]
    const fetchMock = mockCommonFetch((url, init) => {
      if (url.startsWith('/api/v1/memories') && (!init?.method || init.method === 'GET')) {
        const parsed = new URL(url, 'http://localhost')
        const scope = parsed.searchParams.get('scope')
        const q = parsed.searchParams.get('q')?.toLowerCase() ?? ''
        const filtered = store.filter((m) => {
          if (scope && m.scope !== scope) return false
          if (q && !m.content.toLowerCase().includes(q)) return false
          return true
        })
        return jsonResponse(filtered)
      }
      if (url.endsWith('/api/v1/memories') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        const created: Memory = {
          id: 'mem-new',
          user_id: 'u-admin',
          bot_id: body.bot_id ?? null,
          scope: body.scope,
          content: body.content,
          tags: body.tags ?? [],
          source: 'user',
          created_at: '2026-12-26T11:00:00Z',
          updated_at: '2026-12-26T11:00:00Z',
        }
        store = [created, ...store]
        return jsonResponse(created, 201)
      }
      if (url.endsWith('/api/v1/memories/mem-1') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body))
        store = store.map((m) => (m.id === 'mem-1' ? { ...m, ...body } : m))
        return jsonResponse(store.find((m) => m.id === 'mem-1'))
      }
      if (url.endsWith('/api/v1/memories/mem-2') && init?.method === 'DELETE') {
        store = store.filter((m) => m.id !== 'mem-2')
        return new Response(null, { status: 204 })
      }
      return undefined
    })

    wrap(<MemoriesPage />, ['/memories'])
    expect(await screen.findByText('User prefers concise TypeScript examples.')).toBeInTheDocument()
    expect(screen.getByText('Focus on peer-reviewed neuroimaging papers.')).toBeInTheDocument()

    // Filter by bot shows bot selector
    await user.click(screen.getByRole('button', { name: 'bot' }))
    expect(screen.getByLabelText('Filter by bot')).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByText('User prefers concise TypeScript examples.')).not.toBeInTheDocument(),
    )

    // Back to all & search
    await user.click(screen.getByRole('button', { name: 'all' }))
    await user.type(screen.getByLabelText('Search memories'), 'concise')
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([u]) => String(u).includes('q=concise'))).toBe(true),
    )
    await user.click(screen.getByRole('button', { name: 'Clear search' }))

    // Add memory
    await user.click(screen.getByRole('button', { name: /Add Memory/i }))
    await user.type(screen.getByLabelText('Content'), 'Always cite primary sources.')
    await user.type(screen.getByLabelText('Tags (comma-separated)'), 'citations, rules')
    await user.click(screen.getByRole('button', { name: 'Save Memory' }))
    expect(await screen.findByText('Always cite primary sources.')).toBeInTheDocument()

    // Inline edit mem-1
    await user.click(screen.getByRole('button', { name: 'Edit memory mem-1' }))
    const editBox = screen.getByDisplayValue('User prefers concise TypeScript examples.')
    await user.clear(editBox)
    await user.type(editBox, 'User prefers strict TypeScript.')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('User prefers strict TypeScript.')).toBeInTheDocument()

    // Delete mem-2
    await user.click(screen.getByRole('button', { name: 'Delete memory mem-2' }))
    const dialog = screen.getByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    await waitFor(() =>
      expect(screen.queryByText('Focus on peer-reviewed neuroimaging papers.')).not.toBeInTheDocument(),
    )
  })
})

describe('RoutinesPage', () => {
  it('lists, creates, pauses, runs now, and expands run history', async () => {
    const user = userEvent.setup()
    let store = [{ ...sampleRoutine }]
    mockCommonFetch((url, init) => {
      if (url.endsWith('/api/v1/routines') && (!init?.method || init.method === 'GET')) {
        return jsonResponse(store)
      }
      if (url.endsWith('/api/v1/routines') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        const created: Routine = {
          ...sampleRoutine,
          ...body,
          id: 'r-2',
          is_paused: false,
        }
        store = [...store, created]
        return jsonResponse(created, 201)
      }
      if (url.endsWith('/api/v1/routines/r-1/pause') && init?.method === 'POST') {
        store = store.map((r) => (r.id === 'r-1' ? { ...r, is_paused: true } : r))
        return jsonResponse(store[0])
      }
      if (url.endsWith('/api/v1/routines/r-1/run') && init?.method === 'POST') {
        return jsonResponse(sampleRun, 202)
      }
      if (url.endsWith('/api/v1/routines/r-1/runs')) {
        return jsonResponse([sampleRun])
      }
      return undefined
    })

    wrap(<RoutinesPage />, ['/routines'])
    expect(await screen.findByText('Daily Digest')).toBeInTheDocument()

    // Pause
    await user.click(screen.getByRole('button', { name: 'Pause' }))
    await waitFor(() => expect(screen.getByText('Paused')).toBeInTheDocument())

    // Run Now auto-expands run history
    await user.click(screen.getByRole('button', { name: /Run Now/i }))
    expect(await screen.findByText('Summarized 5 new papers.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open/i })).toHaveAttribute('href', '/c/c-99')

    // Create new routine
    await user.click(screen.getByRole('button', { name: /New Routine/i }))
    await user.type(screen.getByLabelText('Name'), 'Weekly Cleanup')
    await user.type(screen.getByLabelText('Prompt'), 'Review stale branches.')
    await user.click(screen.getByRole('button', { name: 'Create Routine' }))
    expect(await screen.findByText('Weekly Cleanup')).toBeInTheDocument()
  })
})

describe('McpPage', () => {
  it('allows Admins to see stdio transport, register headers KV, refresh tools, and view cached tools', async () => {
    const user = userEvent.setup()
    let servers = [{ ...sampleMcpServer }]
    const fetchMock = mockCommonFetch((url, init) => {
      if (url.endsWith('/api/v1/mcp/servers') && (!init?.method || init.method === 'GET')) {
        return jsonResponse(servers)
      }
      if (url.endsWith('/api/v1/mcp/servers') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        const created: McpServer = {
          ...sampleMcpServer,
          id: 'mcp-2',
          name: body.name,
          transport: body.transport,
          url: body.url ?? null,
          has_headers: Boolean(body.headers),
          has_env: Boolean(body.env),
          tool_count: 0,
        }
        servers = [...servers, created]
        return jsonResponse(created, 201)
      }
      if (url.endsWith('/api/v1/mcp/servers/mcp-1/refresh') && init?.method === 'POST') {
        return jsonResponse({ ...sampleMcpServer, tool_count: 1 })
      }
      if (url.endsWith('/api/v1/mcp/servers/mcp-1/tools')) {
        return jsonResponse([sampleMcpTool])
      }
      return undefined
    })

    wrap(<McpPage />, ['/mcp'])
    expect(await screen.findByText('GitHub MCP')).toBeInTheDocument()
    expect(screen.getByText('Headers set')).toBeInTheDocument()

    // Refresh tools & inspect cached tools
    await user.click(screen.getByRole('button', { name: /Refresh Tools/i }))
    expect(await screen.findByText('list_issues')).toBeInTheDocument()
    expect(screen.getByText('mcp__github__list_issues')).toBeInTheDocument()

    // Open Add Server modal — Admin sees stdio option
    await user.click(screen.getByRole('button', { name: /Add Server/i }))
    const transportSelect = screen.getByLabelText('Transport')
    expect(within(transportSelect).getByRole('option', { name: /stdio/i })).toBeInTheDocument()

    await user.type(screen.getByLabelText('Server Name'), 'Docs MCP')
    await user.type(screen.getByLabelText('Server URL'), 'https://docs.example.com/mcp')
    await user.click(screen.getByRole('button', { name: 'Add' }))
    await user.type(screen.getByLabelText('HTTP Headers key 1'), 'Authorization')
    await user.type(screen.getByLabelText('HTTP Headers value 1'), 'Bearer secret')
    await user.click(screen.getByRole('button', { name: 'Register Server' }))

    expect(await screen.findByText('Docs MCP')).toBeInTheDocument()
    const postCall = fetchMock.mock.calls.find(
      ([u, i]) => String(u).endsWith('/api/v1/mcp/servers') && i?.method === 'POST',
    )
    expect(postCall).toBeTruthy()
    expect(JSON.parse(String(postCall?.[1]?.body)).headers).toEqual({
      Authorization: 'Bearer secret',
    })
  })

  it('hides stdio transport from non-admin users', async () => {
    const user = userEvent.setup()
    useAuthStore.setState({ user: standardUser, accessToken: 'tok' })
    mockCommonFetch(() => undefined)

    wrap(<McpPage />, ['/mcp'])
    await user.click(await screen.findByRole('button', { name: /Add Server/i }))
    const transportSelect = screen.getByLabelText('Transport')
    expect(within(transportSelect).queryByRole('option', { name: /stdio/i })).not.toBeInTheDocument()
  })
})

describe('BotsPage & AdminPage M2 updates', () => {
  it('shows auto_all warning and MCP server multi-select in BotsPage', async () => {
    const user = userEvent.setup()
    const fetchMock = mockCommonFetch((url, init) => {
      if (url.endsWith('/api/v1/bots/b-1') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body))
        return jsonResponse({ ...sampleBot, ...body })
      }
      return undefined
    })

    wrap(<BotsPage />, ['/bots'])
    await user.click(await screen.findByRole('button', { name: /Edit/i }))

    await user.selectOptions(screen.getByLabelText('Execution Policy'), 'auto_all')
    expect(screen.getByText(/without asking for your confirmation/i)).toBeInTheDocument()

    const mcpCheckbox = await screen.findByRole('checkbox', { name: /GitHub MCP/i })
    await user.click(mcpCheckbox)
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => {
      const patchCall = fetchMock.mock.calls.find(
        ([u, i]) => String(u).endsWith('/api/v1/bots/b-1') && i?.method === 'PATCH',
      )
      expect(patchCall).toBeTruthy()
      const payload = JSON.parse(String(patchCall?.[1]?.body))
      expect(payload.execution_policy).toBe('auto_all')
      expect(payload.enabled_tools.mcp_server_ids).toEqual(['mcp-1'])
    })
  })

  it('saves M2 web search, sandbox limits, and memory injection budget in AdminPage', async () => {
    const user = userEvent.setup()
    const fetchMock = mockCommonFetch((url, init) => {
      if (url.endsWith('/api/v1/admin/users')) return jsonResponse([adminUser])
      if (url.endsWith('/api/v1/admin/health')) return jsonResponse({ status: 'ok', db: 'ok', redis: 'ok' })
      if (url.endsWith('/api/v1/admin/settings') && (!init?.method || init.method === 'GET')) {
        return jsonResponse(sampleAdminSettings)
      }
      if (url.endsWith('/api/v1/admin/settings') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body))
        return jsonResponse({ ...sampleAdminSettings, ...body })
      }
      return undefined
    })

    wrap(<AdminPage />, ['/admin'])
    expect(await screen.findByText('tvly-...1234')).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Search backend'), 'tavily')
    const memBudget = screen.getByLabelText('Memory injection budget')
    await user.clear(memBudget)
    await user.type(memBudget, '15')
    await user.click(screen.getByRole('button', { name: 'Save Settings' }))

    await waitFor(() => {
      const patchCall = fetchMock.mock.calls.find(
        ([u, i]) => String(u).endsWith('/api/v1/admin/settings') && i?.method === 'PATCH',
      )
      expect(patchCall).toBeTruthy()
      const payload = JSON.parse(String(patchCall?.[1]?.body))
      expect(payload.web_search_backend).toBe('tavily')
      expect(payload.memory_injection_budget).toBe(15)
      expect(payload.sandbox_cpu_limit).toBe(1)
      expect(payload.sandbox_memory_mb).toBe(512)
      expect(payload.sandbox_timeout_seconds).toBe(60)
      expect(payload.web_search_api_key).toBeUndefined()
    })
  })
})
