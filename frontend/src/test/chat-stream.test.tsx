import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { parseSseStream } from '../api/sse'
import { ChatPage } from '../features/chat/ChatPage'
import { useAuthStore } from '../stores/authStore'
import type { Bot, Conversation, User } from '../types/api'

const mockUser: User = {
  id: 'u-1',
  email: 'u@example.com',
  username: 'alice',
  role: 'user',
  is_active: true,
  must_change_password: false,
  timezone: 'UTC',
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
  last_login_at: null,
}

const mockBot: Bot = {
  id: 'bot-1',
  user_id: 'u-1',
  name: 'Helper',
  description: 'General assistant',
  avatar_icon: '🤖',
  system_prompt: 'Be helpful',
  provider_id: 'prov-1',
  model_id: 'gpt-4o',
  temperature: 0.7,
  enabled_tools: { memory: false, shell: false, web_search: false, mcp_server_ids: [] },
  execution_policy: 'safe_reads_auto',
  is_default: true,
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
}

const mockConvo: Conversation = {
  id: 'c-1',
  user_id: 'u-1',
  bot_id: 'bot-1',
  title: 'Test Chat',
  provider_id_override: null,
  model_id_override: null,
  is_archived: false,
  kind: 'chat',
  last_message_at: null,
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
}

function makeStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c))
      controller.close()
    },
  })
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('SSE parser & streaming chat', () => {
  beforeEach(() => {
    useAuthStore.setState({
      accessToken: 'tok-abc',
      user: mockUser,
      initialized: true,
    })
  })

  it('parses SSE events ignoring heartbeat comments and handling CRLF', async () => {
    const stream = makeStream([
      ': ping\r\n\r\n',
      'event: message_start\r\nid: 1\r\ndata: {"conversation_id":"c-1","message_id":"m-1"}\r\n\r\n',
      'event: token\r\ndata: {"message_id":"m-1","delta":"Hel"}\r\n\r\n',
      'event: token\r\ndata: {"message_id":"m-1","delta":"lo"}\r\n\r\n',
      'event: message_end\r\ndata: {"message_id":"m-1","finish_reason":"stop"}\r\n\r\n',
    ])

    const events = []
    for await (const e of parseSseStream(stream)) {
      events.push(e)
    }

    expect(events).toHaveLength(4)
    expect(events[0].event).toBe('message_start')
    expect(events[0].id).toBe('1')
    expect(JSON.parse(events[1].data).delta).toBe('Hel')
    expect(JSON.parse(events[2].data).delta).toBe('lo')
    expect(events[3].event).toBe('message_end')
  })

  it('streams assistant tokens and supports Stop generating', async () => {
    let stopCalledWith = ''
    let streamController: ReadableStreamDefaultController<Uint8Array> | null = null
    const encoder = new TextEncoder()

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (url.endsWith('/api/v1/bots')) return jsonResponse([mockBot])
      if (url.endsWith('/api/v1/providers')) return jsonResponse([])
      if (url.includes('/providers/prov-1/models')) return jsonResponse([{ id: 'gpt-4o' }])
      if (url.includes('/api/v1/conversations?') || url === '/api/v1/conversations') {
        return jsonResponse([mockConvo])
      }
      if (url === '/api/v1/conversations/c-1') return jsonResponse(mockConvo)
      if (url === '/api/v1/conversations/c-1/messages' && method === 'GET') {
        return jsonResponse([])
      }
      if (url === '/api/v1/conversations/c-1/messages' && method === 'POST') {
        const headers = new Headers(init?.headers)
        expect(headers.get('Authorization')).toBe('Bearer tok-abc')
        const body = new ReadableStream<Uint8Array>({
          start(controller) {
            streamController = controller
            controller.enqueue(
              encoder.encode(
                'event: message_start\ndata: {"conversation_id":"c-1","message_id":"m-99","user_message_id":"u-99"}\n\n' +
                  'event: token\ndata: {"message_id":"m-99","delta":"Streaming reply "}\n\n',
              ),
            )
          },
        })
        return new Response(body, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        })
      }
      if (url === '/api/v1/conversations/c-1/messages/m-99/stop' && method === 'POST') {
        stopCalledWith = url
        streamController?.enqueue(
          encoder.encode('event: message_end\ndata: {"message_id":"m-99","finish_reason":"stopped"}\n\n'),
        )
        streamController?.close()
        return jsonResponse({ ok: true })
      }
      return jsonResponse([], 200)
    })

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const user = userEvent.setup()

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/c/c-1']}>
          <Routes>
            <Route path="/c/:conversationId" element={<ChatPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    const textarea = await screen.findByLabelText(/message input/i)
    await user.type(textarea, 'Hello AnyBot')
    await user.click(screen.getByRole('button', { name: /send message/i }))

    expect(await screen.findByText(/streaming reply/i)).toBeInTheDocument()
    const stopBtn = screen.getByRole('button', { name: /stop generating/i })
    await user.click(stopBtn)

    await waitFor(() => {
      expect(stopCalledWith).toBe('/api/v1/conversations/c-1/messages/m-99/stop')
      expect(screen.getByText('Stopped')).toBeInTheDocument()
    })
  })
})
