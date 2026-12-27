import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { useAuthStore } from '../stores/authStore'
import { BotsPage } from '../features/bots/BotsPage'
import { RoomsPage } from '../features/rooms/RoomsPage'
import { ChatPage } from '../features/chat/ChatPage'
import { RoomSettingsDrawer } from '../components/rooms/RoomSettingsDrawer'
import { MessageBubble } from '../components/chat/MessageBubble'
import type { Bot, Conversation, Message, Room, Workflow } from '../types/api'

const sampleUser = {
  id: 'u-1',
  email: 'dev@example.com',
  username: 'dev',
  role: 'user' as const,
  is_active: true,
  must_change_password: false,
  timezone: 'UTC',
  created_at: '2026-12-27T00:00:00Z',
  updated_at: '2026-12-27T00:00:00Z',
  last_login_at: null,
}

const defaultBot: Bot = {
  id: 'b-default',
  user_id: 'u-1',
  name: 'AnyBot Chief',
  description: 'Default orchestrator bot',
  avatar_icon: 'bot',
  system_prompt: 'You manage all bots and teams.',
  provider_id: null,
  model_id: 'gpt-4o',
  temperature: 0.3,
  enabled_tools: { memory: true, shell: false, web_search: false, mcp_server_ids: [] },
  execution_policy: 'safe_reads_auto',
  is_default: true,
  created_at: '2026-12-27T00:00:00Z',
  updated_at: '2026-12-27T00:00:00Z',
}

const coderBot: Bot = {
  id: 'b-1',
  user_id: 'u-1',
  name: 'Coder',
  description: 'Implements features',
  avatar_icon: 'code',
  system_prompt: 'You write clean code.',
  provider_id: null,
  model_id: 'gpt-4o',
  temperature: 0.2,
  enabled_tools: { memory: true, shell: false, web_search: false, mcp_server_ids: [] },
  execution_policy: 'safe_reads_auto',
  is_default: false,
  created_at: '2026-12-27T00:00:00Z',
  updated_at: '2026-12-27T00:00:00Z',
}

const reviewerBot: Bot = {
  id: 'b-2',
  user_id: 'u-1',
  name: 'Reviewer',
  description: 'Reviews architecture and PRs',
  avatar_icon: 'search',
  system_prompt: 'You review carefully.',
  provider_id: null,
  model_id: 'gpt-4o',
  temperature: 0.2,
  enabled_tools: { memory: true, shell: false, web_search: false, mcp_server_ids: [] },
  execution_policy: 'safe_reads_auto',
  is_default: false,
  created_at: '2026-12-27T00:00:00Z',
  updated_at: '2026-12-27T00:00:00Z',
}

const allBots: Bot[] = [defaultBot, coderBot, reviewerBot]

const sampleRoom: Room = {
  id: 'r-1',
  user_id: 'u-1',
  title: 'Engineering Squad',
  kind: 'room',
  room_instructions: 'Ship high-quality features.',
  routing_mode: 'leader',
  leader_bot_id: 'b-default',
  coordinator_bot_id: 'b-default',
  max_bot_turns: 5,
  workflow_max_turns: 20,
  default_workflow_id: 'wf-1',
  participants: [
    { bot_id: 'b-default', position: 0, bot_name: 'AnyBot Chief', avatar_icon: 'bot' },
    { bot_id: 'b-1', position: 1, bot_name: 'Coder', avatar_icon: 'code' },
    { bot_id: 'b-2', position: 2, bot_name: 'Reviewer', avatar_icon: 'search' },
  ],
  last_message_at: '2026-12-27T12:00:00Z',
  created_at: '2026-12-27T10:00:00Z',
  updated_at: '2026-12-27T12:00:00Z',
}

const sampleWorkflow: Workflow = {
  id: 'wf-1',
  user_id: 'u-1',
  room_id: 'r-1',
  name: 'Build & Review',
  description: 'Parallel research then code review',
  rules: 'Be concise and cite files.',
  is_default: true,
  steps: [
    {
      id: 'st-1',
      title: 'Research',
      bot_ids: ['b-1', 'b-2'],
      instructions: 'Investigate in parallel.',
      mode: 'parallel',
    },
    {
      id: 'st-2',
      title: 'Implementation',
      bot_ids: ['b-1'],
      instructions: 'Implement the solution.',
      mode: 'sequential',
    },
  ],
  created_at: '2026-12-27T10:00:00Z',
  updated_at: '2026-12-27T10:00:00Z',
}

const sampleConversation: Conversation = {
  id: 'c-default',
  user_id: 'u-1',
  bot_id: 'b-default',
  title: 'Workspace Setup',
  provider_id_override: null,
  model_id_override: null,
  is_archived: false,
  kind: 'chat',
  last_message_at: '2026-12-27T12:00:00Z',
  created_at: '2026-12-27T10:00:00Z',
  updated_at: '2026-12-27T12:00:00Z',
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
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return {
    qc,
    ...render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
      </QueryClientProvider>,
    ),
  }
}

describe('Milestone 5 — Default Bot, Teams & Workflows PWA', () => {
  beforeEach(() => {
    useAuthStore.setState({
      accessToken: 'tok-m5',
      user: sampleUser,
      initialized: true,
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  describe('Default Bot badge and hidden delete action', () => {
    it('shows Default badge and hides Delete button for the default bot while keeping Delete for ordinary bots', async () => {
      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
        const url = String(input)
        if (url === '/api/v1/bots') return jsonResponse(allBots)
        if (url === '/api/v1/providers') return jsonResponse([])
        if (url === '/api/v1/mcp/servers') return jsonResponse([])
        if (url === '/api/v1/rooms') return jsonResponse([])
        if (url === '/api/v1/conversations') return jsonResponse([])
        return jsonResponse([])
      })

      renderWithProviders(<BotsPage />)

      expect(await screen.findByText('AnyBot Chief')).toBeInTheDocument()
      expect(screen.getByTestId('default-bot-badge')).toHaveTextContent('Default')
      expect(screen.queryByRole('button', { name: /delete anybot chief/i })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /delete coder/i })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: /delete reviewer/i })).toBeInTheDocument()
    })
  })

  describe('RoomSettingsDrawer — Leader picker & Workflow CRUD', () => {
    it('shows Leader badge, replaces routing selector with Team leader picker, and updates leader', async () => {
      const user = userEvent.setup()
      let patchBody: Record<string, unknown> | null = null

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        if (url === '/api/v1/rooms/r-1/workflows') return jsonResponse([sampleWorkflow])
        if (url === '/api/v1/rooms/r-1' && init?.method === 'PATCH') {
          patchBody = JSON.parse(String(init.body))
          return jsonResponse({
            ...sampleRoom,
            leader_bot_id: 'b-1',
            coordinator_bot_id: 'b-1',
          })
        }
        return jsonResponse({})
      })

      renderWithProviders(
        <RoomSettingsDrawer
          room={sampleRoom}
          bots={allBots}
          onClose={vi.fn()}
          onDeleted={vi.fn()}
        />,
      )

      const defaultParticipant = screen.getByTestId('room-participant-b-default')
      expect(within(defaultParticipant).getByText('Leader')).toBeInTheDocument()
      expect(screen.queryByLabelText(/routing mode/i)).not.toBeInTheDocument()

      await user.selectOptions(screen.getByLabelText(/team leader/i), 'b-1')
      await user.click(screen.getByRole('button', { name: /save settings/i }))

      await waitFor(() => expect(patchBody).not.toBeNull())
      expect(patchBody).toMatchObject({
        routing_mode: 'leader',
        leader_bot_id: 'b-1',
        workflow_max_turns: 20,
      })
    })

    it('lists, creates (with ordered sequential/parallel steps), edits, and deletes workflows', async () => {
      const user = userEvent.setup()
      let workflows: Workflow[] = [sampleWorkflow]
      let createdBody: Record<string, unknown> | null = null
      let updatedBody: Record<string, unknown> | null = null
      let deletedId: string | null = null

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        if (url === '/api/v1/rooms/r-1/workflows' && (!init?.method || init.method === 'GET')) {
          return jsonResponse(workflows)
        }
        if (url === '/api/v1/rooms/r-1/workflows' && init?.method === 'POST') {
          createdBody = JSON.parse(String(init.body))
          const created: Workflow = {
            id: 'wf-2',
            user_id: 'u-1',
            room_id: 'r-1',
            name: String(createdBody?.name ?? ''),
            description: String(createdBody?.description ?? ''),
            rules: String(createdBody?.rules ?? ''),
            is_default: Boolean(createdBody?.is_default),
            steps: (createdBody?.steps as Workflow['steps']) ?? [],
            created_at: '2026-12-27T12:00:00Z',
            updated_at: '2026-12-27T12:00:00Z',
          }
          workflows = [...workflows, created]
          return jsonResponse(created, 201)
        }
        if (url === '/api/v1/workflows/wf-1' && init?.method === 'PATCH') {
          updatedBody = JSON.parse(String(init.body))
          workflows = workflows.map((w) =>
            w.id === 'wf-1' ? { ...w, name: String(updatedBody?.name ?? w.name) } : w,
          )
          return jsonResponse(workflows[0])
        }
        if (url === '/api/v1/workflows/wf-1' && init?.method === 'DELETE') {
          deletedId = 'wf-1'
          workflows = workflows.filter((w) => w.id !== 'wf-1')
          return new Response(null, { status: 204 })
        }
        return jsonResponse({})
      })

      renderWithProviders(
        <RoomSettingsDrawer
          room={sampleRoom}
          bots={allBots}
          onClose={vi.fn()}
          onDeleted={vi.fn()}
        />,
      )

      // Existing workflow rendered with steps
      const wfItem = await screen.findByTestId('workflow-item-wf-1')
      expect(within(wfItem).getByText('Build & Review')).toBeInTheDocument()
      expect(within(wfItem).getByText('Default')).toBeInTheDocument()
      expect(within(wfItem).getByText('parallel')).toBeInTheDocument()
      expect(within(wfItem).getByText('sequential')).toBeInTheDocument()

      // Create new workflow with 2 ordered steps (parallel + sequential)
      await user.click(screen.getByRole('button', { name: /^new$/i }))
      await user.type(screen.getByLabelText(/workflow name/i), 'Release Checklist')
      await user.type(screen.getByLabelText(/when to use it/i), 'Before every release')
      await user.type(screen.getByLabelText(/step title/i), 'Audit')
      await user.selectOptions(screen.getByLabelText(/execution mode/i), 'parallel')
      await user.click(screen.getByLabelText('Step 1 bot Coder'))

      await user.click(screen.getByRole('button', { name: /add step/i }))
      const step2 = screen.getByTestId('workflow-step-editor-1')
      await user.type(within(step2).getByLabelText(/step title/i), 'Sign-off')
      // Move step 2 up to test ordering
      await user.click(screen.getByRole('button', { name: 'Move step 2 up' }))

      await user.click(screen.getByRole('button', { name: /create workflow/i }))

      await waitFor(() => expect(createdBody).not.toBeNull())
      const steps = (createdBody as unknown as { steps: Workflow['steps'] }).steps
      expect(steps).toHaveLength(2)
      expect(steps[0].title).toBe('Sign-off')
      expect(steps[0].mode).toBe('sequential')
      expect(steps[1].title).toBe('Audit')
      expect(steps[1].mode).toBe('parallel')

      // Edit existing workflow
      await user.click(screen.getByRole('button', { name: 'Edit workflow Build & Review' }))
      const nameInput = screen.getByLabelText(/workflow name/i)
      await user.clear(nameInput)
      await user.type(nameInput, 'Build & Review v2')
      await user.click(screen.getByRole('button', { name: /save workflow/i }))
      await waitFor(() => expect(updatedBody).not.toBeNull())
      expect(updatedBody).toMatchObject({ name: 'Build & Review v2' })

      // Delete existing workflow
      await user.click(screen.getByRole('button', { name: /delete workflow build & review/i }))
      await user.click(screen.getByRole('button', { name: /^delete workflow$/i }))
      await waitFor(() => expect(deletedId).toBe('wf-1'))
    })
  })

  describe('RoomsPage — Workflow progress, step labels, final_answer, team_role_update & parallel streams', () => {
    it('renders workflow step progress, step-labeled member contributions, parallel streams keyed by message_id, and highlighted final answer', async () => {
      const user = userEvent.setup()
      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        if (url === '/api/v1/bots') return jsonResponse(allBots)
        if (url === '/api/v1/rooms') return jsonResponse([sampleRoom])
        if (url === '/api/v1/rooms/r-1') return jsonResponse(sampleRoom)
        if (url === '/api/v1/rooms/r-1/messages' && (!init?.method || init.method === 'GET')) {
          return jsonResponse([])
        }
        if (url === '/api/v1/rooms/r-1/workflows') return jsonResponse([sampleWorkflow])
        if (url === '/api/v1/conversations') return jsonResponse([])
        if (url === '/api/v1/rooms/r-1/messages' && init?.method === 'POST') {
          return sseResponse([
            {
              id: '1',
              event: 'workflow_start',
              data: { workflow_id: 'wf-1', workflow_name: 'Build & Review', total_steps: 2 },
            },
            {
              id: '2',
              event: 'workflow_step_start',
              data: {
                workflow_id: 'wf-1',
                step_index: 0,
                step_title: 'Research',
                mode: 'parallel',
                bot_ids: ['b-1', 'b-2'],
              },
            },
            {
              id: '3',
              event: 'turn_start',
              data: {
                bot_id: 'b-1',
                bot_name: 'Coder',
                turn_index: 1,
                max_turns: 20,
                team_role: 'member',
                workflow_id: 'wf-1',
                workflow_step_index: 0,
                workflow_step_title: 'Research',
              },
            },
            {
              id: '4',
              event: 'turn_start',
              data: {
                bot_id: 'b-2',
                bot_name: 'Reviewer',
                turn_index: 2,
                max_turns: 20,
                team_role: 'member',
                workflow_id: 'wf-1',
                workflow_step_index: 0,
                workflow_step_title: 'Research',
              },
            },
            {
              id: '5',
              event: 'message_start',
              data: {
                conversation_id: 'r-1',
                message_id: 'msg-coder',
                user_message_id: 'msg-user-1',
                seq: 2,
                bot_id: 'b-1',
                bot_name: 'Coder',
                team_role: 'member',
                workflow_id: 'wf-1',
                workflow_step_index: 0,
                workflow_step_title: 'Research',
              },
            },
            {
              id: '6',
              event: 'message_start',
              data: {
                conversation_id: 'r-1',
                message_id: 'msg-reviewer',
                seq: 3,
                bot_id: 'b-2',
                bot_name: 'Reviewer',
                team_role: 'member',
                workflow_id: 'wf-1',
                workflow_step_index: 0,
                workflow_step_title: 'Research',
              },
            },
            // Interleaved parallel tokens & tool events keyed by message_id
            { id: '7', event: 'token', data: { message_id: 'msg-coder', delta: 'Code ' } },
            { id: '8', event: 'token', data: { message_id: 'msg-reviewer', delta: 'Audit ' } },
            {
              id: '9',
              event: 'tool_call_start',
              data: {
                message_id: 'msg-coder',
                tool_call_id: 'tc-coder',
                name: 'read_file',
                arguments: { path: 'app.ts' },
              },
            },
            { id: '10', event: 'token', data: { message_id: 'msg-coder', delta: 'analysis ready.' } },
            { id: '11', event: 'token', data: { message_id: 'msg-reviewer', delta: 'checks passed.' } },
            {
              id: '12',
              event: 'tool_call_result',
              data: {
                message_id: 'msg-coder',
                tool_call_id: 'tc-coder',
                name: 'read_file',
                status: 'done',
                output: 'ok',
              },
            },
            {
              id: '13',
              event: 'message_end',
              data: { message_id: 'msg-coder', finish_reason: 'stop', bot_id: 'b-1' },
            },
            {
              id: '14',
              event: 'message_end',
              data: { message_id: 'msg-reviewer', finish_reason: 'stop', bot_id: 'b-2' },
            },
            {
              id: '15',
              event: 'workflow_step_end',
              data: { workflow_id: 'wf-1', step_index: 0, status: 'completed' },
            },
            {
              id: '16',
              event: 'workflow_step_start',
              data: {
                workflow_id: 'wf-1',
                step_index: 1,
                step_title: 'Implementation',
                mode: 'sequential',
                bot_ids: ['b-removed'],
              },
            },
            {
              id: '17',
              event: 'notice',
              data: { message: 'Step 2 skipped because assigned bot was removed.' },
            },
            {
              id: '18',
              event: 'workflow_step_end',
              data: { workflow_id: 'wf-1', step_index: 1, status: 'skipped' },
            },
            {
              id: '19',
              event: 'message_start',
              data: {
                conversation_id: 'r-1',
                message_id: 'msg-final',
                seq: 4,
                bot_id: 'b-default',
                bot_name: 'AnyBot Chief',
                team_role: 'final_answer',
              },
            },
            {
              id: '20',
              event: 'token',
              data: { message_id: 'msg-final', delta: 'Here is the synthesized final answer.' },
            },
            {
              id: '21',
              event: 'message_end',
              data: {
                message_id: 'msg-final',
                finish_reason: 'stop',
                bot_id: 'b-default',
                team_role: 'final_answer',
              },
            },
            {
              id: '22',
              event: 'room_run_end',
              data: { room_id: 'r-1', turns_executed: 3, stopped: false, status: 'completed' },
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

      // Header displays Leader badge, not Round-robin
      expect(await screen.findByText('Leader: AnyBot Chief')).toBeInTheDocument()
      expect(screen.queryByText(/round-robin/i)).not.toBeInTheDocument()

      const composer = await screen.findByLabelText('Message input')
      await user.type(composer, 'Run the pipeline')
      await user.click(screen.getByRole('button', { name: /send message/i }))

      // Workflow step progress banner
      const progress = await screen.findByTestId('workflow-progress')
      expect(within(progress).getByText('Build & Review')).toBeInTheDocument()
      expect(within(progress).getByTestId('workflow-progress-step-0')).toHaveAttribute(
        'data-step-status',
        'completed',
      )
      expect(within(progress).getByTestId('workflow-progress-step-1')).toHaveAttribute(
        'data-step-status',
        'skipped',
      )

      // Parallel streams cleanly separated by message_id
      const coderArticle = document.querySelector('[data-message-id="msg-coder"]') as HTMLElement
      const reviewerArticle = document.querySelector(
        '[data-message-id="msg-reviewer"]',
      ) as HTMLElement
      expect(coderArticle).toHaveAttribute('data-team-role', 'member')
      expect(reviewerArticle).toHaveAttribute('data-team-role', 'member')
      expect(within(coderArticle).getByText('Step 1 · Research')).toBeInTheDocument()
      expect(within(coderArticle).getByText('Code analysis ready.')).toBeInTheDocument()
      expect(within(coderArticle).queryByText(/Audit/)).not.toBeInTheDocument()
      expect(within(coderArticle).getByTestId('tool-call-card-tc-coder')).toBeInTheDocument()

      expect(within(reviewerArticle).getByText('Step 1 · Research')).toBeInTheDocument()
      expect(within(reviewerArticle).getByText('Audit checks passed.')).toBeInTheDocument()
      expect(within(reviewerArticle).queryByText(/Code/)).not.toBeInTheDocument()
      expect(within(reviewerArticle).queryByTestId('tool-call-card-tc-coder')).not.toBeInTheDocument()

      // Room-level notice
      expect(screen.getByTestId('room-notice')).toHaveTextContent(
        'Step 2 skipped because assigned bot was removed.',
      )

      // Highlighted Final Answer
      const finalArticle = document.querySelector('[data-message-id="msg-final"]') as HTMLElement
      expect(finalArticle).toHaveAttribute('data-team-role', 'final_answer')
      expect(within(finalArticle).getByText('Final Answer')).toBeInTheDocument()
      expect(
        within(finalArticle).getByText('Here is the synthesized final answer.'),
      ).toBeInTheDocument()
    })

    it('relabels phase-1 leader_plan message to final_answer on team_role_update', async () => {
      const user = userEvent.setup()
      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        if (url === '/api/v1/bots') return jsonResponse(allBots)
        if (url === '/api/v1/rooms') return jsonResponse([sampleRoom])
        if (url === '/api/v1/rooms/r-1') return jsonResponse(sampleRoom)
        if (url === '/api/v1/rooms/r-1/messages' && (!init?.method || init.method === 'GET')) {
          return jsonResponse([])
        }
        if (url === '/api/v1/conversations') return jsonResponse([])
        if (url === '/api/v1/rooms/r-1/messages' && init?.method === 'POST') {
          return sseResponse([
            {
              id: '1',
              event: 'message_start',
              data: {
                conversation_id: 'r-1',
                message_id: 'msg-direct',
                seq: 2,
                bot_id: 'b-default',
                bot_name: 'AnyBot Chief',
                team_role: 'leader_plan',
              },
            },
            {
              id: '2',
              event: 'token',
              data: { message_id: 'msg-direct', delta: 'Quick direct answer.' },
            },
            {
              id: '3',
              event: 'team_role_update',
              data: { message_id: 'msg-direct', team_role: 'final_answer' },
            },
            {
              id: '4',
              event: 'message_end',
              data: { message_id: 'msg-direct', finish_reason: 'stop', bot_id: 'b-default' },
            },
            {
              id: '5',
              event: 'room_run_end',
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
      await user.type(composer, 'Simple question')
      await user.click(screen.getByRole('button', { name: /send message/i }))

      await waitFor(() => {
        const el = document.querySelector('[data-message-id="msg-direct"]')
        expect(el).toHaveAttribute('data-team-role', 'final_answer')
      })
      expect(screen.getByText('Final Answer')).toBeInTheDocument()
    })
  })

  describe('Management-action cards (including update_group) & approval flow', () => {
    it('renders management-action cards for create_bot, update_group, set_group_leader, and supports Approve/Deny', async () => {
      const user = userEvent.setup()
      const approveSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        if (url === '/api/v1/approvals/appr-ug/approve' && init?.method === 'POST') {
          return jsonResponse({ id: 'appr-ug', status: 'approved' })
        }
        return jsonResponse({})
      })

      const onDecision = vi.fn()
      const msg: Message = {
        id: 'm-mgmt',
        conversation_id: 'c-default',
        user_id: 'u-1',
        role: 'assistant',
        content: 'Updated your team configuration.',
        status: 'awaiting_approval',
        provider_id: null,
        model_id: 'gpt-4o',
        usage: null,
        error: null,
        seq: 2,
        created_at: '2026-12-27T12:00:00Z',
        updated_at: '2026-12-27T12:00:00Z',
        tool_calls: [
          {
            id: 'tc-cb',
            name: 'create_bot',
            arguments: { name: 'QA Specialist', system_prompt: 'Verify everything.' },
            status: 'done',
            output: { id: 'b-99', name: 'QA Specialist' },
          },
          {
            id: 'tc-ug',
            name: 'update_group',
            arguments: { group: 'Engineering Squad', title: 'Core Squad', instructions: 'Focus on M5' },
            status: 'awaiting_approval',
            approval_id: 'appr-ug',
          },
          {
            id: 'tc-sl',
            name: 'set_group_leader',
            arguments: { group: 'Core Squad', bot: 'Coder' },
            status: 'done',
            output: { title: 'Core Squad', leader_name: 'Coder' },
          },
        ],
      }

      renderWithProviders(
        <MessageBubble message={msg} botName="AnyBot Chief" onApprovalDecision={onDecision} />,
      )

      const createCard = screen.getByTestId('management-action-card-tc-cb')
      expect(within(createCard).getByText('Create Bot')).toBeInTheDocument()
      expect(within(createCard).getByText(/Bot: QA Specialist/)).toBeInTheDocument()

      const updateGroupCard = screen.getByTestId('management-action-card-tc-ug')
      expect(updateGroupCard).toHaveAttribute('data-tool-name', 'update_group')
      expect(within(updateGroupCard).getByText('Update Group')).toBeInTheDocument()
      expect(within(updateGroupCard).getAllByText(/Group: Core Squad/).length).toBeGreaterThan(0)
      expect(within(updateGroupCard).getByText('Approve this management action?')).toBeInTheDocument()

      await user.click(within(updateGroupCard).getByRole('button', { name: /^approve$/i }))

      await waitFor(() => {
        expect(approveSpy).toHaveBeenCalledWith(
          '/api/v1/approvals/appr-ug/approve',
          expect.objectContaining({ method: 'POST' }),
        )
      })
      expect(onDecision).toHaveBeenCalledWith('m-mgmt', 'tc-ug', 'appr-ug', 'approved')

      const leaderCard = screen.getByTestId('management-action-card-tc-sl')
      expect(within(leaderCard).getByText('Set Group Leader')).toBeInTheDocument()
      expect(within(leaderCard).getByText(/Coder → Core Squad/)).toBeInTheDocument()
    })
  })

  describe('workspace_changed SSE refresh', () => {
    it('refreshes bots, rooms, and workflows when workspace_changed events arrive in ChatPage', async () => {
      const user = userEvent.setup()
      let botsCalls = 0
      let roomsCalls = 0

      vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const url = String(input)
        if (url === '/api/v1/bots') {
          botsCalls += 1
          return jsonResponse(allBots)
        }
        if (url === '/api/v1/rooms') {
          roomsCalls += 1
          return jsonResponse([sampleRoom])
        }
        if (url === '/api/v1/conversations') return jsonResponse([sampleConversation])
        if (url === '/api/v1/conversations/c-default') return jsonResponse(sampleConversation)
        if (url === '/api/v1/conversations/c-default/messages' && (!init?.method || init.method === 'GET')) {
          return jsonResponse([])
        }
        if (url === '/api/v1/conversations/c-default/files') return jsonResponse([])
        if (url === '/api/v1/providers') return jsonResponse([])
        if (url === '/api/v1/conversations/c-default/messages' && init?.method === 'POST') {
          return sseResponse([
            {
              id: '1',
              event: 'message_start',
              data: { conversation_id: 'c-default', message_id: 'm-1', seq: 2 },
            },
            {
              id: '2',
              event: 'workspace_changed',
              data: { entity: 'bot', action: 'created', id: 'b-new' },
            },
            {
              id: '3',
              event: 'workspace_changed',
              data: { entity: 'room', action: 'updated', id: 'r-1' },
            },
            {
              id: '4',
              event: 'workspace_changed',
              data: { entity: 'workflow', action: 'created', id: 'wf-new' },
            },
            { id: '5', event: 'token', data: { message_id: 'm-1', delta: 'Done!' } },
            { id: '6', event: 'message_end', data: { message_id: 'm-1', finish_reason: 'stop' } },
          ])
        }
        return jsonResponse([])
      })

      const { qc } = renderWithProviders(
        <Routes>
          <Route path="/chat/:conversationId" element={<ChatPage />} />
        </Routes>,
        ['/chat/c-default'],
      )
      const invalidateSpy = vi.spyOn(qc, 'invalidateQueries')

      const composer = await screen.findByLabelText('Message input')
      const initialBotsCalls = botsCalls
      const initialRoomsCalls = roomsCalls

      await user.type(composer, 'Create a bot, update group, and add a workflow')
      await user.click(screen.getByRole('button', { name: /send message/i }))

      await waitFor(() => {
        expect(botsCalls).toBeGreaterThan(initialBotsCalls)
        expect(roomsCalls).toBeGreaterThan(initialRoomsCalls)
      })
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['bots'] })
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['rooms'] })
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['room-workflows'] })
    })
  })
})
