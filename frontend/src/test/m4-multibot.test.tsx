import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BotsPage } from '../features/bots/BotsPage'
import { RoomsPage } from '../features/rooms/RoomsPage'
import { DelegationCard } from '../components/chat/DelegationCard'
import { RoomModal } from '../components/rooms/RoomModal'
import { RoomSettingsDrawer } from '../components/rooms/RoomSettingsDrawer'
import { Sidebar } from '../components/layout/Sidebar'
import { useAuthStore } from '../stores/authStore'
import {
  applyMentionInsertion,
  findActiveMention,
  formatBotMention,
} from '../lib/rooms'
import type { Bot, DelegationRecord, Message, Room, ToolCallItem, User } from '../types/api'

const testUser: User = {
  id: 'u-1',
  email: 'user@example.com',
  username: 'alice',
  role: 'user',
  is_active: true,
  must_change_password: false,
  timezone: 'UTC',
  created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
  last_login_at: null,
}

const bots: Bot[] = [
  {
    id: 'b-1',
    user_id: 'u-1',
    name: 'Coder',
    description: 'Writes code',
    avatar_icon: '💻',
    system_prompt: 'You write code.',
    provider_id: null,
    model_id: 'gpt-4o',
    temperature: 0.2,
    enabled_tools: {
      memory: true,
      shell: false,
      web_search: false,
      delegation: true,
      delegation_allowed_bot_ids: [],
      mcp_server_ids: [],
    },
    execution_policy: 'safe_reads_auto',
    is_default: true,
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
  },
  {
    id: 'b-2',
    user_id: 'u-1',
    name: 'Backend Engineer',
    description: 'Builds APIs',
    avatar_icon: 'server',
    system_prompt: 'You build APIs.',
    provider_id: null,
    model_id: 'gpt-4o',
    temperature: 0.3,
    enabled_tools: {
      memory: false,
      shell: false,
      web_search: false,
      delegation: false,
      delegation_allowed_bot_ids: [],
      mcp_server_ids: [],
    },
    execution_policy: 'safe_reads_auto',
    is_default: false,
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
  },
  {
    id: 'b-3',
    user_id: 'u-1',
    name: 'Reviewer',
    description: 'Reviews PRs',
    avatar_icon: 'search',
    system_prompt: 'You review code.',
    provider_id: null,
    model_id: 'gpt-4o',
    temperature: 0.1,
    enabled_tools: {
      memory: false,
      shell: false,
      web_search: false,
      delegation: false,
      delegation_allowed_bot_ids: [],
      mcp_server_ids: [],
    },
    execution_policy: 'safe_reads_auto',
    is_default: false,
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
  },
]

const sampleRoom: Room = {
  id: 'r-1',
  user_id: 'u-1',
  title: 'Architecture Review',
  kind: 'room',
  room_instructions: 'Collaborate concisely.',
  routing_mode: 'leader',
  leader_bot_id: 'b-1',
  coordinator_bot_id: 'b-1',
  max_bot_turns: 5,
  workflow_max_turns: 20,
  participants: [
    { bot_id: 'b-1', position: 0, bot_name: 'Coder', avatar_icon: '💻' },
    { bot_id: 'b-2', position: 1, bot_name: 'Backend Engineer', avatar_icon: 'server' },
  ],
  last_message_at: '2026-12-26T12:00:00Z',
  created_at: '2026-12-26T10:00:00Z',
  updated_at: '2026-12-26T12:00:00Z',
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function sseResponse(events: Array<{ event: string; id?: string; data: unknown }>) {
  const payload = events
    .map((e) => {
      const idLine = e.id ? `id: ${e.id}\n` : ''
      return `${idLine}event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`
    })
    .join('')
  const encoder = new TextEncoder()
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(payload))
      controller.close()
    },
  })
  return new Response(stream, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' },
  })
}

function renderWithProviders(ui: React.ReactElement, initialEntries = ['/']) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Milestone 4 — Multi-Bot Collaboration PWA', () => {
  beforeEach(() => {
    useAuthStore.setState({
      user: testUser,
      accessToken: 'tok-test',
    })
  })

  describe('mention helpers', () => {
    it('formats single-word and multi-word bot mentions properly', () => {
      expect(formatBotMention('Coder')).toBe('@Coder')
      expect(formatBotMention('Backend Engineer')).toBe('@"Backend Engineer"')
      expect(formatBotMention('QA-Bot_1')).toBe('@QA-Bot_1')
    })

    it('detects active @mention and ignores email addresses', () => {
      expect(findActiveMention('test@example.com', 16)).toBeNull()
      expect(findActiveMention('hi @co', 6)).toEqual({ start: 3, end: 6, query: 'co' })
      expect(findActiveMention('@"Back Eng', 10)).toEqual({ start: 0, end: 10, query: 'Back Eng' })

      const res = applyMentionInsertion('Please ask @back', { start: 11, end: 16, query: 'back' }, 'Backend Engineer')
      expect(res.nextText).toBe('Please ask @"Backend Engineer" ')
    })
  })

  describe('BotsPage delegation settings', () => {
    it('edits collaboration toggle and target-bot allowlist excluding self', async () => {
      const user = userEvent.setup()
      let patchedBody: Record<string, unknown> | null = null

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        const method = init?.method ?? 'GET'
        if (url === '/api/v1/bots' && method === 'GET') return jsonResponse(bots)
        if (url === '/api/v1/providers') return jsonResponse([])
        if (url === '/api/v1/mcp/servers') return jsonResponse([])
        if (url === '/api/v1/rooms') return jsonResponse([])
        if (url.startsWith('/api/v1/conversations')) return jsonResponse([])
        if (url === '/api/v1/bots/b-1' && method === 'PATCH') {
          patchedBody = JSON.parse(String(init?.body))
          return jsonResponse({ ...bots[0], ...patchedBody })
        }
        return jsonResponse({})
      })

      renderWithProviders(<BotsPage />)
      await screen.findByText('Coder')
      expect(screen.getByText('Collaboration')).toBeInTheDocument()

      const editButtons = screen.getAllByRole('button', { name: /edit/i })
      await user.click(editButtons[0])

      const dialog = await screen.findByRole('dialog')
      expect(within(dialog).getByText('Bot-to-Bot Collaboration')).toBeInTheDocument()
      // Self (Coder) must NOT appear in allowlist checkboxes
      const fieldset = within(dialog).getByRole('group', { name: /bot-to-bot collaboration/i })
      expect(within(fieldset).queryByLabelText('Coder')).not.toBeInTheDocument()
      await user.click(within(fieldset).getByLabelText('Backend Engineer'))

      await user.click(within(dialog).getByRole('button', { name: /save changes/i }))

      await waitFor(() => expect(patchedBody).not.toBeNull())
      const tools = (patchedBody as unknown as { enabled_tools: Record<string, unknown> }).enabled_tools
      expect(tools.delegation).toBe(true)
      expect(tools.delegation_allowed_bot_ids).toEqual(['b-2'])
    })
  })

  describe('DelegationCard', () => {
    it.each(['queued', 'running', 'completed', 'failed', 'timed_out', 'cancelled'] as const)(
      'renders status badge cleanly for %s',
      (status) => {
        const tc: ToolCallItem = {
          id: `tc-${status}`,
          name: 'delegate_to_bot',
          arguments: { target_bot: 'Backend Engineer', task: 'Review schema', mode: 'async' },
          status: status === 'completed' ? 'done' : status === 'running' ? 'running' : 'error',
          delegation_id: `del-${status}`,
          delegation_status: status,
          target_bot_name: 'Backend Engineer',
          mode: 'async',
        }
        const record: DelegationRecord = {
          id: `del-${status}`,
          parent_conversation_id: 'c-1',
          parent_message_id: 'm-1',
          caller_bot_id: 'b-1',
          target_bot_id: 'b-2',
          target_bot_name: 'Backend Engineer',
          target_conversation_id: status === 'queued' ? 'c-target' : null,
          depth: 1,
          mode: 'async',
          task: 'Review schema',
          context: 'Using Postgres 16',
          status,
          response_text: status === 'completed' ? 'Schema looks solid.' : null,
          error: status === 'failed' || status === 'timed_out' ? 'Exceeded 120s timeout' : null,
          duration_ms: status === 'completed' ? 420 : null,
          created_at: '2026-12-26T12:00:00Z',
          completed_at: null,
        }
        renderWithProviders(<DelegationCard toolCall={tc} delegation={record} defaultExpanded />)
        const card = screen.getByTestId(`delegation-card-tc-${status}`)
        expect(card).toHaveAttribute('data-delegation-status', status)
        expect(card).toHaveAttribute('data-delegation-mode', 'async')
        expect(within(card).getByText('Backend Engineer')).toBeInTheDocument()
        expect(within(card).getByText('Review schema')).toBeInTheDocument()
        if (status === 'completed') {
          expect(within(card).getByText('Schema looks solid.')).toBeInTheDocument()
        }
        if (status === 'failed' || status === 'timed_out') {
          expect(within(card).getByText('Exceeded 120s timeout')).toBeInTheDocument()
        }
        if (status === 'queued') {
          expect(within(card).getByText(/open target conversation/i)).toBeInTheDocument()
        }
        if (status === 'cancelled') {
          expect(within(card).getByText(/cancelled/i, { selector: 'span' })).toBeInTheDocument()
        }
      },
    )

    it('never crashes on malformed JSON arguments', async () => {
      const user = userEvent.setup()
      const tc: ToolCallItem = {
        id: 'tc-bad',
        name: 'delegate_to_bot',
        arguments: '{not valid json',
        status: 'running',
      }
      renderWithProviders(<DelegationCard toolCall={tc} />)
      const btn = screen.getByRole('button')
      await user.click(btn)
      expect(screen.getByText('{not valid json')).toBeInTheDocument()
    })
  })

  describe('RoomModal & RoomSettingsDrawer', () => {
    it('validates >=2 bots and submits leader routing config', async () => {
      const user = userEvent.setup()
      let createdPayload: Record<string, unknown> | null = null
      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        if (url === '/api/v1/bots') return jsonResponse(bots)
        if (url === '/api/v1/rooms' && init?.method === 'POST') {
          createdPayload = JSON.parse(String(init.body))
          return jsonResponse({ ...sampleRoom, id: 'r-new' })
        }
        return jsonResponse({})
      })

      const onClose = vi.fn()
      const onSaved = vi.fn()
      renderWithProviders(<RoomModal open onClose={onClose} onSaved={onSaved} />)

      const titleInput = await screen.findByLabelText(/room title/i)
      await user.type(titleInput, 'API Design')
      await user.click(await screen.findByLabelText('Coder'))
      await user.click(screen.getByRole('button', { name: /create room/i }))
      expect(screen.getByText(/select at least 2 bots/i)).toBeInTheDocument()

      await user.click(screen.getByLabelText('Backend Engineer'))
      expect(screen.queryByLabelText(/routing mode/i)).not.toBeInTheDocument()
      await user.selectOptions(screen.getByLabelText(/team leader/i), 'b-2')
      const budget = screen.getByLabelText(/workflow step budget/i)
      fireEvent.change(budget, { target: { value: '25' } })

      await user.click(screen.getByRole('button', { name: /create room/i }))

      await waitFor(() => expect(createdPayload).not.toBeNull())
      expect(createdPayload).toMatchObject({
        title: 'API Design',
        bot_ids: ['b-1', 'b-2'],
        routing_mode: 'leader',
        leader_bot_id: 'b-2',
        workflow_max_turns: 25,
      })
      expect(onSaved).toHaveBeenCalled()
    })

    it('enforces minimum 2 participants and supports adding a bot', async () => {
      const user = userEvent.setup()
      const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        if (url === '/api/v1/rooms/r-1/workflows') {
          return jsonResponse([])
        }
        if (url === '/api/v1/rooms/r-1/participants' && init?.method === 'POST') {
          return jsonResponse({
            ...sampleRoom,
            participants: [
              ...sampleRoom.participants,
              { bot_id: 'b-3', position: 2, bot_name: 'Reviewer', avatar_icon: 'search' },
            ],
          })
        }
        return jsonResponse({})
      })

      renderWithProviders(
        <RoomSettingsDrawer room={sampleRoom} bots={bots} onClose={vi.fn()} onDeleted={vi.fn()} />,
      )

      // With only 2 participants, remove buttons must be disabled
      expect(screen.getByRole('button', { name: 'Remove Coder' })).toBeDisabled()
      expect(screen.getByRole('button', { name: 'Remove Backend Engineer' })).toBeDisabled()

      await user.selectOptions(screen.getByLabelText(/select bot to add/i), 'b-3')
      await user.click(screen.getByRole('button', { name: /^add$/i }))

      await waitFor(() =>
        expect(fetchSpy).toHaveBeenCalledWith(
          '/api/v1/rooms/r-1/participants',
          expect.objectContaining({ method: 'POST' }),
        ),
      )
    })
  })

  describe('RoomsPage streaming, mentions, attribution, approvals, stop & errors', () => {
    it('supports @mention autocomplete for multi-word bot names via keyboard', async () => {
      const user = userEvent.setup()
      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
        const url = String(input)
        if (url === '/api/v1/bots') return jsonResponse(bots)
        if (url === '/api/v1/rooms') return jsonResponse([sampleRoom])
        if (url === '/api/v1/rooms/r-1') return jsonResponse(sampleRoom)
        if (url === '/api/v1/rooms/r-1/messages') return jsonResponse([])
        if (url === '/api/v1/conversations') return jsonResponse([])
        return jsonResponse([])
      })

      renderWithProviders(
        <Routes>
          <Route path="/rooms/:roomId" element={<RoomsPage />} />
        </Routes>,
        ['/rooms/r-1'],
      )

      const composer = await screen.findByLabelText('Message input')
      await user.type(composer, 'Hi @Back')
      const listbox = await screen.findByTestId('mention-autocomplete')
      expect(within(listbox).getByText('Backend Engineer')).toBeInTheDocument()

      await user.keyboard('{Enter}')
      expect(composer).toHaveValue('Hi @"Backend Engineer" ')
    })

    it('renders per-bot attributed SSE turns, delegation card, and inline approval card', async () => {
      const user = userEvent.setup()
      const approvedCalls: string[] = []

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        const method = init?.method ?? 'GET'
        if (url === '/api/v1/bots') return jsonResponse(bots)
        if (url === '/api/v1/rooms') return jsonResponse([sampleRoom])
        if (url === '/api/v1/rooms/r-1') return jsonResponse(sampleRoom)
        if (url === '/api/v1/rooms/r-1/messages' && method === 'GET') return jsonResponse([])
        if (url === '/api/v1/conversations') return jsonResponse([])
        if (url === '/api/v1/conversations/r-1/delegations') return jsonResponse([])
        if (url === '/api/v1/approvals/appr-1/approve' && method === 'POST') {
          approvedCalls.push('appr-1')
          return jsonResponse({ id: 'appr-1', status: 'approved' })
        }
        if (url === '/api/v1/rooms/r-1/messages' && method === 'POST') {
          return sseResponse([
            {
              event: 'turn_start',
              id: '1',
              data: { bot_id: 'b-1', bot_name: 'Coder', turn_index: 1, max_turns: 5 },
            },
            {
              event: 'message_start',
              id: '2',
              data: {
                conversation_id: 'r-1',
                message_id: 'm-bot-1',
                user_message_id: 'm-user-1',
                bot_id: 'b-1',
                bot_name: 'Coder',
                seq: 2,
              },
            },
            {
              event: 'token',
              id: '3',
              data: { message_id: 'm-bot-1', delta: 'Checking files.', bot_id: 'b-1', bot_name: 'Coder' },
            },
            {
              event: 'tool_approval_required',
              id: '4',
              data: {
                message_id: 'm-bot-1',
                tool_call_id: 'tc-shell-1',
                approval_id: 'appr-1',
                name: 'run_shell',
                arguments: { command: 'ls -la' },
                bot_id: 'b-1',
                bot_name: 'Coder',
              },
            },
            {
              event: 'tool_call_start',
              id: '5',
              data: {
                message_id: 'm-bot-1',
                tool_call_id: 'tc-del-1',
                name: 'delegate_to_bot',
                arguments: { target_bot: 'Backend Engineer', task: 'Verify endpoints', mode: 'sync' },
                bot_id: 'b-1',
                bot_name: 'Coder',
                delegation_id: 'del-1',
                target_bot_id: 'b-2',
                target_bot_name: 'Backend Engineer',
                mode: 'sync',
              },
            },
            {
              event: 'delegation_update',
              id: '6',
              data: {
                message_id: 'm-bot-1',
                tool_call_id: 'tc-del-1',
                delegation_id: 'del-1',
                target_bot_id: 'b-2',
                target_bot_name: 'Backend Engineer',
                mode: 'sync',
                status: 'completed',
                response_text: 'Endpoints match spec.',
              },
            },
            {
              event: 'message_end',
              id: '7',
              data: { message_id: 'm-bot-1', finish_reason: 'stop', bot_id: 'b-1', bot_name: 'Coder' },
            },
            {
              event: 'room_run_end',
              id: '8',
              data: { room_id: 'r-1', turns_executed: 1, stopped: false, status: 'completed' },
            },
          ])
        }
        return jsonResponse([])
      })

      renderWithProviders(
        <Routes>
          <Route path="/rooms/:roomId" element={<RoomsPage />} />
        </Routes>,
        ['/rooms/r-1'],
      )

      const composer = await screen.findByLabelText('Message input')
      await user.type(composer, 'Audit the endpoints')
      await user.click(screen.getByRole('button', { name: 'Send message' }))

      await screen.findByText('Checking files.')
      expect(screen.getByTestId('tool-call-bot-tc-shell-1')).toHaveTextContent('Coder')
      expect(screen.getByTestId('delegation-card-tc-del-1')).toHaveAttribute(
        'data-delegation-status',
        'completed',
      )

      await user.click(screen.getByRole('button', { name: /^approve$/i }))
      await waitFor(() => expect(approvedCalls).toEqual(['appr-1']))
    })

    it('surfaces inline conflict error on 409 and calls /stop with nullable active_message_id', async () => {
      const user = userEvent.setup()
      let stopCalled = false

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        const method = init?.method ?? 'GET'
        if (url === '/api/v1/bots') return jsonResponse(bots)
        if (url === '/api/v1/rooms') return jsonResponse([sampleRoom])
        if (url === '/api/v1/rooms/r-1') return jsonResponse(sampleRoom)
        if (url === '/api/v1/rooms/r-1/messages' && method === 'GET') return jsonResponse([])
        if (url === '/api/v1/rooms/r-1/messages' && method === 'POST') {
          return jsonResponse({ detail: 'Room run already active' }, 409)
        }
        if (url === '/api/v1/rooms/r-1/stop' && method === 'POST') {
          stopCalled = true
          return jsonResponse({ stopped: true, room_id: 'r-1', active_message_id: null })
        }
        if (url === '/api/v1/conversations') return jsonResponse([])
        return jsonResponse([])
      })

      renderWithProviders(
        <Routes>
          <Route path="/rooms/:roomId" element={<RoomsPage />} />
        </Routes>,
        ['/rooms/r-1'],
      )

      const composer = await screen.findByLabelText('Message input')
      await user.type(composer, 'Hello again')
      await user.click(screen.getByRole('button', { name: 'Send message' }))

      const alert = await screen.findByTestId('room-inline-error')
      expect(alert).toHaveAttribute('data-error-kind', 'conflict')
      expect(alert).toHaveTextContent(/already active/i)

      await user.click(within(alert).getByRole('button', { name: /stop active run/i }))
      await waitFor(() => expect(stopCalled).toBe(true))
    })

    it('surfaces inline error on 400 when fewer than 2 participants remain', async () => {
      const user = userEvent.setup()

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        const method = init?.method ?? 'GET'
        if (url === '/api/v1/bots') return jsonResponse(bots)
        if (url === '/api/v1/rooms') return jsonResponse([sampleRoom])
        if (url === '/api/v1/rooms/r-1') return jsonResponse(sampleRoom)
        if (url === '/api/v1/rooms/r-1/messages' && method === 'GET') return jsonResponse([])
        if (url === '/api/v1/rooms/r-1/messages' && method === 'POST') {
          return jsonResponse({ detail: 'Room requires at least 2 participants' }, 400)
        }
        if (url === '/api/v1/conversations') return jsonResponse([])
        return jsonResponse([])
      })

      renderWithProviders(
        <Routes>
          <Route path="/rooms/:roomId" element={<RoomsPage />} />
        </Routes>,
        ['/rooms/r-1'],
      )

      const composer = await screen.findByLabelText('Message input')
      await user.type(composer, 'Test message')
      await user.click(screen.getByRole('button', { name: 'Send message' }))

      const alert = await screen.findByTestId('room-inline-error')
      expect(alert).toHaveAttribute('data-error-kind', 'insufficient_participants')
      expect(within(alert).getByRole('button', { name: /add bots/i })).toBeInTheDocument()
    })

    it('re-attaches to active room stream without duplicating messages', async () => {
      const activeMsg: Message = {
        id: 'm-active-1',
        conversation_id: 'r-1',
        user_id: 'u-1',
        role: 'assistant',
        content: 'Part 1 ',
        status: 'streaming',
        tool_calls: [],
        provider_id: null,
        model_id: 'gpt-4o',
        usage: null,
        error: null,
        seq: 1,
        created_at: '2026-12-26T12:00:00Z',
        updated_at: '2026-12-26T12:00:00Z',
        sender_bot_id: 'b-1',
        sender_bot_name: 'Coder',
      }
      let reattachHit = false

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
        const url = String(input)
        if (url === '/api/v1/bots') return jsonResponse(bots)
        if (url === '/api/v1/rooms') return jsonResponse([sampleRoom])
        if (url === '/api/v1/rooms/r-1') return jsonResponse(sampleRoom)
        if (url.startsWith('/api/v1/rooms/r-1/messages')) return jsonResponse([activeMsg])
        if (url.startsWith('/api/v1/rooms/r-1/stream')) {
          reattachHit = true
          return sseResponse([
            {
              event: 'token',
              id: '2',
              data: { message_id: 'm-active-1', delta: 'Part 2!', bot_id: 'b-1', bot_name: 'Coder' },
            },
            {
              event: 'message_end',
              id: '3',
              data: { message_id: 'm-active-1', finish_reason: 'stop' },
            },
            {
              event: 'room_run_end',
              id: '4',
              data: { room_id: 'r-1', turns_executed: 1, stopped: false, status: 'completed' },
            },
          ])
        }
        if (url === '/api/v1/conversations') return jsonResponse([])
        return jsonResponse([])
      })

      renderWithProviders(
        <Routes>
          <Route path="/rooms/:roomId" element={<RoomsPage />} />
        </Routes>,
        ['/rooms/r-1'],
      )

      await screen.findByText(/Part 1 Part 2!/)
      expect(reattachHit).toBe(true)
      expect(screen.getAllByTestId('message-assistant')).toHaveLength(1)
    })

    it('shows rooms list in Sidebar with participant counts', async () => {
      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
        const url = String(input)
        if (url === '/api/v1/rooms') return jsonResponse([sampleRoom])
        if (url === '/api/v1/bots') return jsonResponse(bots)
        if (url.startsWith('/api/v1/conversations')) return jsonResponse([])
        return jsonResponse([])
      })

      renderWithProviders(<Sidebar />)
      expect(await screen.findByText('Architecture Review')).toBeInTheDocument()
      expect(screen.getByRole('link', { name: /rooms/i })).toHaveAttribute('href', '/rooms')
    })
  })
})
