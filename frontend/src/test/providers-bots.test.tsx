import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ProvidersPage } from '../features/providers/ProvidersPage'
import { BotsPage } from '../features/bots/BotsPage'
import { useAuthStore } from '../stores/authStore'
import type { Bot, LLMProvider, User } from '../types/api'

const adminUser: User = {
  id: 'u-admin',
  email: 'admin@example.com',
  username: 'admin',
  role: 'admin',
  is_active: true,
  must_change_password: false,
  timezone: 'UTC',
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
  last_login_at: null,
}

const sampleProvider: LLMProvider = {
  id: 'p-1',
  owner_user_id: null,
  name: 'Local Ollama',
  type: 'ollama',
  base_url: 'http://host.docker.internal:11434',
  api_key_hint: 'sk-...9876',
  extra_config: {},
  is_enabled: true,
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
}

const sampleBot: Bot = {
  id: 'b-1',
  user_id: 'u-admin',
  name: 'Coder',
  description: 'Writes clean code',
  avatar_icon: '💻',
  system_prompt: 'You are a coder.',
  provider_id: 'p-1',
  model_id: 'qwen2.5-coder',
  temperature: 0.2,
  enabled_tools: { memory: true, shell: false, web_search: false, mcp_server_ids: [] },
  execution_policy: 'safe_reads_auto',
  is_default: false,
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z',
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ProvidersPage & BotsPage', () => {
  beforeEach(() => {
    useAuthStore.setState({
      accessToken: 'tok-admin',
      user: adminUser,
      initialized: true,
    })
  })

  it('displays masked key and runs Test Connection showing available models', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url === '/api/v1/providers') return jsonResponse([sampleProvider])
      if (url === '/api/v1/providers/p-1/test') {
        return jsonResponse({
          ok: true,
          latency_ms: 42,
          models: [{ id: 'llama3.2' }, { id: 'qwen2.5-coder' }],
        })
      }
      if (url.includes('/api/v1/bots')) return jsonResponse([sampleBot])
      if (url.includes('/api/v1/conversations')) return jsonResponse([])
      return jsonResponse([])
    })

    const user = userEvent.setup()
    wrap(<ProvidersPage />)

    expect(await screen.findByText('Local Ollama')).toBeInTheDocument()
    expect(screen.getByText('sk-...9876')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /test connection/i }))
    expect(await screen.findByText(/connected \(42 ms\)/i)).toBeInTheDocument()
    expect(screen.getByText('llama3.2')).toBeInTheDocument()
  })

  it('defaults delete bot confirmation modal to Archive conversations (§13)', async () => {
    let deleteUrl = ''
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.includes('/api/v1/bots') && init?.method === 'DELETE') {
        deleteUrl = url
        return new Response(null, { status: 204 })
      }
      if (url === '/api/v1/bots') return jsonResponse([sampleBot])
      if (url === '/api/v1/providers') return jsonResponse([sampleProvider])
      if (url.includes('/api/v1/conversations')) return jsonResponse([])
      return jsonResponse([])
    })

    const user = userEvent.setup()
    wrap(<BotsPage />)

    expect(await screen.findByText('Coder')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /delete coder/i }))

    const archiveRadio = screen.getByRole('radio', { name: /archive conversations/i })
    expect(archiveRadio).toBeChecked()

    await user.click(screen.getByRole('button', { name: /delete bot & archive chats/i }))
    await waitFor(() => {
      expect(deleteUrl).toBe('/api/v1/bots/b-1?conversations=archive')
    })
  })
})
