import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ChatPage } from '../features/chat/ChatPage'
import { BotsPage } from '../features/bots/BotsPage'
import { BotAvatar } from '../components/common/BotAvatar'
import { Composer } from '../components/chat/Composer'
import { botInitials, botOptionLabel, isEmojiAvatar } from '../lib/botAvatar'
import { useAuthStore } from '../stores/authStore'
import type { Bot, Conversation, Message, User } from '../types/api'

const now = '2026-12-25T00:00:00Z'

const mockUser: User = {
  id: 'u-1',
  email: 'u@example.com',
  username: 'alice',
  role: 'user',
  is_active: true,
  must_change_password: false,
  timezone: 'UTC',
  created_at: now,
  updated_at: now,
  last_login_at: null,
}

function makeBot(overrides: Partial<Bot>): Bot {
  return {
    id: 'bot-1',
    user_id: 'u-1',
    name: 'AnyBot',
    description: 'Default assistant',
    avatar_icon: 'sparkles',
    system_prompt: '',
    provider_id: null,
    model_id: null,
    temperature: 0.7,
    enabled_tools: { memory: false, shell: false, web_search: false, mcp_server_ids: [] },
    execution_policy: 'safe_reads_auto',
    is_default: false,
    created_at: now,
    updated_at: now,
    ...overrides,
  }
}

const defaultBot = makeBot({ id: 'bot-1', name: 'AnyBot', avatar_icon: 'sparkles', is_default: true })
const helperBot = makeBot({
  id: 'bot-2',
  name: 'E2E Helper Bot',
  avatar_icon: '🤖',
  provider_id: 'prov-1',
  model_id: 'gpt-4o',
})

function makeConvo(overrides: Partial<Conversation>): Conversation {
  return {
    id: 'c-1',
    user_id: 'u-1',
    bot_id: 'bot-1',
    title: 'New conversation',
    provider_id_override: null,
    model_id_override: null,
    is_archived: false,
    kind: 'chat',
    last_message_at: null,
    created_at: now,
    updated_at: now,
    ...overrides,
  }
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function sseResponse(events: string[]) {
  const encoder = new TextEncoder()
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const e of events) controller.enqueue(encoder.encode(e))
        controller.close()
      },
    }),
    { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
  )
}

function renderChat(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/" element={<ChatPage />} />
          <Route path="/c/:conversationId" element={<ChatPage />} />
          <Route path="/bots" element={<BotsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  useAuthStore.setState({ accessToken: 'tok-abc', user: mockUser, initialized: true })
})

describe('BUG-003 BotAvatar', () => {
  it('renders a Lucide icon for the "sparkles" slug instead of literal text', () => {
    const { container } = render(<BotAvatar icon="sparkles" name="AnyBot" />)
    const avatar = screen.getByTestId('bot-avatar')
    expect(avatar).toHaveAttribute('data-avatar-kind', 'icon')
    expect(container.querySelector('svg')).not.toBeNull()
    expect(avatar.textContent).not.toMatch(/sparkles/i)
    expect(avatar.className).toContain('overflow-hidden')
    expect(avatar.className).toContain('shrink-0')
  })

  it.each(['bot', 'Code', 'brain', 'terminal', 'search', 'book', 'globe', 'cpu', 'wrench', 'shield', 'message-square', 'message_square', 'zap', 'flame', 'star', 'heart', 'file-text', 'database', 'wand', 'compass'])(
    'maps slug %s to a Lucide icon',
    (slug) => {
      const { container } = render(<BotAvatar icon={slug} name="Helper" />)
      expect(screen.getByTestId('bot-avatar')).toHaveAttribute('data-avatar-kind', 'icon')
      expect(container.querySelector('svg')).not.toBeNull()
      expect(container.textContent).not.toContain(slug)
    },
  )

  it('renders a single emoji cleanly', () => {
    render(<BotAvatar icon="🤖" name="Helper" />)
    const avatar = screen.getByTestId('bot-avatar')
    expect(avatar).toHaveAttribute('data-avatar-kind', 'emoji')
    expect(avatar).toHaveTextContent('🤖')
  })

  it('renders ZWJ / skin-tone emoji sequences as one emoji', () => {
    expect(isEmojiAvatar('👩🏽‍💻')).toBe(true)
    expect(isEmojiAvatar('✨')).toBe(true)
    expect(isEmojiAvatar('sparkles')).toBe(false)
  })

  it('falls back to 1–2 initials for unknown long strings and empty values', () => {
    const { rerender } = render(<BotAvatar icon="some-unknown-long-icon-name" name="E2E Helper Bot" />)
    let avatar = screen.getByTestId('bot-avatar')
    expect(avatar).toHaveAttribute('data-avatar-kind', 'initials')
    expect(avatar).toHaveTextContent('EB')
    expect(avatar.textContent).not.toContain('unknown')

    rerender(<BotAvatar icon={null} name="AnyBot" />)
    avatar = screen.getByTestId('bot-avatar')
    expect(avatar).toHaveTextContent('AN')

    rerender(<BotAvatar icon="" name="" />)
    avatar = screen.getByTestId('bot-avatar')
    expect(avatar).toHaveAttribute('data-avatar-kind', 'fallback')
    expect(avatar.querySelector('svg')).not.toBeNull()
  })

  it('derives initials and option labels without slug prefixes', () => {
    expect(botInitials('AnyBot')).toBe('AN')
    expect(botInitials('E2E Helper Bot')).toBe('EB')
    expect(botOptionLabel(defaultBot)).toBe('AnyBot')
    expect(botOptionLabel(helperBot)).toBe('🤖 E2E Helper Bot')
  })

  it('sidebar bot <select> shows the clean bot name, never "sparkles AnyBot"', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/api/v1/bots')) return jsonResponse([defaultBot, helperBot])
      if (url.includes('/api/v1/conversations')) return jsonResponse([])
      return jsonResponse([])
    })
    renderChat('/')
    const select = await screen.findByLabelText('Select bot for new conversation')
    await within(select).findByRole('option', { name: 'AnyBot' })
    const options = within(select).getAllByRole('option')
    expect(options.map((o) => o.textContent?.trim())).toEqual(['AnyBot', '🤖 E2E Helper Bot'])
    expect(select.textContent).not.toContain('sparkles')
  })

  it('renders the sparkles slug as an icon on the /bots page', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/api/v1/bots')) return jsonResponse([defaultBot])
      return jsonResponse([])
    })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { container } = render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/bots']}>
          <Routes>
            <Route path="/bots" element={<BotsPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await screen.findAllByText('AnyBot')
    await waitFor(() => {
      expect(container.querySelector('[data-testid="bot-avatar"][data-avatar-kind="icon"]')).not.toBeNull()
    })
    const avatars = container.querySelectorAll('[data-testid="bot-avatar"]')
    for (const a of avatars) expect(a.textContent).not.toMatch(/sparkles/i)
  })
})

describe('BUG-005 sidebar bot switching', () => {
  it('switches an empty new conversation to the newly selected bot so messages go to it', async () => {
    const created: string[] = []
    const deleted: string[] = []
    const sentTo: string[] = []
    const convos: Record<string, Conversation> = {
      'c-1': makeConvo({ id: 'c-1', bot_id: 'bot-1' }),
    }

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (url.endsWith('/api/v1/bots')) return jsonResponse([defaultBot, helperBot])
      if (url.endsWith('/api/v1/providers')) return jsonResponse([])
      if (url.includes('/models')) return jsonResponse([])
      if (url === '/api/v1/conversations' && method === 'POST') {
        const body = JSON.parse(String(init?.body)) as { bot_id: string }
        created.push(body.bot_id)
        convos['c-2'] = makeConvo({ id: 'c-2', bot_id: body.bot_id })
        return jsonResponse(convos['c-2'], 201)
      }
      if (url.includes('/api/v1/conversations?')) return jsonResponse(Object.values(convos))
      const del = url.match(/\/api\/v1\/conversations\/([^/?]+)$/)
      if (del && method === 'DELETE') {
        deleted.push(del[1])
        delete convos[del[1]]
        return new Response(null, { status: 204 })
      }
      if (del && method === 'GET') return jsonResponse(convos[del[1]] ?? {}, convos[del[1]] ? 200 : 404)
      const msgs = url.match(/\/api\/v1\/conversations\/([^/?]+)\/messages$/)
      if (msgs && method === 'GET') return jsonResponse([])
      if (msgs && method === 'POST') {
        sentTo.push(msgs[1])
        return sseResponse([
          'event: message_start\ndata: {"conversation_id":"c-2","message_id":"m-1","user_message_id":"u-1"}\n\n',
          'event: token\ndata: {"message_id":"m-1","delta":"Hi from helper"}\n\n',
          'event: message_end\ndata: {"message_id":"m-1","finish_reason":"stop"}\n\n',
        ])
      }
      return jsonResponse([])
    })

    const user = userEvent.setup()
    renderChat('/c/c-1')

    const select = (await screen.findByLabelText('Select bot for new conversation')) as HTMLSelectElement
    // Selector reflects the bot that owns the open conversation.
    await waitFor(() => expect(select.value).toBe('bot-1'))
    await screen.findByRole('heading', { name: 'AnyBot' })

    await user.selectOptions(select, 'bot-2')

    await waitFor(() => expect(created).toEqual(['bot-2']))
    // Now in a fresh conversation owned by the helper bot.
    await screen.findByRole('heading', { name: 'E2E Helper Bot' })
    await waitFor(() => expect(select.value).toBe('bot-2'))
    await waitFor(() => expect(deleted).toEqual(['c-1']))

    const textarea = await screen.findByLabelText(/message input/i)
    await user.type(textarea, 'Hello helper')
    await user.click(screen.getByRole('button', { name: /send message/i }))

    expect(await screen.findByText(/hi from helper/i)).toBeInTheDocument()
    expect(sentTo).toEqual(['c-2'])
  })

  it('shows the open conversation\'s bot in the selector when navigating to an existing chat', async () => {
    const convos: Record<string, Conversation> = {
      'c-9': makeConvo({ id: 'c-9', bot_id: 'bot-2', title: 'Helper thread', last_message_at: now }),
    }
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/api/v1/bots')) return jsonResponse([defaultBot, helperBot])
      if (url.includes('/api/v1/conversations?')) return jsonResponse(Object.values(convos))
      if (url === '/api/v1/conversations/c-9') return jsonResponse(convos['c-9'])
      if (url.endsWith('/messages')) return jsonResponse([])
      return jsonResponse([])
    })
    renderChat('/c/c-9')
    const select = (await screen.findByLabelText('Select bot for new conversation')) as HTMLSelectElement
    await waitFor(() => expect(select.value).toBe('bot-2'))
  })
})

describe('BUG-006 chat header auto-title', () => {
  it('updates the top header from "New conversation" after the first message completes', async () => {
    let titled = false
    const convo = () =>
      makeConvo({ id: 'c-1', bot_id: 'bot-2', title: titled ? 'show me formatting' : 'New conversation' })

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (url.endsWith('/api/v1/bots')) return jsonResponse([helperBot])
      if (url.endsWith('/api/v1/providers')) return jsonResponse([])
      if (url.includes('/models')) return jsonResponse([])
      if (url.includes('/api/v1/conversations?')) return jsonResponse([convo()])
      if (url === '/api/v1/conversations/c-1') return jsonResponse(convo())
      if (url === '/api/v1/conversations/c-1/messages' && method === 'GET') return jsonResponse([] as Message[])
      if (url === '/api/v1/conversations/c-1/messages' && method === 'POST') {
        titled = true
        return sseResponse([
          'event: message_start\ndata: {"conversation_id":"c-1","message_id":"m-1","user_message_id":"u-1"}\n\n',
          'event: token\ndata: {"message_id":"m-1","delta":"Formatted"}\n\n',
          'event: message_end\ndata: {"message_id":"m-1","finish_reason":"stop"}\n\n',
        ])
      }
      return jsonResponse([])
    })

    const user = userEvent.setup()
    renderChat('/c/c-1')

    expect(await screen.findByRole('heading', { level: 1, name: 'New conversation' })).toBeInTheDocument()

    const textarea = await screen.findByLabelText(/message input/i)
    await user.type(textarea, 'show me formatting')
    await user.click(screen.getByRole('button', { name: /send message/i }))

    expect(await screen.findByText('Formatted')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('show me formatting')
    })
    expect(screen.queryByRole('heading', { level: 1, name: 'New conversation' })).toBeNull()
  })
})

describe('BUG-004 mobile composer placeholder', () => {
  it('uses a concise placeholder without the Shift+Enter hint inside the textarea', () => {
    render(
      <Composer
        conversationId="c-1"
        botName="AnyBot"
        isStreaming={false}
        onSend={() => undefined}
        onStop={() => undefined}
      />,
    )
    const textarea = screen.getByLabelText(/message input/i) as HTMLTextAreaElement
    expect(textarea.placeholder).toBe('Message AnyBot…')
    expect(textarea.placeholder).not.toMatch(/Shift\+Enter/)
    expect(textarea.className).toContain('min-h-[40px]')
    expect(textarea.className).toContain('leading-6')
    // Hint is still available on >= sm screens, outside the textarea.
    const hint = screen.getByText(/Shift\+Enter for new line/)
    expect(hint.className).toContain('hidden')
    expect(hint.className).toContain('sm:inline')
  })
})
