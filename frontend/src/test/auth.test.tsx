import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from '../App'
import { useAuthStore } from '../stores/authStore'
import { apiFetch, resetRefreshStateForTests } from '../api/client'
import type { User } from '../types/api'

const sampleUser: User = {
  id: 'u-1',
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

function renderApp(initialPath = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('Auth & Routing flows', () => {
  beforeEach(() => {
    resetRefreshStateForTests()
    useAuthStore.setState({
      accessToken: null,
      user: null,
      setupStatus: null,
      initialized: false,
    })
  })

  it('routes to Setup when needs_setup is true', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/api/v1/auth/setup-status')) {
        return jsonResponse({ needs_setup: true, allow_registration: false })
      }
      return jsonResponse({}, 404)
    })

    renderApp('/')
    expect(await screen.findByRole('heading', { name: /set up anybot/i })).toBeInTheDocument()
  })

  it('routes to Login and hides Register link when allow_registration is false', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/api/v1/auth/setup-status')) {
        return jsonResponse({ needs_setup: false, allow_registration: false })
      }
      if (url.includes('/api/v1/auth/refresh')) {
        return jsonResponse({ detail: 'No cookie' }, 401)
      }
      return jsonResponse({}, 404)
    })

    renderApp('/')
    expect(await screen.findByRole('heading', { name: /sign in to anybot/i })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /create one/i })).not.toBeInTheDocument()
  })

  it('blocks app and forces change-password when must_change_password is true', async () => {
    const userMustChange: User = { ...sampleUser, must_change_password: true }
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/api/v1/auth/setup-status')) {
        return jsonResponse({ needs_setup: false, allow_registration: false })
      }
      if (url.includes('/api/v1/auth/login')) {
        return jsonResponse({
          access_token: 'tok-1',
          token_type: 'bearer',
          expires_in: 900,
          user: userMustChange,
        })
      }
      if (url.includes('/api/v1/auth/refresh')) {
        return jsonResponse({}, 401)
      }
      if (url.includes('/api/v1/auth/change-password')) {
        return jsonResponse({ user: { ...sampleUser, must_change_password: false } })
      }
      if (url.includes('/api/v1/bots')) return jsonResponse([])
      if (url.includes('/api/v1/conversations')) return jsonResponse([])
      if (url.includes('/api/v1/providers')) return jsonResponse([])
      if (url.includes('/api/v1/admin/settings')) {
        return jsonResponse({
          allow_registration: false,
          max_upload_bytes: 26214400,
          default_provider_id: null,
          default_model_id: null,
        })
      }
      return jsonResponse({}, 200)
    })

    const user = userEvent.setup()
    renderApp('/login')

    await screen.findByLabelText(/email or username/i)
    await user.type(screen.getByLabelText(/email or username/i), 'admin@example.com')
    await user.type(screen.getByLabelText(/^password$/i), 'TempPass123!')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(await screen.findByRole('heading', { name: /password change required/i })).toBeInTheDocument()

    await user.type(screen.getByLabelText(/current \/ temporary password/i), 'TempPass123!')
    await user.type(screen.getByLabelText(/^new password/i), 'NewStrongPass99!')
    await user.type(screen.getByLabelText(/confirm new password/i), 'NewStrongPass99!')
    await user.click(screen.getByRole('button', { name: /update password/i }))

    await waitFor(() => {
      expect(screen.getByText(/welcome to anybot/i)).toBeInTheDocument()
    })
    expect(useAuthStore.getState().user?.must_change_password).toBe(false)
  })

  it('triggers only one single-flight refresh for concurrent 401 responses', async () => {
    useAuthStore.setState({
      accessToken: 'expired-token',
      user: sampleUser,
      initialized: true,
    })

    let refreshCount = 0
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const headers = new Headers(init?.headers)
      if (url === '/api/v1/auth/refresh') {
        refreshCount += 1
        await new Promise((r) => setTimeout(r, 20))
        return jsonResponse({
          access_token: 'fresh-token',
          token_type: 'bearer',
          expires_in: 900,
          user: sampleUser,
        })
      }
      if (headers.get('Authorization') === 'Bearer expired-token') {
        return jsonResponse({ detail: 'Expired' }, 401)
      }
      return jsonResponse({ ok: true, url })
    })

    const [r1, r2, r3] = await Promise.all([
      apiFetch<{ ok: boolean }>('/api/v1/bots'),
      apiFetch<{ ok: boolean }>('/api/v1/providers'),
      apiFetch<{ ok: boolean }>('/api/v1/conversations'),
    ])

    expect(r1.ok && r2.ok && r3.ok).toBe(true)
    expect(refreshCount).toBe(1)
    expect(useAuthStore.getState().accessToken).toBe('fresh-token')
    expect(fetchSpy).toHaveBeenCalled()
    // Ensure refresh sent credentials: 'include'
    const refreshCall = fetchSpy.mock.calls.find(([u]) => u === '/api/v1/auth/refresh')
    expect(refreshCall?.[1]?.credentials).toBe('include')
  })
})
